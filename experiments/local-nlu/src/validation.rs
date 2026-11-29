// SPDX-License-Identifier: GPL-3.0-or-later

use std::borrow::Cow;

use crate::{
    catalog::{Catalog, Resolution},
    intent::{Adjustment, Intent, SwitchState},
    number::{NumberError, parse_percent},
    recognition::{
        Ambiguity, Candidate, Parameter, ProposedAdjustment, RecognitionOutcome, Rejection,
    },
};

/// Conservative checks for obvious English cases, independent of the engine.
/// A request passing these checks still needs whole-utterance interpretation.
pub(crate) fn request_guard(
    text: &str,
    known_app: Option<&str>,
    dnd: bool,
) -> Option<RecognitionOutcome> {
    let directive = without_known_app(text, known_app);
    let normalized = directive.to_lowercase().replace('’', "'");
    let words = words(&normalized).collect::<Vec<_>>();

    // "Do Not Disturb" is the name of a setting when the candidate targets it.
    let negation = words.iter().enumerate().any(|(i, word)| match *word {
        "not" => !(dnd && i > 0 && words[i - 1] == "do" && words.get(i + 1) == Some(&"disturb")),
        "never" | "cannot" => true,
        _ => word.ends_with("n't"),
    });
    if negation {
        return rejected(Rejection::Negated);
    }

    let polite = matches!(
        words.as_slice(),
        ["can" | "could" | "would" | "will", "you", ..]
    );
    let question = matches!(
        words.first(),
        Some(
            &("how"
                | "what"
                | "why"
                | "when"
                | "where"
                | "who"
                | "is"
                | "are"
                | "does"
                | "do"
                | "can"
                | "could"
                | "would"
                | "will")
        )
    );
    if !polite && (question || directive.contains('?')) {
        return rejected(Rejection::InformationalQuestion);
    }

    if directive.contains(['"', '“', '”'])
        || matches!(
            words.as_slice(),
            ["if" | "suppose", ..] | ["someone", "told", ..]
        )
    {
        return rejected(Rejection::QuotedOrReported);
    }

    if text.contains(';')
        || words.iter().any(|word| matches!(*word, "then" | "but"))
        || self::words(&text.to_lowercase())
            .collect::<Vec<_>>()
            .windows(2)
            .any(|pair| pair[0] == "and" && directive_word(pair[1]))
    {
        return rejected(Rejection::CompoundRequest);
    }

    if words.contains(&"or") {
        return Some(RecognitionOutcome::Ambiguous {
            ambiguity: Ambiguity::Alternatives,
        });
    }

    None
}

fn words(text: &str) -> impl Iterator<Item = &str> {
    text.split(|ch: char| !ch.is_alphanumeric() && ch != '\'')
        .filter(|word| !word.is_empty())
}

fn directive_word(word: &str) -> bool {
    matches!(
        word,
        "open"
            | "close"
            | "launch"
            | "start"
            | "quit"
            | "set"
            | "turn"
            | "enable"
            | "disable"
            | "increase"
            | "decrease"
            | "mute"
            | "unmute"
            | "lock"
            | "screenshot"
            | "up"
            | "down"
            | "on"
            | "off"
    )
}

// Protect only an exact catalog match borrowed from this occurrence in the input.
// A detached string with the same spelling gives no evidence of its location.
fn without_known_app<'a>(text: &'a str, app: Option<&str>) -> Cow<'a, str> {
    if let Some(app) = app
        && let Some(start) = (app.as_ptr() as usize).checked_sub(text.as_ptr() as usize)
        && let Some(end) = start.checked_add(app.len())
        && text.get(start..end) == Some(app)
    {
        Cow::Owned(format!("{} appname {}", &text[..start], &text[end..]))
    } else {
        Cow::Borrowed(text)
    }
}

fn rejected(reason: Rejection) -> Option<RecognitionOutcome> {
    Some(RecognitionOutcome::Rejected { reason })
}

/// Resolve and validate all parameters for a candidate without side effects.
pub(crate) fn validate(
    candidate: Candidate<'_>,
    catalog: &Catalog,
) -> Result<Intent, RecognitionOutcome> {
    match candidate {
        Candidate::OpenApp(name) => application(name, catalog, false),
        Candidate::CloseApp(name) => application(name, catalog, true),
        Candidate::Volume(raw) => adjustment(raw).map(|adjustment| Intent::Volume { adjustment }),
        Candidate::Brightness(raw) => {
            adjustment(raw).map(|adjustment| Intent::Brightness { adjustment })
        }
        Candidate::DarkMode(state) => switch(state).map(|state| Intent::DarkMode { state }),
        Candidate::Dnd(state) => switch(state).map(|state| Intent::Dnd { state }),
        Candidate::OpenScreenshotInterface => Ok(Intent::OpenScreenshotInterface),
        Candidate::LockScreen => Ok(Intent::LockScreen),
    }
}

fn application(
    name: &str,
    catalog: &Catalog,
    running_only: bool,
) -> Result<Intent, RecognitionOutcome> {
    if name.trim().is_empty() {
        return Err(RecognitionOutcome::MissingParameters {
            parameter: Parameter::Application,
        });
    }
    match catalog.resolve(name, running_only) {
        Resolution::Unknown => Err(RecognitionOutcome::Rejected {
            reason: Rejection::UnknownApplication,
        }),
        Resolution::NotRunning => Err(RecognitionOutcome::Rejected {
            reason: Rejection::ApplicationNotRunning,
        }),
        Resolution::Ambiguous(candidates) => Err(RecognitionOutcome::Ambiguous {
            ambiguity: Ambiguity::Applications { candidates },
        }),
        Resolution::Unique(app) => {
            let application = app.target();
            Ok(if running_only {
                Intent::CloseApp { application }
            } else {
                Intent::OpenApp { application }
            })
        }
    }
}

fn adjustment(raw: ProposedAdjustment<'_>) -> Result<Adjustment, RecognitionOutcome> {
    match raw {
        ProposedAdjustment::Increase => Ok(Adjustment::Increase),
        ProposedAdjustment::Decrease => Ok(Adjustment::Decrease),
        ProposedAdjustment::Set(text) if text.trim().is_empty() => {
            Err(RecognitionOutcome::MissingParameters {
                parameter: Parameter::Level,
            })
        }
        ProposedAdjustment::Set(text) => match parse_percent(text) {
            Ok(level) => Ok(Adjustment::Set { level }),
            Err(error) => Err(RecognitionOutcome::Rejected {
                reason: match error {
                    NumberError::Invalid => Rejection::InvalidLevel,
                    NumberError::OutOfRange => Rejection::LevelOutOfRange,
                },
            }),
        },
    }
}

fn switch(state: Option<SwitchState>) -> Result<SwitchState, RecognitionOutcome> {
    state.ok_or(RecognitionOutcome::MissingParameters {
        parameter: Parameter::State,
    })
}
