// SPDX-License-Identifier: GPL-3.0-or-later

use serde::Serialize;

mod scope;
use scope::{contextual_clause, guard, notification_preference, sentence_boundary, speech_frame};

use crate::{
    catalog::{Catalog, Resolution},
    number::{NumberError, parse_percent},
    recognition::{Ambiguity, Candidate, Parameter, Proposal, RecognitionOutcome, Rejection},
};

use super::{ambiguous, rejected};

const MAX_BYTES: usize = 512;
const MAX_TOKENS: usize = 48;

#[derive(Clone, Copy, Default, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub(super) enum Family {
    #[default]
    Unknown,
    Conflicting,
    Application,
    Volume,
    Brightness,
    DarkMode,
    Dnd,
    Screenshot,
    ScreenLock,
}

#[derive(Clone, Copy, Default, PartialEq, Eq, Serialize)]
#[serde(rename_all = "snake_case")]
pub(super) enum Operation {
    #[default]
    Unknown,
    Conflicting,
    Open,
    Close,
    Increase,
    Decrease,
    SetLevel,
    Enable,
    Disable,
    Activate,
    RelativeIncrease,
    RelativeDecrease,
    UnspecifiedState,
}

#[derive(Clone, Copy, Default, Serialize)]
#[serde(rename_all = "snake_case")]
pub(super) enum SpeechAct {
    #[default]
    Ambiguous,
    Command,
    PoliteRequest,
    IndirectRequest,
    Preference,
    InformationalQuestion,
    NegatedCommand,
    QuotedOrReported,
    Hypothetical,
    CompoundRequest,
    Alternatives,
}

#[derive(Default, Serialize)]
#[serde(rename_all = "snake_case")]
enum Negation {
    #[default]
    None,
    SettingName,
    NotificationPreference,
    UnresolvedOrProhibition,
}

#[derive(Clone, Copy, Serialize)]
pub(super) struct Span<'a> {
    start: usize,
    end: usize,
    pub text: &'a str,
}

impl<'a> Span<'a> {
    fn from_slice(input: &str, text: &'a str) -> Self {
        let start = text.as_ptr() as usize - input.as_ptr() as usize;
        Self {
            start,
            end: start + text.len(),
            text,
        }
    }

    fn covers(self, other: Span<'_>) -> bool {
        self.start <= other.start && self.end >= other.end
    }
}

#[derive(Clone, Copy, Serialize)]
pub(super) struct Slot<'a> {
    parameter: Parameter,
    relation: Relation,
    pub span: Span<'a>,
    pub specified: bool,
}

#[derive(Clone, Copy, Serialize)]
#[serde(rename_all = "snake_case")]
enum Relation {
    Object,
    State,
    AbsoluteTarget,
    RelativeAmount,
    UnspecifiedAmount,
}

#[derive(Serialize)]
struct Evidence<'a, T> {
    value: T,
    source: &'static str,
    span: Span<'a>,
}

#[derive(Default, Serialize)]
pub(super) struct Analysis<'a> {
    pub family: Family,
    pub operation: Operation,
    pub speech_act: SpeechAct,
    negation: Negation,
    family_evidence: Vec<Evidence<'a, Family>>,
    operation_evidence: Vec<Evidence<'a, Operation>>,
    pub parameter: Option<Slot<'a>>,
    conflicts: Vec<&'static str>,
    #[serde(skip)]
    pub guard: Option<(RecognitionOutcome, &'static str)>,
    #[serde(skip)]
    pub reason: Option<&'static str>,
}

impl<'a> Analysis<'a> {
    fn family(&mut self, value: Family, span: Span<'a>, source: &'static str) {
        self.family_evidence.push(Evidence {
            value,
            source,
            span,
        });
        if self.family == Family::Unknown {
            self.family = value;
        } else if self.family != value && self.family != Family::Conflicting {
            self.family = Family::Conflicting;
            self.conflicts.push("family");
            self.reason = Some("conflicting_families");
        }
    }

    fn operation(&mut self, value: Operation, span: Span<'a>, source: &'static str) {
        self.operation_evidence.push(Evidence {
            value,
            source,
            span,
        });
        self.operation = value;
    }

    fn conflicting_operations(&mut self) {
        self.operation = Operation::Conflicting;
        self.conflicts.push("operation");
        self.reason = Some("conflicting_operations");
    }

