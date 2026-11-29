// SPDX-License-Identifier: GPL-3.0-or-later

//! Bounded English interpretation with independent family, operation and scope evidence.

mod syntax;

use serde::Serialize;
use serde_json::{Value, json};

use crate::{
    catalog::Catalog,
    grammar::GrammarRecognizer,
    intent::SwitchState,
    recognition::{
        Ambiguity, Candidate, IntentRecognizer, ProposedAdjustment, RecognitionOutcome, Rejection,
        resolve_proposal,
    },
    validation::{request_guard, validate},
};

use syntax::{Analysis, Family, Operation, SpeechAct, interpret};

pub struct CompositionalRecognizer;

impl IntentRecognizer for CompositionalRecognizer {
    fn resolve(&self, text: &str, catalog: &Catalog) -> RecognitionOutcome {
        route(text, catalog).outcome
    }

    fn explain_resolved(
        &self,
        text: &str,
        catalog: &Catalog,
    ) -> (RecognitionOutcome, Option<Value>) {
        let result = route(text, catalog);
        let diagnostics = json!({
            "route": result.route,
            "compositional": true,
            "stage": result.stage,
            "analysis": result.analysis,
            "grammar_outcome": result.grammar,
            "reason": result.reason,
            "validation": result.validation,
        });
        (result.outcome, Some(diagnostics))
    }
}

struct Routed<'a> {
    analysis: Analysis<'a>,
    grammar: RecognitionOutcome,
    outcome: RecognitionOutcome,
    route: &'static str,
    stage: &'static str,
    reason: Option<&'static str>,
    validation: Option<Validation>,
}

#[derive(Serialize)]
#[serde(tag = "source", content = "outcome", rename_all = "snake_case")]
enum Validation {
    Grammar(RecognitionOutcome),
    Compositional(RecognitionOutcome),
}

fn route<'a>(text: &'a str, catalog: &Catalog) -> Routed<'a> {
    let proposal = GrammarRecognizer.propose(text);
    let grammar = resolve_proposal(proposal.clone(), text, catalog);
    let mut analysis = interpret(text, catalog, &proposal);

    let (outcome, route, stage, reason, validation) =
        if let Some((outcome, reason)) = analysis.guard.take() {
            (outcome, "compositional", "speech_act", Some(reason), None)
        } else if let Some(outcome) = grammar_scope_barrier(text, &grammar, &analysis) {
            (
                outcome,
                "compositional",
                "speech_act",
                Some("grammar_scope_guard"),
                None,
            )
        } else if matches!(
            grammar,
            RecognitionOutcome::Ambiguous {
                ambiguity: Ambiguity::Intent
            }
        ) {
            (
                grammar.clone(),
                "compositional",
                "resolution",
                Some("conflicting_grammar_candidates"),
                None,
            )
        } else if analysis.blocks_grammar() {
            (
                analysis.abstention(),
                "compositional",
                "resolution",
                analysis.reason,
                None,
            )
        } else if matches!(
            analysis.speech_act,
            SpeechAct::Command | SpeechAct::PoliteRequest
        ) && matches!(grammar, RecognitionOutcome::Recognized { .. })
        {
            (
                grammar.clone(),
                "grammar",
                "grammar",
                None,
                Some(Validation::Grammar(grammar.clone())),
            )
        } else if let Some(candidate) =
            candidate(&analysis).filter(|&candidate| permits_candidate(&grammar, candidate))
        {
            let outcome = match validate(candidate, catalog) {
                Ok(intention) => RecognitionOutcome::Recognized { intention },
                Err(outcome) => outcome,
            };
            let reason = outcome_reason(&outcome);
            let validation = Some(Validation::Compositional(outcome.clone()));
            (outcome, "compositional", "validation", reason, validation)
        } else if matches!(
            grammar,
            RecognitionOutcome::Unsupported | RecognitionOutcome::Recognized { .. }
        ) || (analysis.dnd_setting_name() && grammar == rejected(Rejection::Negated))
        {
            (
                analysis.abstention(),
                "compositional",
                "resolution",
                analysis.reason,
                None,
            )
        } else {
            (
                grammar.clone(),
                "compositional",
                "validation",
                outcome_reason(&grammar),
                Some(Validation::Grammar(grammar.clone())),
            )
        };

    Routed {
        analysis,
        grammar,
        outcome,
        route,
        stage,
        reason,
        validation,
    }
}

