// SPDX-License-Identifier: GPL-3.0-or-later
//! M13.3 experimental in-process NLU, with no executor or child processes.
use isle_nlu_fp32::{Classifier, Q8_SHA256, Q8_SIMD_BUILD};
use isle_nlu_policy::RuntimePolicy;
use serde::Deserialize;
use serde_json::{Value, json};
use std::{error::Error, fs, io::{self, BufRead, Write}, path::Path, time::Instant};

type Result<T> = std::result::Result<T, Box<dyn Error>>;
fn classifier_error(e: Box<dyn Error + Send + Sync>) -> Box<dyn Error> { e }

#[derive(Deserialize)]
#[serde(tag = "command", rename_all = "snake_case", deny_unknown_fields)]
enum Request {
    Begin { text: String },
    Select { turn: Value, operation: Value, #[serde(default)] level: Value, #[serde(default)] desktop_id: Value },
    Stats,
    // Evaluation only, enabled explicitly. Does not advance or mutate policy state.
    Classify { text: String },
}

fn memory() -> Result<Value> {
    let status = fs::read_to_string("/proc/self/status")?;
    let field = |key: &str| -> Result<u64> {
        Ok(status.lines().find(|line| line.starts_with(key)).ok_or("missing memory field")?
            .split_whitespace().nth(1).ok_or("missing memory value")?.parse()?)
    };
    Ok(json!({"rss_kib":field("VmRSS:")?,"peak_rss_kib":field("VmHWM:")?}))
}

fn send(out: &mut impl Write, value: &Value) -> Result<()> {
    serde_json::to_writer(&mut *out, value)?;
    writeln!(out)?; out.flush()?; Ok(())
}

fn run() -> Result<()> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    let diagnostics = args.first().is_some_and(|s| s == "--diagnostics");
    let start_index = if diagnostics { 1 } else { 0 };
    let args = &args[start_index..];
    if !(args.len() == 3 && args[0] == "fp32" || args.len() == 4 && args[0] == "q8-0") {
        return Err("usage: isle-nlu-runtime [--diagnostics] fp32 CATALOG CHECKPOINT | q8-0 CATALOG CHECKPOINT GGUF".into());
    }
    let before = memory()?;
    let start = Instant::now();
    let mut policy = RuntimePolicy::new(&fs::read(&args[1])?)?;
    isle_nlu_fp32::initialize().map_err(classifier_error)?;
    let checkpoint = Path::new(&args[2]);
    let (classifier, model_bytes, gguf_hash) = if args[0] == "fp32" {
        (Classifier::fp32(checkpoint).map_err(classifier_error)?, fs::metadata(checkpoint.join("model.safetensors"))?.len(), None)
    } else {
        let gguf = Path::new(&args[3]);
        (Classifier::q8(checkpoint, gguf).map_err(classifier_error)?, fs::metadata(gguf)?.len(), Some(Q8_SHA256))
    };
    let mut out = io::stdout().lock();
    send(&mut out, &json!({"ready":true,"variant":args[0],"threshold":classifier.threshold(),
        "threads":1,"simd_build":Q8_SIMD_BUILD,"diagnostics":diagnostics,"model_bytes":model_bytes,
        "gguf_sha256":gguf_hash,"load_ms":start.elapsed().as_secs_f64()*1000.0,
        "before":before,"after_load":memory()?}))?;
    for line in io::stdin().lock().lines() {
        let request: Request = serde_json::from_str(&line?)?;
        let value = match request {
            Request::Begin { text } => policy.begin(&text, |input| {
                let output = classifier.predict(input).map_err(classifier_error)?;
                Ok(output["prediction"].clone())
            })?,
            Request::Select { turn, operation, level, desktop_id } => policy.select(turn, operation, level, desktop_id)?,
            Request::Stats => json!({"memory":memory()?,"policy":policy.counters()}),
            Request::Classify { text } if diagnostics => classifier.predict(&text).map_err(classifier_error)?,
            Request::Classify { .. } => return Err("classification diagnostics disabled".into()),
        };
        send(&mut out, &value)?;
    }
    Ok(())
}

fn main() { if let Err(e) = run() { eprintln!("Native runtime error: {e}"); std::process::exit(2); } }

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn wire_rejects_injected_policy_or_model() {
        for input in [r#"{"command":"begin","text":"Lock the screen.","model":{}}"#,
            r#"{"command":"route","native":{}}"#,r#"{"command":"resume","turn":1,"model":{}}"#,
            r#"{"command":"execute","turn":1}"#,r#"{"command":"select","turn":1,"operation":"lock","intention":{}}"#] {
            assert!(serde_json::from_str::<Request>(input).is_err());
        }
        assert!(serde_json::from_str::<Request>(r#"{"command":"begin","text":"Lock the screen."}"#).is_ok());
    }
    #[test]
    fn direct_and_veto_never_consult_model() -> Result<()> {
        let mut policy = RuntimePolicy::new(br#"[{"display_name":"Firefox","desktop_id":"firefox.desktop","running":true}]"#)?;
        let row = policy.begin("Lock the screen.", |_| panic!("native fast path consulted classifier"))?;
        assert_eq!(row["row"]["decision"], "requires_confirmation");
        assert_eq!(row["model"], Value::Null);
        let row = policy.begin("Don't lock the screen.", |_| panic!("veto consulted classifier"))?;
        assert_eq!(row["row"]["decision"], "declined");
        assert_eq!(policy.counters()["model_calls"], 0);
        Ok(())
    }
}
