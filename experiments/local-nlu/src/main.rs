// SPDX-License-Identifier: GPL-3.0-or-later

use std::{
    env,
    error::Error,
    fs::File,
    io::{self, BufRead, BufReader, IsTerminal, Write},
    process::ExitCode,
};

use isle_local_nlu::{
    catalog::Catalog,
    compositional::CompositionalRecognizer,
    dataset, evaluation,
    grammar::GrammarRecognizer,
    recognition::{IntentRecognizer, RecognitionOutcome},
    test_engine::TestEngine,
};
use serde::Serialize;

const USAGE: &str =
    "Usage: isle-local-nlu [--catalog FILE] [--engine grammar|test|model2vec|hybrid|evidence|linear|hybrid-v2|compositional] recognize TEXT
       isle-local-nlu [--catalog FILE] [--engine grammar|test|model2vec|hybrid|evidence|linear|hybrid-v2|compositional] interactive
       isle-local-nlu [--catalog FILE] [--engine grammar|test|model2vec|hybrid|evidence|linear|hybrid-v2|compositional] evaluate DATASET

Semantic engines require --model-dir DIR and accept --semantic-config FILE.
Pass --policy for dry-run decisions on recognize or interactive.
Use jsonl for JSON string input and JSON object output.
Use validate DATASET to check expected outcomes against the catalog.
Use embed with a semantic engine to encode stdin for local training.
The default engine is test. Select grammar for natural-language requests.
Use a quoted TEXT argument for individual requests, or one request per line on stdin.";

const DEFAULT_CATALOG: &str = include_str!("../fixtures/applications.json");

#[derive(Serialize)]
struct Report<'a> {
    engine: &'static str,
    input: &'a str,
    recognition_ns: u128,
    #[serde(skip_serializing_if = "Option::is_none")]
    diagnostics: Option<serde_json::Value>,
    #[serde(flatten)]
    result: RecognitionOutcome,
    #[serde(skip_serializing_if = "Option::is_none")]
    decision: Option<isle_local_nlu::decision::Decision>,
}

fn main() -> ExitCode {
    match run() {
        Ok(()) => ExitCode::SUCCESS,
        Err(err) => {
            eprintln!("isle-local-nlu: {err}");
            ExitCode::FAILURE
        }
    }
}

