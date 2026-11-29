// SPDX-License-Identifier: GPL-3.0-or-later

use isle_local_nlu::{
    catalog::Catalog,
    grammar::GrammarRecognizer,
    recognition::{
        Ambiguity, Candidate, IntentRecognizer, Proposal, RecognitionOutcome, recognize,
    },
};
use serde_json::{Value, json};

fn catalog() -> Catalog {
    Catalog::from_reader(include_bytes!("../fixtures/applications.json").as_slice()).unwrap()
}

fn check(catalog: &Catalog, text: &str) -> Value {
    serde_json::to_value(recognize(&GrammarRecognizer, text, catalog)).unwrap()
}

#[test]
fn development_paraphrases_share_patterns_and_typed_outcomes() {
    let catalog = catalog();
    let app = json!({"display_name": "Firefox", "desktop_id": "org.mozilla.firefox.desktop"});
    let cases: &[(&[&str], Value)] = &[
        (
            &[
                "Open Firefox.",
                "Can you open Firefox?",
                "Please launch Firefox.",
                "Bring up Firefox, please.",
                "Could you start Firefox for me?",
            ],
            json!({"intent": "open_app", "application": app}),
        ),
        (
            &["Close Firefox.", "Please quit Firefox."],
            json!({"intent": "close_app", "application": app}),
        ),
        (
            &[
                "Set the volume to fifty percent.",
                "Change volume to 50%.",
                "Would you please adjust the audio to fifty percent for me?",
                "Set sound at 50%, please.",
            ],
            json!({"intent": "volume", "adjustment": {"kind": "set", "level": 50.0}}),
        ),
        (
            &["Turn the volume down to twenty percent."],
            json!({"intent": "volume", "adjustment": {"kind": "set", "level": 20.0}}),
        ),
        (
            &["Set volume to a half percent."],
            json!({"intent": "volume", "adjustment": {"kind": "set", "level": 0.5}}),
        ),
        (
            &["Increase the volume."],
            json!({"intent": "volume", "adjustment": {"kind": "increase"}}),
        ),
        (
            &["Make the sound quieter."],
            json!({"intent": "volume", "adjustment": {"kind": "decrease"}}),
        ),
        (
            &["Raise the brightness."],
            json!({"intent": "brightness", "adjustment": {"kind": "increase"}}),
        ),
        (
            &["Set brightness to seventy-five percent."],
            json!({"intent": "brightness", "adjustment": {"kind": "set", "level": 75.0}}),
        ),
        (
            &["Make the screen darker."],
            json!({"intent": "brightness", "adjustment": {"kind": "decrease"}}),
        ),
        (
            &["Enable dark mode.", "Switch to dark mode."],
            json!({"intent": "dark_mode", "state": "enable"}),
        ),
        (
            &["Turn dark mode off."],
            json!({"intent": "dark_mode", "state": "disable"}),
        ),
        (
            &["Turn on Do Not Disturb."],
            json!({"intent": "dnd", "state": "enable"}),
        ),
        (
            &["Disable Do Not Disturb."],
            json!({"intent": "dnd", "state": "disable"}),
        ),
        (
            &["Take a screenshot.", "Open the screenshot tool."],
            json!({"intent": "open_screenshot_interface"}),
        ),
        (
            &["Lock my screen.", "Please lock the computer."],
            json!({"intent": "lock_screen"}),
        ),
    ];

    for (texts, intention) in cases {
        let expected = json!({"outcome": "recognized", "intention": intention});
        for text in *texts {
            assert_eq!(check(&catalog, text), expected, "{text}");
        }
    }
}

