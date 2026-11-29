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
    dataset, evaluation,
    grammar::GrammarRecognizer,
    recognition::{IntentRecognizer, RecognitionOutcome, resolve_proposal},
    test_engine::TestEngine,
};
use serde::Serialize;

const USAGE: &str =
    "Usage: isle-local-nlu [--catalog FILE] [--engine grammar|test|model2vec|hybrid] recognize TEXT
       isle-local-nlu [--catalog FILE] [--engine grammar|test|model2vec|hybrid] interactive
       isle-local-nlu [--catalog FILE] [--engine grammar|test|model2vec|hybrid] evaluate DATASET

Semantic engines require --model-dir DIR and accept --semantic-config FILE.
The default engine is test. Select grammar for natural-language requests.
Use a quoted TEXT argument for individual requests, or one request per line on stdin.";

const DEFAULT_CATALOG: &str = include_str!("../fixtures/applications.json");

#[derive(Serialize)]
struct Report<'a> {
    engine: &'static str,
    input: &'a str,
    #[serde(skip_serializing_if = "Option::is_none")]
    diagnostics: Option<serde_json::Value>,
    #[serde(flatten)]
    result: RecognitionOutcome,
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
                    _ => return Err("--engine must be grammar or test, or a semantic engine (model2vec or hybrid)".into()),
                };
            }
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
            Some("recognize" | "interactive" | "evaluate") => break next,
            _ => return Err(USAGE.into()),
        }
    };

    let catalog = load_catalog(catalog_file.as_deref())?;
    let loading = std::time::Instant::now();
    #[cfg(feature = "semantic")]
    let semantic;
    let selected: &dyn IntentRecognizer = match name {
        "test" | "grammar" if model_dir.is_some() || config_file.is_some() => {
            return Err("model options require a semantic engine".into());
        }
        "test" => &TestEngine,
        "grammar" => &GrammarRecognizer,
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
                name == "hybrid",
            )?;
            &semantic
        }
        #[cfg(not(feature = "semantic"))]
        _ => return Err("build with --features semantic to use Model2Vec".into()),
    };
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
        return report(&mut stdout, engine, &text, &catalog);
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
        return Err("interactive takes no positional arguments".into());
    }
    let stdin = io::stdin();
    let terminal = stdin.is_terminal();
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
        report(
            &mut stdout,
            engine,
            line.trim_end_matches(['\r', '\n']),
            &catalog,
        )?;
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
) -> Result<(), Box<dyn Error>> {
    let (proposal, diagnostics) = engine.1.explain(text);
    let output = Report {
        engine: engine.0,
        input: text,
        diagnostics,
        result: resolve_proposal(proposal, text, catalog),
    };
    serde_json::to_writer(&mut *stdout, &output)?;
    writeln!(stdout)?;
    Ok(())
}