    pub(super) fn blocks_grammar(&self) -> bool {
        !self.conflicts.is_empty()
            || self.reason == Some("incompatible_operation")
            || self.parameter.is_some_and(|slot| {
                matches!(
                    slot.relation,
                    Relation::RelativeAmount | Relation::UnspecifiedAmount
                )
            })
            || matches!(
                self.operation,
                Operation::RelativeIncrease | Operation::RelativeDecrease
            )
    }

    pub(super) fn dnd_setting_name(&self) -> bool {
        self.family == Family::Dnd && matches!(self.negation, Negation::SettingName)
    }

    pub(super) fn dnd_notification_preference(&self) -> bool {
        self.family == Family::Dnd && matches!(self.negation, Negation::NotificationPreference)
    }

    pub(super) fn abstention(&self) -> RecognitionOutcome {
        if !self.conflicts.is_empty() || self.reason == Some("physical_or_digital") {
            ambiguous(Ambiguity::Intent)
        } else {
            RecognitionOutcome::Unsupported
        }
    }
}

#[derive(Clone, Copy)]
struct Words<'a, 'w> {
    input: &'a str,
    tokens: &'w [Span<'a>],
    normalized: &'w [&'w str],
}

impl<'a, 'w> Words<'a, 'w> {
    fn from(self, n: usize) -> Self {
        Self {
            tokens: &self.tokens[n..],
            normalized: &self.normalized[n..],
            ..self
        }
    }

    fn take(self, n: usize) -> Self {
        Self {
            tokens: &self.tokens[..n],
            normalized: &self.normalized[..n],
            ..self
        }
    }

    fn len(self) -> usize {
        self.tokens.len()
    }

    fn is_empty(self) -> bool {
        self.tokens.is_empty()
    }

    fn span(self) -> Option<Span<'a>> {
        let start = self.tokens.first()?.start;
        let end = self.tokens.last()?.end;
        Some(Span {
            start,
            end,
            text: &self.input[start..end],
        })
    }

    fn head(self) -> &'w str {
        self.normalized.first().copied().unwrap_or("")
    }

    fn prefix(self, prefix: &[&str]) -> Self {
        if self.normalized.starts_with(prefix) {
            self.from(prefix.len())
        } else {
            self
        }
    }

    fn suffix(self, suffix: &[&str]) -> Self {
        if self.normalized.ends_with(suffix) {
            self.take(self.len() - suffix.len())
        } else {
            self
        }
    }
}

fn words(input: &str) -> Vec<Span<'_>> {
    input
        .split_whitespace()
        .filter_map(|raw| {
            let token = raw.trim_end_matches([',', '!', '?', '.', '…', '！', '？', '。', '，']);
            (!token.is_empty()).then(|| Span::from_slice(input, token))
        })
        .collect()
}

