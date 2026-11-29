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
    recognition::{IntentRecognizer, RecognitionOutcome, recognize},
    test_engine::TestEngine,
};
use serde::Serialize;

const USAGE: &str = "Usage: isle-local-nlu [--catalog FILE] [--engine grammar|test] recognize TEXT
       isle-local-nlu [--catalog FILE] [--engine grammar|test] interactive
       isle-local-nlu [--catalog FILE] [--engine grammar|test] evaluate DATASET

The default engine is test. Select grammar for natural-language requests.
Use a quoted TEXT argument for individual requests, or one request per line on stdin.";

const DEFAULT_CATALOG: &str = include_str!("../fixtures/applications.json");

#[derive(Serialize)]
struct Report<'a> {
    engine: &'static str,
    input: &'a str,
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
    let mut engine: (&str, &dyn IntentRecognizer) = ("test", &TestEngine);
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
                engine = match args.next().as_deref().and_then(|value| value.to_str()) {
                    Some("test") => ("test", &TestEngine),
                    Some("grammar") => ("grammar", &GrammarRecognizer),
                    _ => return Err("--engine must be grammar or test".into()),
                };
            }
            Some("recognize" | "interactive" | "evaluate") => break next,
            _ => return Err(USAGE.into()),
        }
    };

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
        let catalog = load_catalog(catalog_file.as_deref())?;
        return report(&mut stdout, engine, &text, &catalog);
    }

    if command == "evaluate" {
        let path = args.next().ok_or("evaluate needs a dataset file")?;
        if args.next().is_some() {
            return Err("evaluate takes one dataset file".into());
        }
        let catalog = load_catalog(catalog_file.as_deref())?;
        let path = std::path::Path::new(&path);
        let file = File::open(path).map_err(|err| format!("dataset {}: {err}", path.display()))?;
        let examples = dataset::load(BufReader::new(file))
            .map_err(|err| format!("dataset {}: {err}", path.display()))?;
        let results = evaluation::evaluate(engine.1, &examples, &catalog);
        let output = EvaluationReport {
            engine: engine.0,
            results,
        };
        serde_json::to_writer_pretty(&mut stdout, &output)?;
        writeln!(stdout)?;
        return Ok(());
    }

    if args.next().is_some() {
        return Err("interactive takes no positional arguments".into());
    }
    let catalog = load_catalog(catalog_file.as_deref())?;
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
    let output = Report {
        engine: engine.0,
        input: text,
        result: recognize(engine.1, text, catalog),
    };
    serde_json::to_writer(&mut *stdout, &output)?;
    writeln!(stdout)?;
    Ok(())
}