fn run() -> Result<(), Box<dyn Error>> {
    let mut args = env::args_os().skip(1);
    let mut catalog_file = None;
    let mut name = "test";
    let mut policy = false;
    let mut model_dir = None;
    let mut config_file = None;
    let command = loop {
        let next = args.next().ok_or(USAGE)?;
        match next.to_str() {
            Some("-h" | "--help") => {
                println!("{USAGE}");
                return Ok(());
            }
            Some("--catalog") => {
                catalog_file = Some(args.next().ok_or("--catalog needs a path")?);
            }
            Some("--engine") => {
                name = match args.next().as_deref().and_then(|value| value.to_str()) {
                    Some("test") => "test",
                    Some("grammar") => "grammar",
                    Some("model2vec") => "model2vec",
                    Some("hybrid") => "hybrid",
                    Some("evidence") => "evidence",
                    Some("linear") => "linear",
                    Some("hybrid-v2") => "hybrid-v2",
                    Some("compositional") => "compositional",
                    _ => return Err("--engine must be grammar, test, compositional, or a semantic engine (model2vec, hybrid, evidence, linear or hybrid-v2)".into()),
                };
            }
            Some("--policy") => policy = true,
            Some("--model-dir") => {
                model_dir = Some(std::path::PathBuf::from(
                    args.next().ok_or("missing model directory")?,
                ))
            }
            Some("--semantic-config") => {
                config_file = Some(std::path::PathBuf::from(
                    args.next().ok_or("missing semantic config path")?,
                ))
            }
            Some("recognize" | "interactive" | "evaluate" | "embed" | "jsonl" | "validate") => {
                break next;
            }
            _ => return Err(USAGE.into()),
        }
    };

    if policy
        && !matches!(
            command.to_str(),
            Some("recognize" | "interactive" | "jsonl")
        )
    {
        return Err("--policy requires recognize, interactive or jsonl".into());
    }
    let catalog = load_catalog(catalog_file.as_deref())?;
    if command == "validate" {
        let path = args.next().ok_or("validate needs a dataset file")?;
        if args.next().is_some() {
            return Err("validate takes one dataset file".into());
        }
        let examples = dataset::load(BufReader::new(File::open(path)?))?;
        dataset::validate_catalog(&examples, &catalog)?;
        println!("{}", examples.len());
        return Ok(());
    }
    let loading = std::time::Instant::now();
    #[cfg(feature = "semantic")]
    let semantic;
    let selected: &dyn IntentRecognizer = match name {
        "test" | "grammar" | "compositional" if model_dir.is_some() || config_file.is_some() => {
            return Err("model options require a semantic engine".into());
        }
        "test" => &TestEngine,
        "grammar" => &GrammarRecognizer,
        "compositional" => &CompositionalRecognizer,
        #[cfg(feature = "semantic")]
        _ => {
            let path = model_dir.ok_or("--model-dir is required")?;
            let config = match config_file {
                Some(file) => std::fs::read_to_string(file)?,
                None => include_str!("../datasets/semantic-config.json").into(),
            };
            semantic = isle_local_nlu::semantic::Semantic::load(
                &path,
                &catalog,
                serde_json::from_str(&config)?,
                match name {
                    "hybrid" => isle_local_nlu::semantic::Mode::Hybrid,
                    "evidence" => isle_local_nlu::semantic::Mode::Evidence,
                    "linear" => isle_local_nlu::semantic::Mode::Linear,
                    "hybrid-v2" => isle_local_nlu::semantic::Mode::RevisedHybrid,
                    _ => isle_local_nlu::semantic::Mode::Baseline,
                },
            )?;
            if command == "embed" {
                if args.next().is_some() {
                    return Err("embed takes no arguments".into());
                }
                let mut out = io::stdout().lock();
                for line in io::stdin().lock().lines() {
                    serde_json::to_writer(&mut out, &semantic.embedding(&line?))?;
                    writeln!(out)?;
                }
                return Ok(());
            }
            &semantic
        }
        #[cfg(not(feature = "semantic"))]
        _ => return Err("build with --features semantic to use Model2Vec".into()),
    };
    if command == "embed" {
        return Err("embed requires a semantic engine".into());
    }
    let init_us = loading.elapsed().as_micros();
    let engine = (name, selected);
    let mut stdout = io::stdout().lock();
    if command == "recognize" {
        let text = args
            .next()
            .ok_or("recognize needs one text argument")?
            .into_string()
            .map_err(|_| "request must be UTF-8")?;
        if args.next().is_some() {
            return Err("recognize needs one text argument; quote requests with spaces".into());
        }
        return report(&mut stdout, engine, &text, &catalog, policy);
    }

    if command == "evaluate" {
        let path = args.next().ok_or("evaluate needs a dataset file")?;
        if args.next().is_some() {
            return Err("evaluate takes one dataset file".into());
        }
        let path = std::path::Path::new(&path);
        let file = File::open(path).map_err(|err| format!("dataset {}: {err}", path.display()))?;
        let examples = dataset::load(BufReader::new(file))
            .map_err(|err| format!("dataset {}: {err}", path.display()))?;
        let results = evaluation::evaluate(engine.1, &examples, &catalog);
        let output = EvaluationReport {
            engine: engine.0,
            init_us,
            results,
        };
        serde_json::to_writer_pretty(&mut stdout, &output)?;
        writeln!(stdout)?;
        return Ok(());
    }

    if args.next().is_some() {
        return Err("interactive and jsonl take no positional arguments".into());
    }
    let stdin = io::stdin();
    let jsonl = command == "jsonl";
    let terminal = !jsonl && stdin.is_terminal();
    let mut input = stdin.lock();
    let mut line = String::new();
    loop {
        if terminal {
            let mut stderr = io::stderr().lock();
            write!(stderr, "> ")?;
            stderr.flush()?;
        }
        line.clear();
        if input.read_line(&mut line)? == 0 {
            break;
        }
        let decoded;
        let text = if jsonl {
            decoded = serde_json::from_str::<String>(&line)?;
            &decoded
        } else {
            line.trim_end_matches(['\r', '\n'])
        };
        report(&mut stdout, engine, text, &catalog, policy)?;
        stdout.flush()?;
    }
    Ok(())
}

fn load_catalog(path: Option<&std::ffi::OsStr>) -> Result<Catalog, Box<dyn Error>> {
    let Some(path) = path else {
        return Ok(Catalog::from_reader(DEFAULT_CATALOG.as_bytes())?);
    };
    let path = std::path::Path::new(path);
    let result =
        File::open(path).map_err(|err| format!("application catalog {}: {err}", path.display()))?;
    Catalog::from_reader(BufReader::new(result))
        .map_err(|err| format!("application catalog {}: {err}", path.display()).into())
}

#[derive(Serialize)]
struct EvaluationReport<'a> {
    init_us: u128,
    engine: &'static str,
    #[serde(flatten)]
    results: evaluation::Evaluation<'a>,
}

fn report(
    stdout: &mut impl Write,
    engine: (&'static str, &dyn IntentRecognizer),
    text: &str,
    catalog: &Catalog,
    policy: bool,
) -> Result<(), Box<dyn Error>> {
    let started = std::time::Instant::now();
    let (result, diagnostics) = engine.1.explain_resolved(text, catalog);
    let recognition_ns = started.elapsed().as_nanos();
    let decision = policy.then(|| {
        isle_local_nlu::decision::decide(&result, diagnostics.as_ref(), engine.0 == "grammar")
    });
    let output = Report {
        engine: engine.0,
        input: text,
        recognition_ns,
        diagnostics,
        result,
        decision,
    };
    serde_json::to_writer(&mut *stdout, &output)?;
    writeln!(stdout)?;
    Ok(())
}