pub(super) fn interpret<'a>(
    text: &'a str,
    catalog: &Catalog,
    grammar: &Proposal<'a>,
) -> Analysis<'a> {
    let mut analysis = Analysis::default();
    if text.len() > MAX_BYTES {
        analysis.reason = Some("input_limit");
        return analysis;
    }
    let tokens = words(text);
    if tokens.is_empty() || tokens.len() > MAX_TOKENS {
        analysis.reason = Some(if tokens.is_empty() {
            "empty"
        } else {
            "input_limit"
        });
        return analysis;
    }
    let normalized: Vec<_> = tokens
        .iter()
        .map(|span| span.text.to_lowercase().replace('’', "'"))
        .collect();
    let normalized: Vec<_> = normalized.iter().map(String::as_str).collect();
    let full = Words {
        input: text,
        tokens: &tokens,
        normalized: &normalized,
    };
    let (body, act) = speech_frame(full);
    analysis.speech_act = act;
    let body = body
        .suffix(&["please"])
        .suffix(&["for", "me"])
        .suffix(&["now"]);
    let app = app_frame(body, act);
    let interface = screenshot_interface(body);
    let known_app = grammar_app(grammar, text, catalog).or_else(|| {
        let object = app.or(interface)?.2;
        exact_app(object, catalog)
    });
    let preference = notification_preference(full);
    if let Some((act, outcome, reason)) = guard(full, known_app, preference, &mut analysis.negation)
    {
        analysis.speech_act = act;
        analysis.guard = Some((outcome, reason));
    }

    let context = contextual_clause(body);
    let command = context.map_or(body, |(_, _, rest)| rest);
    if context.is_some() && matches!(analysis.speech_act, SpeechAct::Ambiguous) {
        analysis.speech_act = SpeechAct::IndirectRequest;
    }

    if analysis.guard.is_none()
        && sentence_boundary(
            full,
            known_app,
            context.and_then(|(_, _, rest)| rest.tokens.first().map(|span| span.start)),
        )
    {
        analysis.guard = Some((
            rejected(Rejection::CompoundRequest),
            "sentence_boundary_within_directive",
        ));
        analysis.speech_act = SpeechAct::CompoundRequest;
    }

    if let Some(span) = known_app
        && let Some((operation, cue, _)) = app.or(interface)
    {
        application(&mut analysis, operation, cue, Some(span), true);
        if interface.is_some() {
            analysis.family(Family::Screenshot, span, "interface_object");
        }
        return analysis;
    }
    if matches!(
        body.normalized,
        ["take", "a", "screenshot"] | ["take", "screenshot"]
    ) {
        analysis.family(
            Family::Screenshot,
            body.from(1).span().unwrap(),
            "legacy_screenshot",
        );
        analysis.operation(Operation::Activate, body.tokens[0], "legacy_screenshot");
        analysis.reason = Some("legacy_screenshot_only");
        return analysis;
    }
    if let Some((setting, context_direction, rest)) = context
        && let Some(span) = body.take(body.len() - rest.len()).span()
        && let Some(family) = setting
    {
        analysis.family(family, span, "antecedent");
        if let Some((operation, cue)) = context_direction {
            analysis.operation_evidence.push(Evidence {
                value: operation,
                span: cue,
                source: "complaint",
            });
        }
    }
    collect_families(command, &mut analysis);
    if preference {
        let span = full.span().unwrap();
        analysis.speech_act = SpeechAct::Preference;
        analysis.operation(Operation::Enable, span, "notification_preference");
        return analysis;
    }

    if analysis.family == Family::Unknown
        && let Some((operation, cue, object)) = app
    {
        application(&mut analysis, operation, cue, object.span(), false);
        return analysis;
    }
    if let Some((setting, direction, _)) = context {
        if command.is_empty() {
            analysis.reason = Some("missing_directive");
        } else if setting.is_none() && analysis.family == Family::Unknown {
            analysis.reason = Some("unknown_antecedent");
        } else {
            property(command, &mut analysis, true);
            if let Some((expected, _)) = direction
                && matches!(
                    analysis.operation,
                    Operation::Increase | Operation::Decrease
                )
                && analysis.operation != expected
            {
                analysis.conflicting_operations();
            }
        }
    } else {
        property(command, &mut analysis, false);
    }
    if analysis.operation == Operation::Unknown {
        analysis.reason.get_or_insert(if physical(command) {
            "physical_or_digital"
        } else {
            "unbound_operation"
        });
        if analysis.reason != Some("incompatible_operation")
            && let Some((op, span)) = unbound_operation(command)
        {
            analysis.operation(op, span, "unbound_predicate");
        }
    }
    analysis
}

fn generic_app(object: &[&str]) -> bool {
    matches!(
        object,
        [] | ["app" | "application"] | ["an" | "one" | "some", "app" | "application"]
    )
}

fn app_frame<'a, 'w>(
    body: Words<'a, 'w>,
    act: SpeechAct,
) -> Option<(Operation, Span<'a>, Words<'a, 'w>)> {
    let (operation, count) = match body.normalized {
        ["open" | "launch" | "start" | "run" | "load", ..] => (Operation::Open, 1),
        ["close" | "quit" | "exit", ..] => (Operation::Close, 1),
        ["bring", "up", ..] => (Operation::Open, 2),
        ["shut", "down", ..] => (Operation::Close, 2),
        ["use", ..] if matches!(act, SpeechAct::Preference | SpeechAct::IndirectRequest) => {
            (Operation::Open, 1)
        }
        _ => return None,
    };
    Some((
        operation,
        body.take(count).span()?,
        body.from(count).prefix(&["the"]),
    ))
}

