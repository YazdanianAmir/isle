// SPDX-License-Identifier: GPL-3.0-or-later

use std::{
    io::Write,
    process::{Command, Stdio},
};

use serde_json::Value;

fn cli() -> Command {
    Command::new(env!("CARGO_BIN_EXE_isle-local-nlu"))
}

#[test]
fn single_request_prints_json_with_resolved_id() {
    let output = cli()
        .args([
            "--engine",
            "test",
            "--catalog",
            concat!(env!("CARGO_MANIFEST_DIR"), "/fixtures/applications.json"),
            "recognize",
            "open Firefox",
        ])
        .output()
        .unwrap();
    assert!(output.status.success());
    let report: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(report["engine"], "test");
    assert_eq!(report["input"], "open Firefox");
    assert_eq!(report["outcome"], "recognized");
    assert_eq!(report["intention"]["intent"], "open_app");
    assert_eq!(
        report["intention"]["application"]["desktop_id"],
        "org.mozilla.firefox.desktop"
    );
}

#[test]
fn stdin_emits_one_json_record_per_request() {
    let mut child = cli()
        .arg("interactive")
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::piped())
        .spawn()
        .unwrap();
    child
        .stdin
        .take()
        .unwrap()
        .write_all(b"volume set fifty percent\r\nHow do I open Firefox?\nlock")
        .unwrap();
    let output = child.wait_with_output().unwrap();
    assert!(output.status.success());
    assert!(output.stderr.is_empty());
    let reports: Vec<Value> = serde_json::Deserializer::from_slice(&output.stdout)
        .into_iter()
        .collect::<Result<_, _>>()
        .unwrap();
    assert_eq!(reports.len(), 3);
    assert_eq!(reports[0]["intention"]["adjustment"]["level"], 50.0);
    assert_eq!(reports[1]["outcome"], "rejected");
    assert!(reports[1].get("intention").is_none());
    assert_eq!(reports[2]["intention"]["intent"], "lock_screen");
}

#[test]
fn unknown_engine_is_a_cli_error() {
    let output = cli()
        .args(["--engine", "unknown", "recognize", "lock"])
        .output()
        .unwrap();
    assert!(!output.status.success());
    assert!(output.stdout.is_empty());
    assert!(
        String::from_utf8_lossy(&output.stderr)
            .contains("--engine must be grammar, test, compositional")
    );
}

#[test]
fn grammar_engine_is_selectable_for_single_requests_and_stdin() {
    let output = cli()
        .args([
            "--engine",
            "grammar",
            "recognize",
            "Could you bring up Firefox?",
        ])
        .output()
        .unwrap();
    assert!(output.status.success());
    let report: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(report["engine"], "grammar");
    assert_eq!(report["intention"]["intent"], "open_app");

    let mut child = cli()
        .args(["--engine", "grammar", "interactive"])
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .spawn()
        .unwrap();
    child
        .stdin
        .take()
        .unwrap()
        .write_all(b"Lock my screen.\n")
        .unwrap();
    let output = child.wait_with_output().unwrap();
    assert!(output.status.success());
    let report: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(report["intention"]["intent"], "lock_screen");
}

#[test]
fn evaluator_uses_selected_engine_and_reports_counts() {
    let output = cli()
        .args([
            "--engine",
            "test",
            "evaluate",
            concat!(env!("CARGO_MANIFEST_DIR"), "/fixtures/smoke.json"),
        ])
        .output()
        .unwrap();
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let report: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(report["engine"], "test");
    assert_eq!(report["total_examples"], 30);
    assert_eq!(report["exact_matches"], 30);
    assert_eq!(report["incorrectly_accepted"], 0);
    assert_eq!(report["incorrectly_rejected"], 0);
    assert_eq!(
        report["categories"]["opposing_intent"]["correctly_recognized"],
        6
    );
    assert_eq!(report["latency"]["samples"], 600);
}

#[cfg(not(feature = "semantic"))]
#[test]
fn semantic_engine_requires_its_cargo_feature() {
    let result = cli()
        .args(["--engine", "model2vec", "recognize", "Lock my screen"])
        .output()
        .unwrap();
    assert!(!result.status.success());
    assert!(result.stdout.is_empty());
    assert!(String::from_utf8_lossy(&result.stderr).contains("--features semantic"));
}

