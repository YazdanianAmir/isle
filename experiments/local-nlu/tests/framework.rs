// SPDX-License-Identifier: GPL-3.0-or-later

use isle_local_nlu::{
    catalog::Catalog,
    dataset,
    intent::Intent,
    recognition::{
        Ambiguity, Candidate, IntentRecognizer, Proposal, RecognitionOutcome, Rejection, recognize,
    },
    test_engine::TestEngine,
};

fn catalog() -> Catalog {
    Catalog::from_reader(include_bytes!("../fixtures/applications.json").as_slice()).unwrap()
}

#[test]
fn fixture_dataset_matches_complete_outcomes() {
    let catalog = catalog();
    let examples = dataset::load(include_bytes!("../fixtures/smoke.json").as_slice()).unwrap();
    for example in examples {
        assert_eq!(
            recognize(&TestEngine, &example.text, &catalog),
            example.expected,
            "{} ({})",
            example.text,
            example.category
        );
    }
}

#[test]
fn catalog_can_resolve_a_new_app_without_engine_changes() {
    let input = br#"[{"display_name":"Acme Research and Development","desktop_id":"org.Acme.NewApp.desktop","aliases":["R&D"]}]"#;
    let catalog = Catalog::from_reader(input.as_slice()).unwrap();
    for text in ["open Acme Research and Development", "open r&d"] {
        let RecognitionOutcome::Recognized {
            intention: Intent::OpenApp { application },
        } = recognize(&TestEngine, text, &catalog)
        else {
            panic!("expected an app for {text}");
        };
        assert_eq!(application.desktop_id, "org.Acme.NewApp.desktop");
        assert_eq!(application.display_name, "Acme Research and Development");
    }
}

struct OvereagerEngine;

impl IntentRecognizer for OvereagerEngine {
    fn propose<'a>(&self, _: &'a str) -> Proposal<'a> {
        Proposal::Candidate(Candidate::OpenApp("Firefox"))
    }
}

#[test]
fn guards_are_independent_of_an_engines_candidate() {
    let catalog = catalog();
    for (text, reason) in [
        ("Do not lock my screen.", Rejection::Negated),
        ("Open Firefox, but actually don't.", Rejection::Negated),
        ("Is dark mode enabled?", Rejection::InformationalQuestion),
        (
            "Can Firefox be opened automatically?",
            Rejection::InformationalQuestion,
        ),
        (
            "Someone told me to open Firefox.",
            Rejection::QuotedOrReported,
        ),
        (
            "The command was “open Firefox”.",
            Rejection::QuotedOrReported,
        ),
        (
            "If we lock the screen, it goes dark.",
            Rejection::QuotedOrReported,
        ),
        ("Open Firefox and close Chrome", Rejection::CompoundRequest),
        (
            "Turn on Bluetooth and turn it off",
            Rejection::CompoundRequest,
        ),
    ] {
        assert_eq!(
            recognize(&OvereagerEngine, text, &catalog),
            RecognitionOutcome::Rejected { reason },
            "{text}"
        );
    }
    assert!(matches!(
        recognize(&OvereagerEngine, "Could you open Firefox?", &catalog),
        RecognitionOutcome::Recognized { .. }
    ));
}

struct CompetingEngine;

impl IntentRecognizer for CompetingEngine {
    fn propose<'a>(&self, _: &'a str) -> Proposal<'a> {
        Proposal::Ambiguous
    }
}

#[test]
fn competing_intents_have_their_own_outcome() {
    assert_eq!(
        recognize(&CompetingEngine, "Change this", &catalog()),
        RecognitionOutcome::Ambiguous {
            ambiguity: Ambiguity::Intent,
        }
    );
}

#[test]
fn valid_parameters_do_not_prove_the_engine_understood_the_request() {
    use isle_local_nlu::grammar::GrammarRecognizer;

    let catalog = catalog();
    for text in ["Tell me a joke.", "Could you explain why Firefox is slow?"] {
        assert!(matches!(
            recognize(&OvereagerEngine, text, &catalog),
            RecognitionOutcome::Recognized { .. }
        ));
        assert_eq!(
            recognize(&GrammarRecognizer, text, &catalog),
            RecognitionOutcome::Unsupported
        );
    }
}
