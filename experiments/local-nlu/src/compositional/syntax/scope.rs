// SPDX-License-Identifier: GPL-3.0-or-later

use super::{
    Ambiguity, Family, Negation, Operation, RecognitionOutcome, Rejection, Span, SpeechAct, Words,
    ambiguous, object_family, rejected,
};

pub(super) fn sentence_boundary(
    command: Words<'_, '_>,
    app: Option<Span<'_>>,
    contextual_start: Option<usize>,
) -> bool {
    command.tokens.windows(2).any(|pair| {
        contextual_start != Some(pair[1].start)
            && !app.is_some_and(|app| app.covers(pair[0]) && app.covers(pair[1]))
            && command.input[pair[0].end..pair[1].start]
                .contains(['.', '!', '?', '…', '！', '？', '。'])
    })
}

pub(super) fn speech_frame<'a, 'w>(full: Words<'a, 'w>) -> (Words<'a, 'w>, SpeechAct) {
    use SpeechAct::*;
    let words = full.normalized;
    let (start, act) = match words {
        ["can" | "could" | "would" | "will", "you", ..] => (2, PoliteRequest),
        ["i'd", "like" | "prefer", "to", ..] => (3, Preference),
        ["i", "would", "like" | "prefer", "to", ..] => (4, Preference),
        ["i'd", "prefer", ..] => (2, Preference),
        ["i", "would", "prefer", ..] => (3, Preference),
        ["i", "need" | "want", "to", ..] => (3, IndirectRequest),
        ["i", "need" | "want", ..] => (2, IndirectRequest),
        [head, ..] if directive(head) || *head == "please" => (0, Command),
        _ => (0, Ambiguous),
    };
    (full.from(start).prefix(&["please"]), act)
}

fn directive(word: &str) -> bool {
    matches!(
        word,
        "open"
            | "close"
            | "quit"
            | "exit"
            | "launch"
            | "start"
            | "run"
            | "load"
            | "show"
            | "lock"
            | "bring"
            | "shut"
            | "turn"
            | "switch"
            | "set"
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
            | "make"
            | "enable"
            | "disable"
            | "activate"
            | "deactivate"
            | "let"
            | "allow"
            | "silence"
            | "suppress"
            | "take"
            | "capture"
            | "save"
            | "mute"
            | "unmute"
            | "skip"
            | "play"
            | "delete"
            | "send"
            | "restart"
            | "reboot"
            | "log"
            | "turning"
    )
}

pub(super) fn guard(
    full: Words<'_, '_>,
    app: Option<Span<'_>>,
    preference: bool,
    negation: &mut Negation,
) -> Option<(SpeechAct, RecognitionOutcome, &'static str)> {
    use SpeechAct::*;
    let visible: Vec<_> = full
        .tokens
        .iter()
        .zip(full.normalized)
        .map(|(span, &word)| {
            if app.is_some_and(|name| name.covers(*span)) {
                "appname"
            } else {
                word
            }
        })
        .collect();
    let outside = app.map_or([full.input, ""], |span| {
        [&full.input[..span.start], &full.input[span.end..]]
    });
    let has_char = |chars: &[char]| outside.iter().any(|text| text.contains(chars));
    let has = |words: &[&str]| visible.iter().any(|word| words.contains(word));
    let fail = |act, rejection, reason| Some((act, rejected(rejection), reason));

    for (i, word) in visible.iter().enumerate() {
        if *word == "not"
            && i > 0
            && visible[i - 1] == "do"
            && visible.get(i + 1) == Some(&"disturb")
            && full.input[full.tokens[i - 1].end..full.tokens[i].start]
                .trim()
                .is_empty()
            && full.input[full.tokens[i].end..full.tokens[i + 1].start]
                .trim()
                .is_empty()
            && i > 1
            && !full.input[full.tokens[i - 2].end..full.tokens[i - 1].start]
                .contains(['.', '!', '?', '。'])
        {
            *negation = Negation::SettingName;
        } else if matches!(*word, "not" | "never" | "cannot" | "no") || word.ends_with("n't") {
            if preference && i == 1 && *word == "don't" {
                *negation = Negation::NotificationPreference;
            } else {
                *negation = Negation::UnresolvedOrProhibition;
                return fail(
                    NegatedCommand,
                    Rejection::Negated,
                    "unresolved_negation_or_prohibition",
                );
            }
        }
    }

    if has(&["if", "suppose", "assuming", "unless", "imagine", "whenever"]) {
        return fail(
            Hypothetical,
            Rejection::QuotedOrReported,
            "conditional_or_hypothetical",
        );
    }
    if has_char(&['"', '“', '”', '‘', '«', '»', '`'])
        || has(&["said", "says", "told", "asked", "asks", "wrote", "read"])
        || full.tokens.iter().any(|span| {
            !app.is_some_and(|name| name.covers(*span))
                && (span.text.starts_with('\'') || span.text.ends_with(['\'', '’']))
        })
    {
        return fail(
            QuotedOrReported,
            Rejection::QuotedOrReported,
            "quotation_or_report",
        );
    }
    let polite = matches!(
        visible.as_slice(),
        ["can" | "could" | "would" | "will", "you", ..]
    );
    if !polite
        && (has_char(&['?', '？'])
            || matches!(
                visible.first(),
                Some(
                    &("how"
                        | "what"
                        | "what's"
                        | "why"
                        | "when"
                        | "where"
                        | "who"
                        | "is"
                        | "are"
                        | "does"
                        | "do"
                        | "did"
                        | "can"
                        | "could"
                        | "would"
                        | "will"
                        | "should")
                )
            ) && !visible.starts_with(&["do", "not", "disturb"]))
    {
        return fail(
            InformationalQuestion,
            Rejection::InformationalQuestion,
            "informational_question",
        );
    }
    if has_char(&[';', '\n', '\r'])
        || has(&["then", "but", "also"])
        || visible.windows(2).any(|pair| {
            pair[0] == "and"
                && (directive(pair[1]) || matches!(pair[1], "up" | "down" | "on" | "off"))
        })
    {
        return fail(
            CompoundRequest,
            Rejection::CompoundRequest,
            "multiple_directives",
        );
    }
    if has(&["or", "either"]) {
        return Some((
            Alternatives,
            ambiguous(Ambiguity::Alternatives),
            "unresolved_alternatives",
        ));
    }
    None
}