#[cfg(feature = "semantic")]
#[test]
fn local_model_failures_do_not_fall_back_to_grammar() {
    use std::{
        env, fs,
        time::{SystemTime, UNIX_EPOCH},
    };

    let path = env::temp_dir().join(format!(
        "isle-semantic-{}-{}",
        std::process::id(),
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .unwrap()
            .as_nanos(),
    ));
    let invoke = || {
        cli()
            .args(["--engine", "hybrid", "--model-dir"])
            .arg(&path)
            .args(["recognize", "Lock my screen"])
            .output()
            .unwrap()
    };

    let missing = invoke();
    fs::create_dir(&path).unwrap();
    let incomplete = invoke();
    fs::write(path.join("tokenizer.json"), b"corrupt tokenizer").unwrap();
    let corrupt = invoke();
    fs::remove_file(path.join("tokenizer.json")).unwrap();
    fs::remove_dir(&path).unwrap();

    for (result, expected_error) in [
        (missing, "missing local model directory"),
        (incomplete, "tokenizer.json"),
        (corrupt, "invalid checksum for tokenizer.json"),
    ] {
        assert!(!result.status.success());
        assert!(result.stdout.is_empty());
        assert!(String::from_utf8_lossy(&result.stderr).contains(expected_error));
    }
}

#[cfg(feature = "semantic")]
#[test]
#[ignore = "requires the pinned local Potion 2M artifacts"]
fn installed_model_extends_grammar_and_hybrid_preserves_rejections() {
    let model = std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("models/potion");
    let recognize = |engine, request| {
        let output = cli()
            .args(["--engine", engine, "--model-dir"])
            .arg(&model)
            .args(["recognize", request])
            .output()
            .unwrap();
        assert!(
            output.status.success(),
            "{}",
            String::from_utf8_lossy(&output.stderr)
        );
        serde_json::from_slice::<Value>(&output.stdout).unwrap()
    };
    for engine in ["model2vec", "hybrid"] {
        let result = recognize(engine, "Please boost speaker volume");
        assert_eq!(result["intention"]["intent"], "volume");
        assert_eq!(result["intention"]["adjustment"]["kind"], "increase");
        assert_eq!(result["diagnostics"]["route"], "semantic");
        for text in [
            "Can you tell me how to turn speaker volume down?",
            "Please turn audio down by half",
            "Open Firefox and close Chrome",
            "Set volume to 150%",
            "Don't lock my screen.",
            "What is the weather tomorrow?",
        ] {
            assert_ne!(
                recognize(engine, text)["outcome"],
                "recognized",
                "{engine}: {text}"
            );
        }
    }
    for (text, outcome) in [
        ("Don't lock my screen.", "rejected"),
        ("Open Firefox or Chrome", "ambiguous"),
        ("Set volume to", "missing_parameters"),
    ] {
        let result = recognize("hybrid", text);
        assert_eq!(result["diagnostics"]["route"], "grammar");
        assert_eq!(result["outcome"], outcome);
    }
}

#[test]
fn dry_run_policy_distinguishes_eligibility_confirmation_and_rejection() {
    for (text, status) in [
        ("Increase the volume", "automatic_eligible"),
        ("Lock my screen", "requires_confirmation"),
        ("Open Firefox or Chrome", "requires_clarification"),
        ("Don't lock my screen", "rejected"),
        ("Tell me a joke", "unsupported"),
    ] {
        let result = cli()
            .args(["--engine", "grammar", "--policy", "recognize", text])
            .output()
            .unwrap();
        let report: Value = serde_json::from_slice(&result.stdout).unwrap();
        assert_eq!(report["decision"]["status"], status, "{text}");
    }
}

#[cfg(feature = "semantic")]
#[test]
#[ignore = "requires the pinned local Potion 2M artifacts"]
fn improved_engines_defer_ambiguous_property_and_protect_lexical_guards() {
    let root = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
    let recognize = |engine, text| {
        let output = cli()
            .args(["--engine", engine, "--policy", "--model-dir"])
            .arg(root.join("models/potion"))
            .arg("--catalog")
            .arg(root.join("datasets/grammar-applications.json"))
            .args(["recognize", text])
            .output()
            .unwrap();
        assert!(
            output.status.success(),
            "{}",
            String::from_utf8_lossy(&output.stderr)
        );
        serde_json::from_slice::<Value>(&output.stdout).unwrap()
    };

    for engine in ["evidence", "linear", "hybrid-v2"] {
        for text in [
            "Raise the monitor",
            "Lower my speaker",
            "Move the display higher",
            "Move the speaker closer",
            "Don't run Why Not Studio now",
            "Shut Firefox or Nightjar Console down",
            "Set brightness to 103%",
            "Open Firefox then lock my screen",
        ] {
            let result = recognize(engine, text);
            assert_ne!(result["outcome"], "recognized", "{engine}: {text}");
            assert_ne!(
                result["decision"]["status"], "requires_confirmation",
                "{engine}: {text}"
            );
        }
    }
    let recovered = recognize("hybrid-v2", "Run Why Not Studio now");
    assert_eq!(recovered["diagnostics"]["route"], "semantic_recovered");
    assert_eq!(recovered["decision"]["status"], "requires_confirmation");
}

