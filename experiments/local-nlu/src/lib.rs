// SPDX-License-Identifier: GPL-3.0-or-later

//! Text recognition experiment with a pure validation boundary and no desktop executor.

pub mod catalog;
pub mod compositional;
pub mod dataset;
pub mod decision;
pub mod evaluation;
pub mod grammar;
pub mod intent;
pub mod number;
pub mod recognition;
#[cfg(feature = "semantic")]
pub mod semantic;
pub mod test_engine;
mod validation;

#[cfg(test)]
mod compositional_policy_tests {
    use crate::decision::{Decision, decide};
    use crate::recognition::{Parameter, RecognitionOutcome};
    use serde_json::json;

    #[test]
    fn compositional_clarification_names_the_missing_slot() {
        let trace = json!({"compositional": true, "route": "compositional"});
        for (parameter, question) in [
            (Parameter::Application, "Which application did you mean?"),
            (Parameter::Level, "What percentage should I set?"),
            (Parameter::State, "Should I turn the setting on or off?"),
        ] {
            let outcome = RecognitionOutcome::MissingParameters { parameter };
            assert_eq!(
                decide(&outcome, Some(&trace), false),
                Decision::RequiresClarification { question }
            );
            assert_eq!(
                decide(&outcome, None, false),
                Decision::RequiresClarification {
                    question: "Which action or target did you mean?"
                }
            );
        }
    }
}