fn grammar_scope_barrier(
    text: &str,
    grammar: &RecognitionOutcome,
    analysis: &Analysis<'_>,
) -> Option<RecognitionOutcome> {
    use RecognitionOutcome::*;
    use Rejection::*;
    match grammar {
        // The original guard needs a DND candidate to recognize the proper name.
        Rejected { reason: Negated } if analysis.dnd_setting_name() => {
            request_guard(text, None, true)
        }
        Rejected { reason: Negated } if analysis.dnd_notification_preference() => None,
        Rejected {
            reason: Negated | InformationalQuestion | QuotedOrReported | CompoundRequest,
        }
        | Ambiguous {
            ambiguity: Ambiguity::Alternatives,
        } => Some(grammar.clone()),
        _ => None,
    }
}

fn permits_candidate(grammar: &RecognitionOutcome, candidate: Candidate<'_>) -> bool {
    use RecognitionOutcome::*;
    use Rejection::*;
    match grammar {
        Unsupported => true,
        Rejected { reason: Negated } => matches!(candidate, Candidate::Dnd(_)),
        Rejected {
            reason: UnknownApplication,
        } => {
            // Generic application patterns can consume a valid property or
            // interface object, or include a suffix outside an exact app name.
            matches!(
                candidate,
                Candidate::OpenScreenshotInterface
                    | Candidate::OpenApp(_)
                    | Candidate::CloseApp(_)
                    | Candidate::Volume(_)
                    | Candidate::Brightness(_)
            )
        }
        Rejected {
            reason: InvalidLevel,
        } => matches!(
            candidate,
            Candidate::Volume(ProposedAdjustment::Set(_))
                | Candidate::Brightness(ProposedAdjustment::Set(_))
        ),
        _ => false,
    }
}

fn outcome_reason(outcome: &RecognitionOutcome) -> Option<&'static str> {
    Some(match outcome {
        RecognitionOutcome::Recognized { .. } => return None,
        RecognitionOutcome::Unsupported => "unsupported",
        RecognitionOutcome::MissingParameters { .. } => "missing_parameter",
        RecognitionOutcome::Ambiguous { .. } => "ambiguous_parameter",
        RecognitionOutcome::Rejected { reason } => match reason {
            Rejection::UnknownApplication => "unknown_application",
            Rejection::ApplicationNotRunning => "application_not_running",
            Rejection::InvalidLevel => "invalid_level",
            Rejection::LevelOutOfRange => "level_out_of_range",
            _ => "rejected",
        },
    })
}

fn candidate<'a>(analysis: &Analysis<'a>) -> Option<Candidate<'a>> {
    use Family::*;
    use Operation::*;

    if analysis.reason.is_some() {
        return None;
    }
    let slot = analysis
        .parameter
        .filter(|slot| slot.specified)
        .map_or("", |slot| slot.span.text);
    match (analysis.family, analysis.operation) {
        (Application, Open) => Some(Candidate::OpenApp(slot)),
        (Application, Close) => Some(Candidate::CloseApp(slot)),
        (Volume | Brightness, SetLevel | Increase | Decrease) => {
            let adjustment = match analysis.operation {
                Increase => ProposedAdjustment::Increase,
                Decrease => ProposedAdjustment::Decrease,
                _ => ProposedAdjustment::Set(slot),
            };
            Some(if analysis.family == Volume {
                Candidate::Volume(adjustment)
            } else {
                Candidate::Brightness(adjustment)
            })
        }
        (DarkMode | Dnd, Enable | Disable | UnspecifiedState) => {
            let state = match analysis.operation {
                Enable => Some(SwitchState::Enable),
                Disable => Some(SwitchState::Disable),
                _ => None,
            };
            Some(if analysis.family == Dnd {
                Candidate::Dnd(state)
            } else {
                Candidate::DarkMode(state)
            })
        }
        (Screenshot, Open | Activate) => Some(Candidate::OpenScreenshotInterface),
        (ScreenLock, Activate) => Some(Candidate::LockScreen),
        _ => None,
    }
}

fn rejected(reason: Rejection) -> RecognitionOutcome {
    RecognitionOutcome::Rejected { reason }
}

fn ambiguous(ambiguity: Ambiguity) -> RecognitionOutcome {
    RecognitionOutcome::Ambiguous { ambiguity }
}
