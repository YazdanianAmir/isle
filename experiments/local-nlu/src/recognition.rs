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
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Proposal<'a> {
    NoMatch,
    Ambiguous,
    Candidate(Candidate<'a>),
    /// Whole patterns that overlap. Slot validation can rule out an unbound
    /// application or an unparseable level before deciding whether they conflict.
    Matches(Vec<Candidate<'a>>),
}

/// The comparison boundary. An engine can borrow slots directly from the request.
pub trait IntentRecognizer {
    fn explain<'a>(&self, text: &'a str) -> (Proposal<'a>, Option<serde_json::Value>) {
        (self.propose(text), None)
    }
    /// Resolve through the engine's request routing and the typed validation boundary.
    fn resolve(&self, text: &str, catalog: &Catalog) -> RecognitionOutcome {
        resolve_proposal(self.propose(text), text, catalog)
    }

    fn explain_resolved(
        &self,
        text: &str,
        catalog: &Catalog,
    ) -> (RecognitionOutcome, Option<serde_json::Value>) {
        let (proposal, trace) = self.explain(text);
        (resolve_proposal(proposal, text, catalog), trace)
    }

    /// Propose an interpretation of one complete request.
    fn propose<'a>(&self, _text: &'a str) -> Proposal<'a> {
        Proposal::NoMatch
    }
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

/// Resolve proposed parameters and apply request guards around known entity spans.
pub fn recognize(
    engine: &(impl IntentRecognizer + ?Sized),
    text: &str,
    catalog: &Catalog,
) -> RecognitionOutcome {
    engine.resolve(text, catalog)
}

pub fn resolve_proposal(proposal: Proposal, text: &str, catalog: &Catalog) -> RecognitionOutcome {
    match proposal {
        Proposal::NoMatch => {
            request_guard(text, None, false).unwrap_or(RecognitionOutcome::Unsupported)
        }
        Proposal::Ambiguous => request_guard(text, None, false).unwrap_or(intent_ambiguity()),
        Proposal::Candidate(candidate) => resolve_matches([candidate], text, catalog),
        Proposal::Matches(candidates) => resolve_matches(candidates, text, catalog),
    }
}

fn intent_ambiguity() -> RecognitionOutcome {
    RecognitionOutcome::Ambiguous {
        ambiguity: Ambiguity::Intent,
    }
}

fn resolve_matches<'a>(
    candidates: impl IntoIterator<Item = Candidate<'a>>,
    text: &str,
    catalog: &Catalog,
) -> RecognitionOutcome {
    let mut matched = None;
    let mut fallback = None;
    for candidate in candidates {
        let result = validate(candidate, catalog);
        let dnd = matches!(candidate, Candidate::Dnd(_));
        let app = match candidate {
            Candidate::OpenApp(name) | Candidate::CloseApp(name) => Some(name),
            _ => None,
        };
        if let Err(
            outcome @ (RecognitionOutcome::MissingParameters { .. }
            | RecognitionOutcome::Rejected {
                reason: Rejection::UnknownApplication | Rejection::InvalidLevel,
            }),
        ) = result
        {
            if !matches!(
                fallback,
                Some((RecognitionOutcome::MissingParameters { .. }, _))
            ) {
                fallback = Some((outcome, dnd));
            }
            continue;
        }

        let outcome = request_guard(text, app, dnd).unwrap_or(match result {
            Ok(intention) => RecognitionOutcome::Recognized { intention },
            Err(outcome) => outcome,
        });
        if matched
            .as_ref()
            .is_some_and(|previous| *previous != outcome)
        {
            return intent_ambiguity();
        }
        matched = Some(outcome);
    }
    matched.unwrap_or_else(|| {
        let (outcome, dnd) = fallback.unwrap_or((RecognitionOutcome::Unsupported, false));
        request_guard(text, None, dnd).unwrap_or(outcome)
    })
}
