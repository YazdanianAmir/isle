// SPDX-License-Identifier: GPL-3.0-or-later

use crate::{
    intent::{Adjustment, Intent, SwitchState},
    recognition::{Ambiguity, Parameter, RecognitionOutcome},
};
use serde::Serialize;
use serde_json::Value;

/// A dry-run recommendation. The experiment has no executor.
#[derive(Debug, PartialEq, Eq, Serialize)]
#[serde(tag = "status", rename_all = "snake_case")]
pub enum Decision {
    AutomaticEligible,
    RequiresConfirmation { question: String },
    RequiresClarification { question: &'static str },
    Rejected,
    Unsupported,
}

pub fn decide(outcome: &RecognitionOutcome, trace: Option<&Value>, grammar_only: bool) -> Decision {
    match outcome {
        RecognitionOutcome::Recognized { intention } => {
            let grammar = grammar_only || trace.is_some_and(|d| d["route"] == "grammar");
            let sensitive = matches!(intention, Intent::CloseApp { .. } | Intent::LockScreen);
            if grammar && !sensitive {
                return Decision::AutomaticEligible;
            }
            Decision::RequiresConfirmation {
                question: confirmation(intention),
            }
        }
        RecognitionOutcome::Rejected { .. } => Decision::Rejected,
        outcome @ (RecognitionOutcome::Ambiguous { .. }
        | RecognitionOutcome::MissingParameters { .. })
            if trace.is_some_and(|d| d["compositional"] == true) =>
        {
            Decision::RequiresClarification {
                question: match outcome {
                    RecognitionOutcome::MissingParameters {
                        parameter: Parameter::Application,
                    } => "Which application did you mean?",
                    RecognitionOutcome::MissingParameters {
                        parameter: Parameter::Level,
                    } => "What percentage should I set?",
                    RecognitionOutcome::MissingParameters {
                        parameter: Parameter::State,
                    } => "Should I turn the setting on or off?",
                    RecognitionOutcome::Ambiguous {
                        ambiguity: Ambiguity::Applications { .. },
                    } => "Which matching application did you mean?",
                    RecognitionOutcome::Ambiguous {
                        ambiguity: Ambiguity::Alternatives,
                    } => "Which of those alternatives did you mean?",
                    _ => "Which action or target did you mean?",
                },
            }
        }
        RecognitionOutcome::Ambiguous { .. } | RecognitionOutcome::MissingParameters { .. } => {
            Decision::RequiresClarification {
                question: "Which action or target did you mean?",
            }
        }
        RecognitionOutcome::Unsupported
            if trace.is_some_and(|d| {
                d["stage"] == "property" && d["candidate_outcome"]["outcome"] == "recognized"
            }) =>
        {
            Decision::RequiresClarification {
                question: "Which desktop property did you mean to change?",
            }
        }
        RecognitionOutcome::Unsupported => Decision::Unsupported,
    }
}

fn confirmation(intent: &Intent) -> String {
    match intent {
        Intent::OpenApp { application } => format!("Open {}?", application.display_name),
        Intent::CloseApp { application } => format!("Close {}?", application.display_name),
        Intent::Volume { adjustment } => adjustment_question("the volume", adjustment),
        Intent::Brightness { adjustment } => adjustment_question("brightness", adjustment),
        Intent::DarkMode { state } => switch_question("dark mode", *state),
        Intent::Dnd { state } => switch_question("Do Not Disturb", *state),
        Intent::OpenScreenshotInterface => "Open the screenshot interface?".into(),
        Intent::LockScreen => "Lock the screen?".into(),
    }
}

fn adjustment_question(property: &str, adjustment: &Adjustment) -> String {
    match adjustment {
        Adjustment::Set { level } => format!("Set {property} to {}%?", level.get()),
        Adjustment::Increase => format!("Increase {property} by one step?"),
        Adjustment::Decrease => format!("Decrease {property} by one step?"),
    }
}

fn switch_question(property: &str, state: SwitchState) -> String {
    let verb = match state {
        SwitchState::Enable => "Enable",
        SwitchState::Disable => "Disable",
    };
    format!("{verb} {property}?")
}

#[cfg(test)]
mod tests {
    use super::{Decision, decide};
    use crate::recognition::RecognitionOutcome;
    use serde_json::{Value, json};

