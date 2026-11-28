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
    recognition::{RecognitionOutcome, recognize},
    test_engine::TestEngine,
};
use serde::Serialize;

const USAGE: &str = "Usage: isle-local-nlu [--catalog FILE] [--engine test] recognize TEXT
       isle-local-nlu [--catalog FILE] [--engine test] interactive

Only the fixture engine is available in Milestone 2.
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
                if args.next().as_deref().and_then(|value| value.to_str()) != Some("test") {
                    return Err("--engine must be test in Milestone 2".into());
                }
            }
            Some("recognize" | "interactive") => break next,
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
        return report(&mut stdout, &text, &catalog);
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
        report(&mut stdout, line.trim_end_matches(['\r', '\n']), &catalog)?;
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

fn report(stdout: &mut impl Write, text: &str, catalog: &Catalog) -> Result<(), Box<dyn Error>> {
    let output = Report {
        engine: "test",
        input: text,
        result: recognize(&TestEngine, text, catalog),
    };
    serde_json::to_writer(&mut *stdout, &output)?;
    writeln!(stdout)?;
    Ok(())
}
