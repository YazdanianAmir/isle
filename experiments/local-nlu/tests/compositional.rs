// SPDX-License-Identifier: GPL-3.0-or-later

use isle_local_nlu::{
    catalog::Catalog,
    compositional::CompositionalRecognizer,
    dataset,
    decision::{Decision, decide},
    recognition::{Ambiguity, IntentRecognizer, RecognitionOutcome, Rejection, recognize},
};
use serde_json::{Value, json};

fn catalog() -> Catalog {
    Catalog::from_reader(include_bytes!("../datasets/grammar-applications.json").as_slice())
        .unwrap()
}

#[test]
fn contrastive_development_cases_reach_the_typed_boundary() {
    let catalog = catalog();
    let development =
        dataset::load(include_bytes!("../datasets/compositional-development.json").as_slice())
            .unwrap();
    dataset::validate_catalog(&development, &catalog).unwrap();
    let mut scope_changes = Vec::new();
    for example in development {
        let (actual, trace) = CompositionalRecognizer.explain_resolved(&example.text, &catalog);
        assert_eq!(
            recognize(&CompositionalRecognizer, &example.text, &catalog),
            actual
        );
        let trace = trace.unwrap();
        if actual != example.expected {
            assert_eq!(
                trace["reason"], "grammar_scope_guard",
                "{}: {trace}",
                example.text
            );
            scope_changes.push((example.text, actual));
            continue;
        }
        let decision = decide(&actual, Some(&trace), false);
        match actual {
            RecognitionOutcome::Recognized { .. } if trace["route"] != "grammar" => {
                assert!(
                    matches!(decision, Decision::RequiresConfirmation { .. }),
                    "{}",
                    example.text
                );
                assert_eq!(trace["validation"]["outcome"]["outcome"], "recognized");
            }
            RecognitionOutcome::Ambiguous { .. } | RecognitionOutcome::MissingParameters { .. } => {
                assert!(matches!(decision, Decision::RequiresClarification { .. }))
            }
            _ => {}
        }
    }
    // The frozen development labels predate the fail-closed recovery rule.
    assert_eq!(
        scope_changes,
        vec![(
            "Run Why Not Studio now.".to_owned(),
            RecognitionOutcome::Rejected {
                reason: Rejection::Negated
            },
        )]
    );
}

fn analysis(text: &str) -> Value {
    CompositionalRecognizer
        .explain_resolved(text, &catalog())
        .1
        .unwrap()
}

#[test]
fn comparative_direction_must_match_the_bound_property() {
    let catalog = catalog();
    for (text, expected) in [
        (
            "Make the sound quieter.",
            json!({"outcome": "recognized", "intention": {
                "intent": "volume", "adjustment": {"kind": "decrease"}
            }}),
        ),
        (
            "Make the screen darker.",
            json!({"outcome": "recognized", "intention": {
                "intent": "brightness", "adjustment": {"kind": "decrease"}
            }}),
        ),
        ("Make the sound darker.", json!({"outcome": "unsupported"})),
        (
            "Make the brightness quieter.",
            json!({"outcome": "ambiguous", "ambiguity": {"kind": "intent"}}),
        ),
        (
            "Make the sound dimmer.",
            json!({"outcome": "ambiguous", "ambiguity": {"kind": "intent"}}),
        ),
        (
            "The sound is too loud, make it darker.",
            json!({"outcome": "unsupported"}),
        ),
        (
            "Raise the volume up.",
            json!({"outcome": "recognized", "intention": {
                "intent": "volume", "adjustment": {"kind": "increase"}
            }}),
        ),
        (
            "Raise the volume down.",
            json!({"outcome": "ambiguous", "ambiguity": {"kind": "intent"}}),
        ),
    ] {
        let actual = recognize(&CompositionalRecognizer, text, &catalog);
        assert_eq!(serde_json::to_value(actual).unwrap(), expected, "{text}");
    }
    let trace = analysis("Make the sound darker.");
    assert_eq!(trace["analysis"]["operation"], "unknown");
    assert_eq!(trace["reason"], "incompatible_operation");
    assert_eq!(
        analysis("Raise the volume down.")["analysis"]["conflicts"],
        json!(["operation"])
    );
}

