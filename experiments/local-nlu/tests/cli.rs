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
        .args(["--engine", "grammar", "recognize", "lock"])
        .output()
        .unwrap();
    assert!(!output.status.success());
    assert!(output.stdout.is_empty());
    assert!(String::from_utf8_lossy(&output.stderr).contains("--engine must be test"));
}