fn grammar_app<'a>(grammar: &Proposal<'a>, input: &'a str, catalog: &Catalog) -> Option<Span<'a>> {
    let candidates = match grammar {
        Proposal::Matches(candidates) => candidates.as_slice(),
        Proposal::Candidate(candidate) => std::slice::from_ref(candidate),
        _ => return None,
    };
    candidates
        .iter()
        .filter_map(|candidate| match candidate {
            Candidate::OpenApp(name) | Candidate::CloseApp(name)
                if !name.is_empty()
                    && !matches!(catalog.resolve(name, false), Resolution::Unknown) =>
            {
                Some(Span::from_slice(input, name))
            }
            _ => None,
        })
        .max_by_key(|span| span.end - span.start)
}

fn exact_app<'a>(object: Words<'a, '_>, catalog: &Catalog) -> Option<Span<'a>> {
    let span = object.span()?;
    // Try punctuation as part of an exact app name first.
    let with_punctuation = object.input[span.end..]
        .split_whitespace()
        .next()
        .filter(|tail| object.input[span.end..].starts_with(tail))
        .and_then(|tail| object.input.get(span.start..span.end + tail.len()))
        .filter(|name| !matches!(catalog.resolve(name, false), Resolution::Unknown));
    if let Some(name) = with_punctuation {
        return Some(Span::from_slice(object.input, name));
    }
    (!matches!(catalog.resolve(span.text, false), Resolution::Unknown)).then_some(span)
}

fn application<'a>(
    analysis: &mut Analysis<'a>,
    operation: Operation,
    cue: Span<'a>,
    object: Option<Span<'a>>,
    exact: bool,
) {
    analysis.family(
        Family::Application,
        object.unwrap_or(cue),
        if exact {
            "catalog"
        } else {
            "application_predicate"
        },
    );
    analysis.operation(operation, cue, "predicate");
    analysis.parameter = object.map(|span| Slot {
        parameter: Parameter::Application,
        relation: Relation::Object,
        specified: exact
            || !generic_app(
                &span
                    .text
                    .to_lowercase()
                    .split_whitespace()
                    .collect::<Vec<_>>(),
            ),
        span,
    });
}

const OBJECTS: &[(Family, &[&str])] = &[
    (
        Family::Volume,
        &[
            "volume",
            "sound",
            "audio",
            "speaker volume",
            "output volume",
            "audio volume",
        ],
    ),
    (
        Family::Brightness,
        &[
            "brightness",
            "display brightness",
            "screen brightness",
            "monitor brightness",
            "brightness of the monitor",
            "brightness of the display",
            "brightness of the screen",
            "backlight",
        ],
    ),
    (
        Family::DarkMode,
        &["dark mode", "dark theme", "light mode", "light theme"],
    ),
    (Family::Dnd, &["do not disturb", "dnd", "notifications"]),
    (
        Family::Screenshot,
        &[
            "screenshot interface",
            "screenshot tool",
            "screenshot controls",
            "screen capture interface",
            "screen capture tool",
            "screen capture controls",
        ],
    ),
];

fn object_family(words: &[&str]) -> Option<(Family, bool)> {
    let words = match words {
        ["a" | "the" | "my" | "this", rest @ ..] => rest,
        _ => words,
    };
    for &(family, names) in OBJECTS {
        if let Some(name) = names
            .iter()
            .find(|name| words.iter().copied().eq(name.split_whitespace()))
        {
            return Some((family, name.starts_with("light ")));
        }
    }
    matches!(words, ["screen" | "display"]).then_some((Family::Brightness, false))
}

fn collect_families<'a>(command: Words<'a, '_>, analysis: &mut Analysis<'a>) {
    let mut i = 0;
    while i < command.len() {
        let word = command.normalized[i];
        let tail = command.from(i);
        let mut matches = OBJECTS.iter().flat_map(|(family, names)| {
            names.iter().filter_map(move |name| {
                let n = name.split_whitespace().count();
                (tail.len() >= n
                    && tail.normalized[..n]
                        .iter()
                        .copied()
                        .eq(name.split_whitespace()))
                .then_some((*family, n))
            })
        });
        if let Some((family, n)) = matches.by_ref().max_by_key(|&(_, n)| n) {
            analysis.family(family, tail.take(n).span().unwrap(), "lexical");
            i += n;
            continue;
        }
        let family = match word {
            "lock" if i == 0 => Family::ScreenLock,
            "screen" | "display"
                if tail.len() == 1 && matches!(command.head(), "dim" | "brighten") =>
            {
                Family::Brightness
            }
            "darker"
                if !command.normalized.iter().any(|word| {
                    matches!(*word, "screen" | "display" | "brightness" | "backlight")
                }) =>
            {
                Family::Unknown
            }
            _ => direction(word)
                .or_else(|| scalar_verb(word))
                .and_then(|cue| cue.family)
                .unwrap_or(Family::Unknown),
        };
        if family != Family::Unknown {
            analysis.family(family, tail.tokens[0], "lexical");
        }
        i += 1;
    }
}

