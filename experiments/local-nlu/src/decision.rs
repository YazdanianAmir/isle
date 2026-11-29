// SPDX-License-Identifier: GPL-3.0-or-later

use crate::{intent::Intent, recognition::RecognitionOutcome};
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
            let question = match intention {
                Intent::CloseApp { application } => format!("Close {}?", application.display_name),
                Intent::LockScreen => "Lock the screen?".into(),
                _ => "Apply the proposed desktop action?".into(),
            };
            Decision::RequiresConfirmation { question }
        }
        RecognitionOutcome::Rejected { .. } => Decision::Rejected,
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