    #[test]
    fn typed_actions_have_specific_questions_and_keep_their_policy() {
        let app = json!({"display_name": "Firefox Developer Edition", "desktop_id": "firefox-dev.desktop"});
        let mut cases = vec![
            (
                json!({"intent": "open_app", "application": app}),
                "Open Firefox Developer Edition?".to_owned(),
                false,
            ),
            (
                json!({"intent": "close_app", "application": app}),
                "Close Firefox Developer Edition?".to_owned(),
                true,
            ),
            (
                json!({"intent": "open_screenshot_interface"}),
                "Open the screenshot interface?".to_owned(),
                false,
            ),
            (
                json!({"intent": "lock_screen"}),
                "Lock the screen?".to_owned(),
                true,
            ),
        ];
        for (intent, property) in [("volume", "the volume"), ("brightness", "brightness")] {
            for (kind, question) in [
                ("increase", format!("Increase {property} by one step?")),
                ("decrease", format!("Decrease {property} by one step?")),
            ] {
                cases.push((
                    json!({"intent": intent, "adjustment": {"kind": kind}}),
                    question,
                    false,
                ));
            }
            cases.push((
                json!({"intent": intent, "adjustment": {"kind": "set", "level": 55.5}}),
                format!("Set {property} to 55.5%?"),
                false,
            ));
        }
        for (intent, property) in [("dark_mode", "dark mode"), ("dnd", "Do Not Disturb")] {
            for (state, verb) in [("enable", "Enable"), ("disable", "Disable")] {
                cases.push((
                    json!({"intent": intent, "state": state}),
                    format!("{verb} {property}?"),
                    false,
                ));
            }
        }
        for (intention, question, sensitive) in cases {
            let outcome =
                serde_json::from_value(json!({"outcome": "recognized", "intention": intention}))
                    .unwrap();
            let confirmation = Decision::RequiresConfirmation { question };
            let eligible = if sensitive {
                &confirmation
            } else {
                &Decision::AutomaticEligible
            };
            assert_eq!(decide(&outcome, None, true), *eligible);
            assert_eq!(
                decide(&outcome, Some(&json!({"route": "grammar"})), false),
                *eligible
            );
            assert_eq!(
                decide(
                    &outcome,
                    Some(&json!({"route": "semantic_recovered"})),
                    false
                ),
                confirmation
            );
            assert_eq!(decide(&outcome, None, false), confirmation);
        }
    }

    #[test]
    fn non_action_policy_preserves_clarification_and_decline() {
        for (input, expected) in [
            (
                json!({"outcome": "rejected", "reason": "negated"}),
                Decision::Rejected,
            ),
            (json!({"outcome": "unsupported"}), Decision::Unsupported),
            (
                json!({"outcome": "ambiguous", "ambiguity": {"kind":"intent"}}),
                Decision::RequiresClarification {
                    question: "Which action or target did you mean?",
                },
            ),
            (
                json!({"outcome": "missing_parameters", "parameter": "level"}),
                Decision::RequiresClarification {
                    question: "Which action or target did you mean?",
                },
            ),
        ] {
            let outcome: RecognitionOutcome = serde_json::from_value(input).unwrap();
            assert_eq!(decide(&outcome, None, true), expected);
            assert_eq!(decide(&outcome, None, false), expected);
        }
        let trace: Value =
            json!({"stage": "property", "candidate_outcome": {"outcome": "recognized"}});
        assert_eq!(
            decide(&RecognitionOutcome::Unsupported, Some(&trace), false),
            Decision::RequiresClarification {
                question: "Which desktop property did you mean to change?"
            }
        );
    }
}