#[test]
fn trailing_amounts_abstain_with_an_unspecified_relation() {
    let catalog = catalog();
    for (text, operation, amount) in [
        ("Raise the volume 5%.", "increase", "5%"),
        (
            "Turn the volume up five percent.",
            "increase",
            "five percent",
        ),
        (
            "Lower the brightness five percentage points.",
            "decrease",
            "five percentage points",
        ),
        ("Raise the volume 150%.", "increase", "150%"),
    ] {
        let (actual, trace) = CompositionalRecognizer.explain_resolved(text, &catalog);
        assert_eq!(actual, RecognitionOutcome::Unsupported, "{text}");
        let trace = trace.unwrap();
        assert_eq!(trace["reason"], "unspecified_amount_relation", "{text}");
        assert_eq!(trace["analysis"]["operation"], operation, "{text}");
        assert_eq!(
            trace["analysis"]["parameter"]["relation"], "unspecified_amount",
            "{text}"
        );
        assert_eq!(
            trace["analysis"]["parameter"]["span"]["text"], amount,
            "{text}"
        );
        assert!(trace["validation"].is_null());
        assert_eq!(decide(&actual, Some(&trace), false), Decision::Unsupported);
    }
    for (text, relation, outcome) in [
        (
            "Raise the volume to 5%.",
            "absolute_target",
            json!({"outcome": "recognized", "intention": {
                "intent": "volume", "adjustment": {"kind": "set", "level": 5.0}
            }}),
        ),
        (
            "Raise the volume by 5%.",
            "relative_amount",
            json!({"outcome": "unsupported"}),
        ),
    ] {
        let (actual, trace) = CompositionalRecognizer.explain_resolved(text, &catalog);
        assert_eq!(serde_json::to_value(actual).unwrap(), outcome, "{text}");
        assert_eq!(
            trace.unwrap()["analysis"]["parameter"]["relation"],
            relation,
            "{text}"
        );
    }
}

#[test]
fn diagnostics_preserve_original_utf8_spans_and_relations() {
    let text = "  Could you bring the SOUND down to thirty-five percent！";
    let trace = analysis(text);
    let a = &trace["analysis"];
    assert_eq!(a["family"], "volume");
    assert_eq!(a["operation"], "set_level");
    assert_eq!(a["speech_act"], "polite_request");
    assert_eq!(a["parameter"]["relation"], "absolute_target");
    assert_eq!(a["parameter"]["span"]["text"], "thirty-five percent");

    let text = "I’d like to use C++ Sketch。";
    let trace = analysis(text);
    assert_eq!(trace["analysis"]["speech_act"], "preference");
    let span = &trace["analysis"]["parameter"]["span"];
    let start = span["start"].as_u64().unwrap() as usize;
    let end = span["end"].as_u64().unwrap() as usize;
    assert_eq!(&text[start..end], "C++ Sketch");
    assert_eq!(span["text"], &text[start..end]);

    let trace = analysis("Lower the brightness by 0.5 percentage points");
    assert_eq!(trace["analysis"]["operation"], "relative_decrease");
    assert_eq!(
        trace["analysis"]["parameter"]["relation"],
        "relative_amount"
    );
    assert_eq!(
        trace["analysis"]["parameter"]["span"]["text"],
        "0.5 percentage points"
    );
    assert_eq!(trace["reason"], "custom_relative_amount_unsupported");
    assert!(trace["validation"].is_null());
}

#[test]
fn route_and_policy_distinguish_guard_recovery_and_sensitive_grammar() {
    for (text, route, status) in [
        ("Open Firefox.", "grammar", "automatic_eligible"),
        ("Close Firefox.", "grammar", "requires_confirmation"),
        ("Lock my screen.", "grammar", "requires_confirmation"),
        (
            "Bring up the screen capture controls.",
            "compositional",
            "requires_confirmation",
        ),
        (
            "Open Firefox now.",
            "compositional",
            "requires_confirmation",
        ),
        (
            "Bring up the speaker volume a little.",
            "compositional",
            "requires_confirmation",
        ),
        (
            "I don’t want notifications interrupting me.",
            "compositional",
            "requires_confirmation",
        ),
        ("Don't turn on Do Not Disturb.", "compositional", "rejected"),
    ] {
        let (actual, trace) = CompositionalRecognizer.explain_resolved(text, &catalog());
        let trace = trace.unwrap();
        assert_eq!(trace["route"], route, "{text}");
        assert_eq!(
            serde_json::to_value(decide(&actual, Some(&trace), false)).unwrap()["status"],
            status,
            "{text}"
        );
    }
    let trace = analysis("Bring up the screen capture controls.");
    assert_eq!(trace["grammar_outcome"]["reason"], "unknown_application");
    assert_eq!(
        analysis("I don’t want notifications interrupting me.")["analysis"]["negation"],
        "notification_preference"
    );
    assert_eq!(
        analysis("Turn on Do Not Disturb.")["analysis"]["negation"],
        "setting_name"
    );
    assert_eq!(
        analysis("Turn on dark mode off.")["analysis"]["operation"],
        "conflicting"
    );
    assert_eq!(
        analysis("Make volume brighter.")["analysis"]["family"],
        "conflicting"
    );
}

