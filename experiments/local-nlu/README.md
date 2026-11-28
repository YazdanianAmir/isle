# Isle local NLU experiment

This standalone Rust CLI exercises the text recognition framework from [Milestone 1](docs/architecture.md). Its only engine, `test`, accepts a small fixture command syntax. The CLI produces a recognition report and has no desktop executor, provider, microphone, or model loader.

## Build and verify

Use Rust 1.88.0 with Cargo, rustfmt and Clippy. The package has its own workspace and lockfile. A clean Cargo cache needs one registry fetch. Subsequent builds and tests can use the cache offline.

```sh
cd experiments/local-nlu
cargo +1.88.0 fetch --locked
cargo +1.88.0 fmt --all -- --check
cargo +1.88.0 clippy --locked --offline --all-targets -- -D warnings
cargo +1.88.0 test --locked --offline
cargo +1.88.0 build --locked --offline --release
```

The two direct dependencies are Serde for typed JSON records and `serde_json` for reading and writing them. The CLI uses the Rust standard library for arguments and I/O. The binary reads the supplied request and an optional catalog file. It writes JSON to stdout and does not keep a session or store requests. The JSON includes the original request, so redirecting stdout can retain it.

On Linux with unprivileged network namespaces enabled, run the built binary in a fresh namespace to repeat the offline smoke test.

```sh
unshare -Urn target/release/isle-local-nlu recognize "open Firefox"
```

## Try the fixture engine

```sh
target/release/isle-local-nlu --engine test recognize "open Firefox"
target/release/isle-local-nlu recognize "brightness set seventy-five percent"
target/release/isle-local-nlu --catalog fixtures/applications.json recognize "open editor"
target/release/isle-local-nlu interactive
printf '%s\n' 'dnd off' 'volume set 150%' 'How do I open Firefox?' |
  target/release/isle-local-nlu interactive
```

A successful recognition produces a single JSON record.

```json
{"engine":"test","input":"open Firefox","outcome":"recognized","intention":{"intent":"open_app","application":{"display_name":"Firefox","desktop_id":"org.mozilla.firefox.desktop"}}}
```

`interactive` reads one request per line until EOF (Ctrl+D in a terminal). Prompts go to stderr only when stdin is a terminal. Each request emits JSON on stdout with one of five outcomes. `recognized` includes the typed intention, `ambiguous` includes the kind of ambiguity, `missing_parameters` names the first required parameter, and `rejected` includes the reason. `unsupported` indicates no engine match. Recognition outcomes exit successfully. Invalid usage, invalid catalogs and I/O failures are CLI errors with nonzero exit status.

| Fixture syntax | Meaning |
|---|---|
| `open NAME`, `close NAME` | Resolve one application. Close considers running entries. |
| `volume set LEVEL`, `brightness set LEVEL` | Request an absolute level between 0 and 100. |
| `volume up`, `volume down`, `brightness up`, `brightness down` | Request one relative step. |
| `dark_mode on`, `dark_mode off`, `dnd on`, `dnd off` | Request an explicit setting state. |
| `screenshot`, `lock` | Propose opening the screenshot interface or locking the screen. |

Use the literal fixture syntax without sentence punctuation. Level slots accept decimal digits, optional `%` or `percent`, English cardinals such as `one hundred` and `fifty-two`, and `half` or `a half`. A bare decimal is a percent level. Relative requests have one direction and no amount. The parser distinguishes malformed values from values outside the allowed range.

## Catalog and fixture data

Pass `--catalog FILE` before the command to use a JSON array like [applications.json](fixtures/applications.json). Entries require a nonempty `display_name` and a unique `desktop_id` ending in `.desktop`. `aliases` defaults to empty and `running` defaults to false. An exact normalized ID takes precedence. Other matches use the exact normalized display name and aliases, with case and whitespace normalized. If more than one match remains after filtering for running apps on a close request, the result lists the candidates. The returned name and ID retain their catalog spelling.

[smoke.json](fixtures/smoke.json) is a version 1 fixture file. Each example has `text`, `category`, and the complete `expected` outcome. Add an example by copying a record and updating those fields, then run `cargo +1.88.0 test --locked --offline`. The test loads the file and checks the entire typed result, including parameters. These hand-written fixtures exercise the framework under the test syntax. Future training, calibration and held-out evaluation data will need separate splits.

## Code and future mapping

- [recognition.rs](src/recognition.rs) defines the `IntentRecognizer` trait and `Proposal` enum. A trait defines a shared method contract across engines. Each proposal has a known shape and can borrow a slot as `&str` from the input. The lifetime annotation ties that slot to the request, so the borrow cannot outlive it.
- [validation.rs](src/validation.rs) screens the full text and binds the proposed slots using [catalog.rs](src/catalog.rs) and [number.rs](src/number.rs). [intent.rs](src/intent.rs) defines the final enums. Exhaustive matching forces a new intent to be handled explicitly. The private `Percent` field requires a range-checked conversion. A result owns resolved identifiers and names, so it can outlive the request and catalog borrow.
- `Result` carries a value or an error for parsing and I/O. `RecognitionOutcome` describes expected domain outcomes, including declines that are normal during interactive use. [dataset.rs](src/dataset.rs) loads typed expected outcomes, and [main.rs](src/main.rs) handles CLI I/O and serializes reports.

Keep action mapping in a later adapter downstream of validation. For `open_app` and `close_app`, a stable ID should be looked up exactly at dispatch time. For `volume` and `brightness`, pass the requested level or map the relative enum to `up` or `down`, currently one 10-percentage-point step. Isle's brightness adapter floors applied levels at 1% even when the requested level is 0%. A positive volume assignment can unmute output. `dark_mode` and `dnd` need explicit `on: true` or `on: false`. The screenshot intention maps to opening GNOME's screenshot interface, and the lock intention maps to the existing lock request. Execution and confirmed completion are outside this experiment.

## Limits and Milestone 3

The shared request checks conservatively flag explicit English negation, common question forms, some quoted, hypothetical or reported wording, explicit alternatives, and obvious compound requests. Their marker-based rules can miss paraphrases and reject innocent app names or text. A polite prefix only lets a request reach the engine. It gives no assurance that the rest of the request is a directive.

Build the next recognizer as a data-driven, whole-utterance grammar that proposes the same typed candidates and borrows exact slot spans. Add tests for natural paraphrases, polite requests, clause boundaries and questions that resemble commands. Keep the smoke fixtures for infrastructure regressions and create separate held-out paraphrase families for measuring recognition.