// Surface intent can be clear even when an object cannot be bound. Only
// coherent frames clear the abstention reason and reach typed validation.
fn unbound_operation<'a>(body: Words<'a, '_>) -> Option<(Operation, Span<'a>)> {
    use Operation::*;
    let &head = body.normalized.first()?;
    let operation = match head {
        "open" | "show" | "launch" | "start" | "run" | "load" => Open,
        "close" | "quit" | "exit" => Close,
        "set" | "put" => SetLevel,
        "enable" | "activate" => Enable,
        "disable" | "deactivate" => Disable,
        "lock" => Activate,
        head => scalar_verb(head)?.operation,
    };
    Some((operation, body.tokens[0]))
}

#[derive(Clone, Copy)]
struct Direction {
    operation: Operation,
    family: Option<Family>,
}

fn scalar_verb(head: &str) -> Option<Direction> {
    use Operation::*;
    let (operation, family) = match head {
        "raise" | "increase" | "boost" => (Increase, None),
        "lower" | "decrease" | "reduce" | "drop" => (Decrease, None),
        "brighten" => (Increase, Some(Family::Brightness)),
        "dim" => (Decrease, Some(Family::Brightness)),
        _ => return None,
    };
    Some(Direction { operation, family })
}

fn screenshot_interface<'a, 'w>(
    body: Words<'a, 'w>,
) -> Option<(Operation, Span<'a>, Words<'a, 'w>)> {
    let (operation, count) = match body.normalized {
        ["open" | "show", ..] => (Operation::Open, 1),
        ["activate", ..] => (Operation::Activate, 1),
        ["bring", "up", ..] => (Operation::Open, 2),
        _ => return None,
    };
    let object = body.from(count);
    matches!(
        object_family(object.normalized),
        Some((Family::Screenshot, _))
    )
    .then(|| {
        (
            operation,
            body.take(count).span().unwrap(),
            object.prefix(&["the"]),
        )
    })
}

fn property<'a>(body: Words<'a, '_>, analysis: &mut Analysis<'a>, contextual: bool) {
    let [head, ..] = body.normalized else { return };
    let cue = body.tokens[0];
    let rest = body.from(1);
    let dep = rest.prefix(&["the"]).prefix(&["my"]).prefix(&["this"]);
    match analysis.family {
        Family::Volume | Family::Brightness => scalar(body, analysis, contextual),
        Family::DarkMode | Family::Dnd => state(body, analysis),
        Family::Screenshot => {
            if let Some((operation, cue, _)) = screenshot_interface(body) {
                analysis.operation(operation, cue, "predicate");
            }
        }
        Family::ScreenLock
            if *head == "lock" && matches!(dep.normalized, ["screen" | "computer" | "session"]) =>
        {
            analysis.operation(Operation::Activate, cue, "predicate");
        }
        _ => {}
    }
}

fn direction(word: &str) -> Option<Direction> {
    use Operation::*;
    let (operation, family) = match word {
        "up" => (Increase, None),
        "down" => (Decrease, None),
        "louder" => (Increase, Some(Family::Volume)),
        "quieter" | "softer" => (Decrease, Some(Family::Volume)),
        "brighter" => (Increase, Some(Family::Brightness)),
        "dimmer" | "darker" => (Decrease, Some(Family::Brightness)),
        _ => return None,
    };
    Some(Direction { operation, family })
}

fn small_step<'a, 'w>(words: Words<'a, 'w>) -> Words<'a, 'w> {
    words
        .suffix(&["a", "little"])
        .suffix(&["a", "bit"])
        .suffix(&["slightly"])
}