fn compare_input_modes(engine: &str) {
    fn reports(mut command: Command, input: &str) -> Vec<Value> {
        let mut child = command
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .spawn()
            .unwrap();
        child
            .stdin
            .take()
            .unwrap()
            .write_all(input.as_bytes())
            .unwrap();
        let output = child.wait_with_output().unwrap();
        assert!(
            output.status.success(),
            "{}",
            String::from_utf8_lossy(&output.stderr)
        );
        serde_json::Deserializer::from_slice(&output.stdout)
            .into_iter::<Value>()
            .map(|value| {
                let mut value = value.unwrap();
                assert!(
                    value
                        .as_object_mut()
                        .unwrap()
                        .remove("recognition_ns")
                        .is_some()
                );
                value
            })
            .collect()
    }

    let command = || {
        let mut command = cli();
        command.args(["--engine", engine, "--policy"]);
        if !matches!(engine, "grammar" | "compositional") {
            command.args([
                "--model-dir",
                concat!(env!("CARGO_MANIFEST_DIR"), "/models/potion"),
            ]);
        }
        command
    };
    let texts = [
        " Open Firefox ",
        "Please boost speaker volume",
        "Raise the monitor",
        "Set volume to",
        "Don't lock my screen.",
        "  ",
    ];
    let singles: Vec<_> = texts
        .iter()
        .flat_map(|text| {
            let mut command = command();
            command.args(["recognize", text]);
            reports(command, "")
        })
        .collect();
    let mut interactive = command();
    interactive.arg("interactive");
    let mut batch = command();
    batch.arg("jsonl");
    let stdin = texts
        .map(|text| serde_json::to_string(text).unwrap() + "\n")
        .concat();
    assert_eq!(reports(interactive, &texts.join("\n")), singles, "{engine}");
    assert_eq!(reports(batch, &stdin), singles, "{engine}");

    let text = "Lock\r\nmy screen\n";
    let mut batch = command();
    batch.arg("jsonl");
    let mut single = command();
    single.args(["recognize", text]);
    let output = reports(batch, &(serde_json::to_string(text).unwrap() + "\n"));
    assert_eq!(output[0]["input"], text);
    assert_eq!(output, reports(single, ""), "{engine}");
}

#[test]
fn grammar_batch_matches_interactive_and_single() {
    compare_input_modes("grammar");
}

#[cfg(feature = "semantic")]
#[test]
#[ignore = "requires the pinned local Potion 2M artifacts"]
fn semantic_batch_matches_interactive_and_single() {
    for engine in ["model2vec", "hybrid", "evidence", "linear", "hybrid-v2"] {
        compare_input_modes(engine);
    }
}

#[test]
fn compositional_works_without_model_options_at_each_cli_entry_point() {
    compare_input_modes("compositional");
    let path = std::path::Path::new(env!("CARGO_MANIFEST_DIR"));
    let output = cli()
        .args(["--engine", "compositional", "--catalog"])
        .arg(path.join("datasets/grammar-applications.json"))
        .arg("evaluate")
        .arg(path.join("datasets/compositional-development.json"))
        .output()
        .unwrap();
    assert!(
        output.status.success(),
        "{}",
        String::from_utf8_lossy(&output.stderr)
    );
    let result: Value = serde_json::from_slice(&output.stdout).unwrap();
    assert_eq!(
        result["exact_matches"].as_u64().unwrap() + 1,
        result["total_examples"]
    );
    let mismatches = result["mismatches"].as_array().unwrap();
    assert_eq!(mismatches.len(), 1);
    assert_eq!(mismatches[0]["text"], "Run Why Not Studio now.");
    assert_eq!(mismatches[0]["actual"]["reason"], "negated");
}
