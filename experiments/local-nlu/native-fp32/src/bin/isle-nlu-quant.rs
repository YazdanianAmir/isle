// SPDX-License-Identifier: GPL-3.0-or-later
//! Offline experimental classifier, never a desktop executor.
#[path = "../frozen.rs"]
mod frozen;
#[path = "../quantized_bert.rs"]
mod quantized_bert;
use quantized_bert::Model;
pub(crate) use quantized_bert::Variant;
use candle_core::{DType, Device};
use candle_nn::{VarBuilder, ops::softmax};
use candle_transformers::models::bert::Config;
use serde::Deserialize;
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{error::Error, fs, io::{self, BufRead, Write}, path::Path, time::Instant};
use tokenizers::Tokenizer;
use frozen::{FILES, LABELS};

type Result<T> = std::result::Result<T, Box<dyn Error + Send + Sync>>;
const MAX_LENGTH: usize = 64;
const LIMITATIONS: &str = "Model scores are uncalibrated. Supported labels are unvalidated candidates. This classifier does not extract parameters, resolve applications, or execute actions.";

fn verified(dir: &Path, name: &str) -> Result<Vec<u8>> {
    let bytes = fs::read(dir.join(name))?;
    let expected = FILES.iter().find(|(n, _)| *n == name).ok_or("unknown artifact")?.1;
    if format!("{:x}", Sha256::digest(&bytes)) != expected {
        return Err(format!("Frozen artifact differs: {name}").into());
    }
    Ok(bytes)
}

// Python str.strip includes the four information separators omitted by Rust.
fn blank(text: &str) -> bool {
    text.chars().all(|c| c.is_whitespace() || ('\u{001c}'..='\u{001f}').contains(&c))
}

fn ranked(scores: &[f32]) -> Result<Vec<usize>> {
    if scores.len() != LABELS.len() || scores.iter().any(|x| !x.is_finite() || !(0.0..=1.0).contains(x)) {
        return Err("invalid probabilities".into());
    }
    let mut order: Vec<_> = (0..scores.len()).collect();
    order.sort_by(|&a, &b| scores[b].total_cmp(&scores[a]).then(a.cmp(&b)));
    // PyTorch topk is not stable on exact ties. Do not silently choose a different label.
    if order[..4].windows(2).any(|p| scores[p[0]] == scores[p[1]]) {
        return Err("exact tie affecting top-three ranking".into());
    }
    Ok(order)
}

fn reason(index: usize, score: f32, threshold: f64) -> Option<&'static str> {
    if index >= 14 { Some("non_action_class") }
    else if f64::from(score) < threshold { Some("below_validation_threshold") }
    else { None }
}

pub(crate) struct Classifier {
    model: Model,
    tokenizer: Tokenizer,
    pub(crate) threshold: f64,
}

impl Classifier {
    pub(crate) fn load(dir: &Path, gguf: &Path, hash: &str, variant: Variant) -> Result<Self> {
        let config_bytes = verified(dir, "config.json")?;
        let config: Config = serde_json::from_slice(&config_bytes)?;
        let raw: Value = serde_json::from_slice(&config_bytes)?;
        for (i, label) in LABELS.iter().enumerate() {
            if raw["id2label"].get(i.to_string().as_str()).and_then(Value::as_str) != Some(*label)
                || raw["label2id"].get(*label).and_then(Value::as_u64) != Some(i as u64) {
                return Err("unexpected classifier label order".into());
            }
        }
        let gate: Value = serde_json::from_slice(&verified(dir, "gate.json")?)?;
        let threshold = gate["threshold"].as_f64().filter(|v| (0.0..=1.0).contains(v)).ok_or("invalid gate threshold")?;
        let mut tokenizer = Tokenizer::from_bytes(verified(dir, "tokenizer.json")?)?;
        tokenizer.with_truncation(None)?;
        tokenizer.with_padding(None);
        for name in ["vocab.txt", "tokenizer_config.json", "special_tokens_map.json"] {
            verified(dir, name)?;
        }
        let bytes = fs::read(gguf)?;
        if format!("{:x}", Sha256::digest(&bytes)) != hash { return Err("GGUF hash mismatch".into()); }
        let model = Model::load(bytes, &config, variant, source_hash())?;
        Ok(Self { model, tokenizer, threshold })
    }

    pub(crate) fn predict(&self, text: &str) -> Result<Value> {
        let start = Instant::now();
        let mut encoding = Value::Null;
        let mut logits_json = Value::Null;
        let mut probs_json = Value::Null;
        let mut candidates = Vec::new();
        let mut label = None;
        let mut score = None;
        let mut length = 0;
        let why;
        if blank(text) {
            why = Some("blank_input");
        } else {
            let tokens = self.tokenizer.encode(text, true)?;
            let ids = tokens.get_ids();
            let types = tokens.get_type_ids();
            let mask = tokens.get_attention_mask();
            length = ids.len();
            encoding = json!({"input_ids": ids, "token_type_ids": types, "attention_mask": mask});
            if length > MAX_LENGTH {
                why = Some("overlength");
            } else {
                if length == 0 { return Err("unexpected empty encoding".into()); }
                let logits = self.model.logits(ids, types, mask)?;
                let values = logits.to_vec1::<f32>()?;
                if values.len() != LABELS.len() || values.iter().any(|x| !x.is_finite()) {
                    return Err("invalid logits".into());
                }
                let probs = softmax(&logits, 0)?.to_vec1::<f32>()?;
                let order = ranked(&probs)?;
                for &i in &order[..3] {
                    candidates.push(json!({"label": LABELS[i], "score": f64::from(probs[i])}));
                }
                let best = order[0];
                label = Some(LABELS[best]);
                score = Some(f64::from(probs[best]));
                why = reason(best, probs[best], self.threshold);
                logits_json = json!(values.iter().map(|&v| f64::from(v)).collect::<Vec<_>>());
                probs_json = json!(probs.iter().map(|&v| f64::from(v)).collect::<Vec<_>>());
            }
        }
        Ok(json!({"prediction": {"input": text, "predicted_label": label, "top_candidates": candidates,
            "score": score, "abstained": why.is_some(), "abstention_reason": why, "tokens": length,
            "inference_ms": start.elapsed().as_secs_f64()*1000.0, "limitations": LIMITATIONS},
            "encoding": encoding, "logits": logits_json, "probabilities": probs_json}))
    }
}