fn scalar<'a>(body: Words<'a, '_>, analysis: &mut Analysis<'a>, contextual: bool) {
    use Operation::*;
    let head = body.head();
    let action = if matches!(
        head,
        "set"
            | "put"
            | "adjust"
            | "change"
            | "raise"
            | "lower"
            | "increase"
            | "decrease"
            | "reduce"
            | "drop"
            | "boost"
            | "dim"
            | "brighten"
            | "turn"
            | "bring"
            | "make"
    ) {
        body.from(1)
    } else {
        body
    };
    let rel = action
        .normalized
        .iter()
        .position(|word| matches!(*word, "to" | "at" | "by"));
    let (phrase, relation, amount) = if let Some(i) = rel {
        (
            action.take(i),
            Some(action.normalized[i]),
            action.from(i + 1),
        )
    } else {
        let start = (1..action.len())
            .find(|&i| is_amount(action.from(i)))
            .unwrap_or(action.len());
        (action.take(start), None, action.from(start))
    };
    let mut object = small_step(phrase);
    let mut directions = Vec::new();
    let verb_direction = scalar_verb(head);
    if let Some(operation) = verb_direction {
        directions.push((operation, body.tokens[0]));
    }
    if matches!(head, "turn" | "bring") && matches!(object.head(), "up" | "down") {
        directions.push((direction(object.head()).unwrap(), object.tokens[0]));
        object = object.from(1);
    }
    if let Some((&word, span)) = object.normalized.last().zip(object.tokens.last())
        && let Some(op) = direction(word)
        && (matches!(head, "turn" | "bring" | "make")
            || verb_direction.is_some()
            || matches!(
                analysis.speech_act,
                SpeechAct::IndirectRequest | SpeechAct::Preference
            ))
    {
        directions.push((op, *span));
        object = small_step(object.take(object.len() - 1));
    }
    let object_matches = match object.normalized {
        ["it"] => contextual,
        _ => {
            matches!(object_family(object.normalized), Some((family, _)) if family == analysis.family)
        }
    };
    if !object_matches {
        return;
    }
    for &(direction, cue) in &directions {
        analysis.operation(direction.operation, cue, "direction");
    }
    if directions.iter().any(|(direction, _)| {
        direction
            .family
            .is_some_and(|family| family != analysis.family)
    }) {
        analysis.operation = Unknown;
        analysis.reason = Some("incompatible_operation");
        return;
    }
    if directions.first().is_some_and(|&(first, _)| {
        directions
            .iter()
            .any(|&(cue, _)| cue.operation != first.operation)
    }) || amount
        .normalized
        .iter()
        .any(|word| matches!(*word, "to" | "at" | "by"))
    {
        analysis.conflicting_operations();
        return;
    }

    let direction = directions.first().map(|&(cue, _)| cue.operation);
    let setting_verb = matches!(head, "set" | "put" | "adjust" | "change");
    let elliptical = match analysis.speech_act {
        SpeechAct::Ambiguous if action.len() == body.len() && relation == Some("at") => {
            analysis.speech_act = SpeechAct::IndirectRequest;
            true
        }
        SpeechAct::IndirectRequest | SpeechAct::Preference if action.len() == body.len() => true,
        _ => false,
    };
    match relation {
        Some("to" | "at")
            if setting_verb || elliptical || (relation == Some("to") && direction.is_some()) =>
        {
            analysis.operation(SetLevel, action.tokens[phrase.len()], "absolute_relation");
            numeric_slot(analysis, amount, Relation::AbsoluteTarget);
        }
        Some("by") if direction.is_some() => {
            let op = if direction == Some(Increase) {
                RelativeIncrease
            } else {
                RelativeDecrease
            };
            analysis.operation(op, action.tokens[phrase.len()], "relative_relation");
            numeric_slot(analysis, amount, Relation::RelativeAmount);
            analysis.reason = Some("custom_relative_amount_unsupported");
        }
        None if !amount.is_empty() => {
            numeric_slot(analysis, amount, Relation::UnspecifiedAmount);
            analysis.reason = Some("unspecified_amount_relation");
        }
        None if setting_verb && direction.is_none() => {
            analysis.operation(SetLevel, body.tokens[0], "setting_predicate");
        }
        None if direction.is_some() => {}
        _ => {
            analysis.operation = Unknown;
            analysis.reason = Some("unsupported_operation");
        }
    }
}