#[test]
fn whole_utterance_needs_directive_and_valid_parameters() {
    let catalog = catalog();
    for (text, outcome, reason) in [
        ("Don't open Firefox.", "rejected", "negated"),
        (
            "How do I open Firefox?",
            "rejected",
            "informational_question",
        ),
        ("Could you tell me how to open Firefox?", "unsupported", ""),
        ("Someone asked me to open Firefox.", "unsupported", ""),
        ("Imagine opening Firefox.", "unsupported", ""),
        ("Open Firefox or Chrome.", "ambiguous", ""),
        (
            "Open Firefox and close Chrome.",
            "rejected",
            "compound_request",
        ),
        ("Open Firefox, but actually don’t.", "rejected", "negated"),
        ("Set volume to 150%.", "rejected", "level_out_of_range"),
        (
            "What is the weather tomorrow?",
            "rejected",
            "informational_question",
        ),
        ("Tell me a joke.", "unsupported", ""),
        (
            "Open Firefox and Chrome.",
            "rejected",
            "unknown_application",
        ),
        ("Raise brightness by ten percent.", "unsupported", ""),
        ("Turn the volume down by 20%.", "unsupported", ""),
        ("Lock my screen tomorrow.", "unsupported", ""),
        ("Open.", "missing_parameters", ""),
        ("Set the volume to.", "missing_parameters", ""),
        ("Turn Do Not Disturb.", "missing_parameters", ""),
        ("Do not turn on Do Not Disturb.", "rejected", "negated"),
        ("Can you take a screenshot if needed?", "unsupported", ""),
    ] {
        let result = check(&catalog, text);
        assert_eq!(result["outcome"], outcome, "{text}: {result}");
        if !reason.is_empty() {
            assert_eq!(result["reason"], reason, "{text}: {result}");
        }
        assert!(result.get("intention").is_none(), "{text}");
    }
}

#[test]
fn entity_spans_keep_original_spelling_and_punctuation() {
    let text = "Could you bring up  C++   or Not, please?";
    let raw = "C++   or Not";
    let Proposal::Matches(matches) = GrammarRecognizer.propose(text) else {
        panic!("expected punctuation alternatives");
    };
    assert!(matches.contains(&Candidate::OpenApp(raw)));

    let catalog = Catalog::from_reader(
        br#"[
            {"display_name":"C++ or Not","desktop_id":"org.Acme.Cpp.desktop"},
            {"display_name":"Yes But No.","desktop_id":"org.Acme.YesNo.desktop"}
        ]"#
        .as_slice(),
    )
    .unwrap();
    for (text, id) in [
        (text, "org.Acme.Cpp.desktop"),
        ("Open Yes But No.", "org.Acme.YesNo.desktop"),
        ("Launch org.Acme.YesNo.desktop.", "org.Acme.YesNo.desktop"),
    ] {
        let result = check(&catalog, text);
        assert_eq!(
            result["intention"]["application"]["desktop_id"], id,
            "{text}"
        );
    }
    assert_eq!(
        check(&catalog, "Do not open Yes But No.")["reason"],
        "negated"
    );
}

#[test]
fn overlapping_patterns_compare_grounded_intentions() {
    let catalog = Catalog::from_reader(
        br#"[
            {"display_name":"Screenshot Tool","desktop_id":"org.Acme.Screenshot.desktop"},
            {"display_name":"The Editor","desktop_id":"org.Acme.Editor.desktop","aliases":["editor"]}
        ]"#
        .as_slice(),
    )
    .unwrap();
    assert_eq!(
        recognize(&GrammarRecognizer, "Open the screenshot tool.", &catalog),
        RecognitionOutcome::Ambiguous {
            ambiguity: Ambiguity::Intent
        }
    );
    assert_eq!(check(&catalog, "Open the editor.")["outcome"], "recognized");
}

#[test]
fn bounded_matcher_declines_oversized_utterances() {
    for text in [
        format!("open {}", "é".repeat(256)),
        format!("open {}Firefox", "x ".repeat(48)),
    ] {
        assert_eq!(
            GrammarRecognizer.propose(&text),
            Proposal::NoMatch,
            "{text}"
        );
    }
}