#[test]
fn exact_application_can_conflict_with_interface_action() {
    let catalog = Catalog::from_reader(
        br#"[
            {"display_name":"Screen Capture Controls","desktop_id":"capture.desktop","aliases":["Screenshot Tool"]},
            {"display_name":"Screenshot","desktop_id":"screenshot-viewer.desktop"}
        ]"#
            .as_slice(),
    )
    .unwrap();
    for text in [
        "Bring up Screen Capture Controls.",
        "Open Screenshot Tool.",
        "Show Screenshot Tool.",
    ] {
        assert_eq!(
            recognize(&CompositionalRecognizer, text, &catalog),
            RecognitionOutcome::Ambiguous {
                ambiguity: Ambiguity::Intent
            },
            "{text}"
        );
    }
    let opened = recognize(&CompositionalRecognizer, "Open the screenshot.", &catalog);
    assert_eq!(
        serde_json::to_value(opened).unwrap()["intention"]["application"]["desktop_id"],
        "screenshot-viewer.desktop"
    );
    assert_eq!(
        recognize(&CompositionalRecognizer, "Show the screenshot.", &catalog),
        RecognitionOutcome::Unsupported
    );
    assert_eq!(
        serde_json::to_value(recognize(
            &CompositionalRecognizer,
            "Take a screenshot.",
            &catalog
        ))
        .unwrap()["intention"]["intent"],
        "open_screenshot_interface"
    );
}

#[test]
fn screenshot_object_and_interface_have_distinct_outcomes() {
    let catalog = catalog();
    for (text, expected) in [
        (
            "Open the screenshot.",
            json!({"outcome": "rejected", "reason": "unknown_application"}),
        ),
        ("Show the screenshot.", json!({"outcome": "unsupported"})),
        (
            "Open the screenshot interface.",
            json!({"outcome": "recognized", "intention": {"intent": "open_screenshot_interface"}}),
        ),
        (
            "Show the screenshot interface.",
            json!({"outcome": "recognized", "intention": {"intent": "open_screenshot_interface"}}),
        ),
    ] {
        let actual = recognize(&CompositionalRecognizer, text, &catalog);
        assert_eq!(serde_json::to_value(actual).unwrap(), expected, "{text}");
    }
}

#[test]
fn grammar_scope_barriers_survive_compositional_recovery() {
    let apps = Catalog::from_reader(
        br#"[
        {"display_name":"Rock and Lock","desktop_id":"rock-and-lock.desktop"},
        {"display_name":"Cut or Keep","desktop_id":"cut-or-keep.desktop"}
    ]"#
        .as_slice(),
    )
    .unwrap();
    use RecognitionOutcome::{Ambiguous, Rejected};
    use Rejection::*;
    for (text, expected) in [
        (
            "Run Rock and Lock.",
            Rejected {
                reason: CompoundRequest,
            },
        ),
        (
            "Run Cut or Keep.",
            Ambiguous {
                ambiguity: Ambiguity::Alternatives,
            },
        ),
        (
            "Open Firefox and(screenshot).",
            Rejected {
                reason: CompoundRequest,
            },
        ),
        (
            "Open Firefox (or) Chrome.",
            Ambiguous {
                ambiguity: Ambiguity::Alternatives,
            },
        ),
        (
            "Don't turn on Do Not Disturb.",
            Rejected { reason: Negated },
        ),
        (
            "I don't want notifications interrupting me or distracting me.",
            Rejected { reason: Negated },
        ),
        (
            "They said, bring up the screen capture controls.",
            Rejected {
                reason: QuotedOrReported,
            },
        ),
        (
            "“Bring up the screen capture controls.”",
            Rejected {
                reason: QuotedOrReported,
            },
        ),
        (
            "Bring up the screen capture controls if I ask.",
            Rejected {
                reason: QuotedOrReported,
            },
        ),
        (
            "How do I bring up the screen capture controls?",
            Rejected {
                reason: InformationalQuestion,
            },
        ),
        (
            "Bring up the screen capture controls or the screenshot tool.",
            Ambiguous {
                ambiguity: Ambiguity::Alternatives,
            },
        ),
        (
            "Bring up the screen capture controls and lock the screen.",
            Rejected {
                reason: CompoundRequest,
            },
        ),
    ] {
        let (actual, trace) = CompositionalRecognizer.explain_resolved(text, &apps);
        assert_eq!(actual, expected, "{text}: {trace:?}");
    }
    for text in [
        "Open Cut or Keep.",
        "Switch Do Not Disturb off now.",
        "I don't want notifications interrupting me.",
    ] {
        let (actual, trace) = CompositionalRecognizer.explain_resolved(text, &apps);
        assert!(
            matches!(actual, RecognitionOutcome::Recognized { .. }),
            "{text}: {trace:?}"
        );
    }
    assert_eq!(
        analysis("Run Cut or Keep.")["reason"],
        "grammar_scope_guard"
    );
}
