// SPDX-License-Identifier: GPL-3.0-or-later

use serde::{Deserialize, Serialize};

use crate::{
    catalog::Catalog,
    intent::{ApplicationTarget, Intent, SwitchState},
    validation::{request_guard, validate},
};

/// A level slot borrowed from the input, or a proposed relative direction.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum ProposedAdjustment<'a> {
    Set(&'a str),
    Increase,
    Decrease,
}

/// An engine's interpretation before entity resolution and parameter validation.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Candidate<'a> {
    OpenApp(&'a str),
    CloseApp(&'a str),
    Volume(ProposedAdjustment<'a>),
    Brightness(ProposedAdjustment<'a>),
    DarkMode(Option<SwitchState>),
    Dnd(Option<SwitchState>),
    OpenScreenshotInterface,
    LockScreen,
}

/// A recognizer can decline to classify or indicate competing intentions.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Proposal<'a> {
    NoMatch,
    Ambiguous,
    Candidate(Candidate<'a>),
}

/// The comparison boundary. An engine can borrow slots directly from the request.
pub trait IntentRecognizer {
    /// Propose an interpretation of one complete request.
    fn propose<'a>(&self, text: &'a str) -> Proposal<'a>;
}

/// A required slot that the request left empty.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Parameter {
    Application,
    Level,
    State,
}

/// A request guard or parameter check that prevented recognition.
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Rejection {
    Negated,
    InformationalQuestion,
    QuotedOrReported,
    CompoundRequest,
    UnknownApplication,
    ApplicationNotRunning,
    InvalidLevel,
    LevelOutOfRange,
}

/// Where the request admitted more than one plausible choice.
#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum Ambiguity {
    Applications { candidates: Vec<ApplicationTarget> },
    Alternatives,
    Intent,
}

/// A recognition report. Even a recognized intent has no execution side effect.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
#[serde(tag = "outcome", rename_all = "snake_case", deny_unknown_fields)]
pub enum RecognitionOutcome {
    Recognized { intention: Intent },
    Unsupported,
    Ambiguous { ambiguity: Ambiguity },
    MissingParameters { parameter: Parameter },
    Rejected { reason: Rejection },
}

/// Apply common request guards, then resolve and validate the proposed parameters.
pub fn recognize(
    engine: &(impl IntentRecognizer + ?Sized),
    text: &str,
    catalog: &Catalog,
) -> RecognitionOutcome {
    if let Some(outcome) = request_guard(text) {
        return outcome;
    }

    let candidate = match engine.propose(text) {
        Proposal::NoMatch => return RecognitionOutcome::Unsupported,
        Proposal::Ambiguous => {
            return RecognitionOutcome::Ambiguous {
                ambiguity: Ambiguity::Intent,
            };
        }
        Proposal::Candidate(candidate) => candidate,
    };

    match validate(candidate, catalog) {
        Ok(intention) => RecognitionOutcome::Recognized { intention },
        Err(outcome) => outcome,
    }
}