fn is_amount(words: Words<'_, '_>) -> bool {
    let number = words
        .suffix(&["percentage", "points"])
        .suffix(&["percentage", "point"]);
    number
        .span()
        .is_some_and(|span| !matches!(parse_percent(span.text), Err(NumberError::Invalid)))
}

fn numeric_slot<'a>(analysis: &mut Analysis<'a>, amount: Words<'a, '_>, relation: Relation) {
    let span = amount.span();
    analysis.parameter = span.map(|span| Slot {
        parameter: Parameter::Level,
        relation,
        span,
        specified: !matches!(
            amount.normalized,
            ["a", "specific" | "certain", "percentage" | "level"]
                | ["some", "level" | "percentage"]
        ),
    });
}

fn state<'a>(body: Words<'a, '_>, analysis: &mut Analysis<'a>) {
    use Operation::*;
    let head = body.head();
    let rest = body.from(1);
    let mut object = rest;
    let mut states = Vec::new();
    if let Some(op) = match head {
        "enable" | "activate" => Some(Enable),
        "disable" | "deactivate" => Some(Disable),
        _ => None,
    } {
        states.push((op, body.tokens[0]));
    }
    if matches!(head, "turn" | "switch")
        && let Some(op) = state_particle(object.head())
    {
        states.push((op, object.tokens[0]));
        object = object.from(1);
    }
    if let Some((&word, span)) = object.normalized.last().zip(object.tokens.last())
        && let Some(op) = state_particle(word)
        && matches!(
            head,
            "turn" | "switch" | "enable" | "disable" | "activate" | "deactivate"
        )
    {
        states.push((op, *span));
        object = object.take(object.len() - 1);
    }
    let destination = head == "switch"
        && (object.normalized.starts_with(&["to"])
            || object.normalized.starts_with(&["back", "to"]));
    if destination {
        object = object.prefix(&["back"]).prefix(&["to"]);
    }
    let preference =
        matches!(analysis.speech_act, SpeechAct::Preference) && analysis.family == Family::DarkMode;
    if preference {
        object = body.prefix(&["use"]);
    }
    let generic = matches!(head, "set" | "adjust" | "change" | "turn" | "switch");
    if generic {
        object = object.suffix(&["setting"]);
    }

    if analysis.family == Family::Dnd {
        let op = match (head, rest.normalized) {
            (
                "let" | "allow",
                ["notifications", "through"] | ["notifications", "through", "again"],
            ) => Some(Disable),
            ("silence" | "suppress", ["notifications"] | ["my", "notifications"]) => Some(Enable),
            _ => None,
        };
        if let Some(op) = op {
            analysis.operation(op, body.tokens[0], "notification_predicate");
            return;
        }
        // Turning off notifications is not equivalent to toggling DND.
        if !object
            .normalized
            .iter()
            .any(|word| matches!(*word, "dnd" | "disturb"))
        {
            return;
        }
    }
    let Some((family, light)) = object_family(object.normalized) else {
        return;
    };
    if family != analysis.family {
        return;
    }
    if destination || preference {
        states.push((if light { Disable } else { Enable }, object.span().unwrap()));
    } else if light {
        return;
    }
    for &(op, cue) in &states {
        analysis.operation(op, cue, "state");
    }
    if let Some(&(first, span)) = states.first() {
        if states.iter().any(|&(op, _)| op != first) {
            analysis.conflicting_operations();
        } else {
            analysis.parameter = Some(Slot {
                parameter: Parameter::State,
                relation: Relation::State,
                span,
                specified: true,
            });
        }
    } else if generic {
        analysis.operation(UnspecifiedState, body.tokens[0], "setting_predicate");
    }
}

fn state_particle(word: &str) -> Option<Operation> {
    match word {
        "on" => Some(Operation::Enable),
        "off" => Some(Operation::Disable),
        _ => None,
    }
}

fn physical(body: Words<'_, '_>) -> bool {
    matches!(
        body.normalized,
        [
            "raise" | "lower",
            "the" | "my",
            "monitor" | "screen" | "display"
        ] | ["raise" | "lower", "monitor" | "screen" | "display"]
    )
}