fn memory() -> Result<Value> {
    let status = fs::read_to_string("/proc/self/status")?;
    let field = |key: &str| -> Result<u64> {
        Ok(status.lines().find(|l| l.starts_with(key)).ok_or("missing proc memory field")?
            .split_whitespace().nth(1).ok_or("missing proc memory value")?.parse()?)
    };
    Ok(json!({"rss_kib": field("VmRSS:")?, "peak_rss_kib": field("VmHWM:")?}))
}

#[derive(Deserialize)]
#[serde(untagged)]
enum Request { Text(String), Stats { stats: bool } }

fn send(out: &mut impl Write, value: &Value) -> Result<()> {
    serde_json::to_writer(&mut *out, value)?;
    writeln!(out)?;
    out.flush()?;
    Ok(())
}

fn source_hash() -> &'static str { FILES.iter().find(|(name,_)| *name == "model.safetensors").unwrap().1 }

fn run() -> Result<()> {
    let args: Vec<_> = std::env::args().collect();
    if args.len() < 2 { return Err("usage: isle-nlu-quant convert CHECKPOINT VARIANT OUTPUT | serve CHECKPOINT VARIANT GGUF SHA256".into()); }
    // Some CPU kernels also inspect environment variables independently of Rayon.
    if std::env::var("RAYON_NUM_THREADS").ok().as_deref() != Some("1")
        || std::env::var("CANDLE_NUM_THREADS").ok().as_deref() != Some("1") {
        return Err("set RAYON_NUM_THREADS=1 and CANDLE_NUM_THREADS=1".into());
    }
    tokenizers::utils::parallelism::set_parallelism(false);
    rayon::ThreadPoolBuilder::new().num_threads(1).build_global()?;
    if args[1] == "convert" && args.len() == 5 {
        let dir = Path::new(&args[2]);
        let variant = Variant::parse(&args[3])?;
        let config: Config = serde_json::from_slice(&verified(dir,"config.json")?)?;
        let output = Path::new(&args[4]);
        // Converter is only used for new artifacts in the ignored experiment local directory.
        let local = Path::new(env!("CARGO_MANIFEST_DIR")).join("../local").canonicalize()?;
        let parent = output.parent().ok_or("missing output parent")?.canonicalize()?;
        if !parent.starts_with(local) || output.exists() { return Err("output must be a new file under local/".into()); }
        let vb = VarBuilder::from_buffered_safetensors(verified(dir,"model.safetensors")?, DType::F32,&Device::Cpu)?;
        let mut file = fs::OpenOptions::new().write(true).create_new(true).open(output)?;
        quantized_bert::convert(&mut file,vb,&config,variant,source_hash())?;
        file.sync_all()?;
        return Ok(());
    }
    if args[1] != "serve" || args.len() != 6 { return Err("invalid command".into()); }
    for key in ["CANDLE_DEQUANTIZE_ALL", "CANDLE_DEQUANTIZE_ALL_F16"] {
        if std::env::var(key).is_ok_and(|s| !s.is_empty() && s != "0") { return Err("dequantization override is not allowed".into()); }
    }
    let before = memory()?;
    let start = Instant::now();
    let variant = Variant::parse(&args[3])?;
    let classifier = Classifier::load(Path::new(&args[2]),Path::new(&args[4]),&args[5],variant)?;
    let load_ms = start.elapsed().as_secs_f64()*1000.0;
    let mut out = io::stdout().lock();
    send(&mut out, &json!({"ready": true, "threads": rayon::current_num_threads(), "load_ms": load_ms,
        "before": before, "after_load": memory()?, "threshold": classifier.threshold, "variant": variant.name(), "gguf_sha256": args[5]}))?;
    for line in io::stdin().lock().lines() {
        let value = match serde_json::from_str::<Request>(&line?)? {
            Request::Text(text) => classifier.predict(&text)?,
            Request::Stats { stats: true } => memory()?,
            _ => return Err("invalid request".into()),
        };
        send(&mut out, &value)?;
    }
    Ok(())
}

fn main() {
    if let Err(e) = run() {
        eprintln!("M12.2 classifier error: {e}");
        std::process::exit(2);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn python_whitespace() {
        for text in ["", " \t\r\n", "\u{00a0}\u{2003}\u{202f}", "\u{001c}\u{001d}\u{001e}\u{001f}"] { assert!(blank(text)); }
        for text in ["\u{200b}", "\0", " Open Firefox "] { assert!(!blank(text)); }
    }
    #[test]
    fn gate_and_ranking() {
        assert_eq!(reason(14, 0.99, 0.5), Some("non_action_class"));
        assert_eq!(reason(0, 0.5, 0.5), None);
        assert_eq!(reason(0, 0.5, 0.5000000001), Some("below_validation_threshold"));
        let mut scores = vec![0.0; 18];
        scores[2] = 0.5; scores[3] = 0.3; scores[4] = 0.1;
        assert_eq!(&ranked(&scores).unwrap()[..3], &[2,3,4]);
        scores[5] = 0.1;
        assert!(ranked(&scores).is_err());
        scores[5] = f32::NAN;
        assert!(ranked(&scores).is_err());
    }
}