pub(super) fn notification_preference(full: Words<'_, '_>) -> bool {
    matches!(
        full.suffix(&["right", "now"]).suffix(&["now"]).normalized,
        [
            "i",
            "don't",
            "want",
            "notifications",
            "interrupting" | "distracting",
            "me"
        ] | [
            "i",
            "don't",
            "want",
            "notifications",
            "to",
            "interrupt" | "distract",
            "me"
        ]
    ) && !full.input.contains(['?', '？'])
}

pub(super) type Context<'a, 'w> = (Option<Family>, Option<(Operation, Span<'a>)>, Words<'a, 'w>);

pub(super) fn contextual_clause<'a, 'w>(body: Words<'a, 'w>) -> Option<Context<'a, 'w>> {
    let split = body
        .normalized
        .iter()
        .skip(1)
        .position(|word| directive(word))?
        + 1;
    let left = body.take(split);
    let right = body.from(split);
    let complaint = left.suffix(&["right", "now"]);
    let [subject @ .., "too", quality] = complaint.normalized else {
        return match left.normalized {
            ["i'm", "stepping" | "walking", "away"]
            | ["i", "am", "stepping" | "walking", "away"]
            | ["i'm", "leaving"]
            | ["i", "am", "leaving"]
                if body.input[left.tokens[split - 1].end..right.tokens[0].start]
                    .contains([',', '.', '，', '。', '—']) =>
            {
                Some((None, None, right))
            }
            _ => None,
        };
    };
    let (family, operation) = match *quality {
        "loud" => (Family::Volume, Operation::Decrease),
        "quiet" => (Family::Volume, Operation::Increase),
        "bright" => (Family::Brightness, Operation::Decrease),
        "dim" => (Family::Brightness, Operation::Increase),
        "low" | "high" => {
            let [name @ .., "is"] = subject else {
                return None;
            };
            let (family, _) = object_family(name)?;
            if !matches!(family, Family::Volume | Family::Brightness) {
                return None;
            }
            (
                family,
                if *quality == "low" {
                    Operation::Increase
                } else {
                    Operation::Decrease
                },
            )
        }
        _ => return None,
    };
    let [name @ .., "is"] = subject else {
        return matches!(subject, [] | ["it's"] | ["a", "bit"] | ["it's", "a", "bit"]).then(|| {
            (
                Some(family),
                Some((operation, complaint.tokens[complaint.len() - 1])),
                right,
            )
        });
    };
    let (named, _) = object_family(name)?;
    (named == family).then(|| {
        (
            Some(family),
            Some((operation, complaint.tokens[complaint.len() - 1])),
            right,
        )
    })
}
