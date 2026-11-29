# Isle local NLU experiment

This standalone Rust CLI recognizes dry-run intentions for the eight desktop action families in the [architecture investigation](docs/architecture.md). Choose `grammar` for deterministic natural-language recognition, `model2vec` for local semantic classification, `hybrid` for grammar with conservative semantic fallback, or `test` for the original fixture syntax. The CLI returns JSON and has no desktop executor, provider, or microphone integration.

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

For a build without the `semantic` feature, the two direct dependencies are Serde for typed JSON records and `serde_json` for reading and writing them. The CLI uses the Rust standard library for arguments, I/O, and grammar matching. The binary reads the supplied request, an optional catalog file, and any explicitly named dataset or local model files. It writes JSON to stdout and does not keep a session or store requests. The output may include the original request, so redirecting stdout can retain it.

On Linux with unprivileged network namespaces enabled, run the built binary in a fresh namespace to repeat the offline smoke test.

```sh
unshare -Urn target/release/isle-local-nlu --engine grammar recognize "Could you bring up Firefox?"
```

## Recognize requests

```sh
target/release/isle-local-nlu --engine grammar recognize "Could you bring up Firefox?"
target/release/isle-local-nlu --engine grammar recognize "Turn the volume down to twenty percent."
target/release/isle-local-nlu --engine grammar recognize "Open Firefox or Chrome."
target/release/isle-local-nlu --engine grammar interactive
printf '%s\n' 'Turn on Do Not Disturb.' 'Set volume to 150%.' 'How do I open Firefox?' |
  target/release/isle-local-nlu --engine grammar interactive
```

A successful recognition produces a single JSON record.

```json
{"engine":"grammar","input":"Could you bring up Firefox?","outcome":"recognized","intention":{"intent":"open_app","application":{"display_name":"Firefox","desktop_id":"org.mozilla.firefox.desktop"}}}
```

`interactive` reads one request per line until EOF (Ctrl+D in a terminal). Prompts go to stderr only when stdin is a terminal. Each request emits JSON on stdout with one of five outcomes. `recognized` includes the typed intention, `ambiguous` includes the kind of ambiguity, `missing_parameters` names the first required parameter, and `rejected` includes the reason. `unsupported` indicates no engine match. Recognition outcomes exit successfully. Invalid usage, invalid catalogs and I/O failures are CLI errors with nonzero exit status.

## Fixture engine

`--engine test` remains the default for compatibility. For example, run `target/release/isle-local-nlu --engine test recognize "open Firefox"`.

| Fixture syntax | Meaning |
|---|---|
| `open NAME`, `close NAME` | Resolve one application. Close considers running entries. |
| `volume set LEVEL`, `brightness set LEVEL` | Request an absolute level between 0 and 100. |
| `volume up`, `volume down`, `brightness up`, `brightness down` | Request one relative step. |
| `dark_mode on`, `dark_mode off`, `dnd on`, `dnd off` | Request an explicit setting state. |
| `screenshot`, `lock` | Propose opening the screenshot interface or locking the screen. |

Use the literal fixture syntax without sentence punctuation. Both engines' level slots accept decimal digits, optional `%` or `percent`, and English cardinals such as `one hundred` and `fifty-two`. A bare decimal is a percent level. `Half` and `a half` mean 50% of the scale. `Half percent` and `a half percent` mean 0.5%. Other fractions are unsupported. Relative requests have one direction and no amount. A target expressed as “down to 20%” is absolute, while “down by 20%” has no fixed-step interpretation.

## Catalog and fixture data

Pass `--catalog FILE` before the command to use a JSON array like [applications.json](fixtures/applications.json). Entries require a nonempty `display_name` and a unique `desktop_id` ending in `.desktop`. `aliases` defaults to empty and `running` defaults to false. An exact normalized ID takes precedence. Other matches use the exact normalized display name and aliases, with case and whitespace normalized. If more than one match remains after filtering for running apps on a close request, the result lists the candidates. The returned name and ID retain their catalog spelling.

[smoke.json](fixtures/smoke.json) keeps the 30 original framework fixtures. Each version 1 example has `text`, `category`, and the complete `expected` outcome. Add fixture syntax regressions there and add grammar development cases in [tests/grammar.rs](tests/grammar.rs). The tests check the entire typed outcome, including parameters. Keep development cases separate from the evaluation dataset.

## Grammar and validation

Each rule in [grammar.rs](src/grammar.rs) is a typed intent form and a sequence of phrase fragments. Each fragment lists literal alternatives, and an empty alternative makes it optional. Volume and brightness nouns, verbs, articles, and polite phrasing are reusable. This design takes inspiration from HassIL's alternatives, optional phrases, slots, and reusable rules. Isle's rules and examples were written for this experiment. [HassIL](https://github.com/OHF-Voice/hassil) · [Home Assistant intents](https://github.com/OHF-Voice/intents)

The matcher tracks reachable token positions after each fragment and merges equivalent paths. It matches from the start through the end of the command, after accounting for permitted polite prefixes and suffixes. It caps input at 512 bytes after trimming and 48 whitespace-delimited tokens. Application and absolute-level forms bind the remainder to their one typed slot. The matcher borrows the original substring with its spelling, whitespace, and internal punctuation. It considers sentence-ending punctuation and commas before polite suffixes as framing while also testing punctuation-preserving app spans.

The [recognizer interface](src/recognition.rs) passes candidates to [shared validation](src/validation.rs). Unbound app spans and unparseable level spans can be ruled out when another match binds successfully. Equivalent validated outcomes merge. Distinct surviving matches yield ambiguity. For example, opening a cataloged app actually named “Screenshot Tool” competes with opening GNOME's screenshot interface.

Known app names matched to an original input span can contain words such as “not,” “or,” and “but.” The shared guards check those words outside the known span and retain coarse checks for explicit clause boundaries. They can miss paraphrases or reject benign requests. The tests show that an overeager engine can still propose an app with valid parameters for an unrelated request. The grammar itself supplies the directive evidence here. [Engine boundary tests](tests/framework.rs)

Keep action mapping in a later adapter downstream of validation. For `open_app` and `close_app`, a stable ID should be looked up exactly at dispatch time. For `volume` and `brightness`, pass the requested level or map the relative enum to `up` or `down`, currently one 10-percentage-point step. Isle's brightness adapter floors applied levels at 1% even when the requested level is 0%. A positive volume assignment can unmute output. `dark_mode` and `dnd` need explicit `on: true` or `on: false`. The screenshot intention maps to opening GNOME's screenshot interface, and the lock intention maps to the existing lock request. Execution and confirmed completion are outside this experiment.

## Evaluation

```sh
target/release/isle-local-nlu --engine grammar \
  --catalog datasets/grammar-applications.json \
  evaluate datasets/grammar-evaluation.json
```

The runner prints JSON totals, counts by category, each mismatch, and warm latency. Exact matches require the same outcome and fields, including application IDs, levels and rejection reasons. Incorrect acceptance includes a wrong accepted intent or parameters and any action accepted on a non-action label. Incorrect rejection means an expected action received a non-action outcome. Unsupported rejection counts any non-action outcome on examples labeled `unsupported`.

The 76 evaluation requests were authored with Codex for this experiment after the recognition code was frozen, without using its predictions. They include supported combinations, new app names, deliberately uncovered phrase families and challenging non-actions. The author knew the baseline coverage, and some cases were deliberately selected to test it. These are written requests, with no independent contributor data or real speech. Keep the current dataset as a comparison snapshot. If results inform tuning, collect a fresh held-out set for the next evaluation. [Evaluation requests](datasets/grammar-evaluation.json) · [Evaluation catalog](datasets/grammar-applications.json)

| Metric | Observed result |
|---|---:|
| Exact expected-outcome matches | 67 / 76 (88.2%) |
| Correct intent and parameters among expected actions | 37 / 44 (84.1%) |
| Incorrect acceptances | 0 / 76 |
| Expected actions with a non-action outcome | 7 / 44 |
| Requests labeled unsupported that produced no action | 12 / 12 |
| Warm median / P95 | 3.332 µs / 10.992 µs |

All seven incorrectly rejected actions use the uncovered phrase families, such as “Could you dial the volume back?” and “Please dim the display.” Two other mismatches were questions that received a different non-action label. Zero observed incorrect acceptances describes this finite set only.

Timing used Rust 1.88.0 in the release profile on Fedora Silverblue 45 x86-64, Intel Core i7-12800H, with 20 logical CPUs and 31.0 GiB RAM. The recognizer ran on one thread and collected 1,520 in-process timing samples over 20 passes after scoring. Timings include shared validation and exclude dataset loading, serialization and process startup.

## Local Model2Vec setup

Enable the optional `semantic` feature on Rust 1.88.0. A C++ compiler is needed to build the tokenizer's suffix-array dependency. On an immutable Fedora host, the build can also run in a Toolbox with Rust and a compiler available. The CLI uses native inference and requires no Python runtime. Python 3 and GNU Time are used by the benchmark scripts only.

```sh
# After the one-time Cargo fetch described above
cargo +1.88.0 build --release --locked --offline --features semantic

# Explicit one-time model download from Hugging Face
sh scripts/install-potion.sh
```

The installer verifies three SHA-256 checksums before publishing the directory under the gitignored `models/` path. Run it on a clean setup. An existing installation can be used directly. The CLI checks all three files again at load time and reports missing or corrupt artifacts as errors. See the [pinned revision and checksums](docs/model2vec.md#model-and-runtime).

```sh
target/release/isle-local-nlu --engine model2vec --model-dir models/potion \
  recognize "Please boost speaker volume"
target/release/isle-local-nlu --engine model2vec --model-dir models/potion interactive
target/release/isle-local-nlu --engine hybrid --model-dir models/potion \
  --catalog datasets/grammar-applications.json recognize "Can you put my audio at fifty-five percent?"
```

Semantic reports include a diagnostic route, top label and runner-up, cosine score and margin, and any extracted spans. The values express embedding similarity. Calibration uses an action-coverage and incorrect-acceptance trade-off. The validated outcome is a separate field. The hybrid retains grammar matches, rejections, ambiguities and missing-slot outcomes and considers semantic classification only on `unsupported`.

## Verify and reproduce the semantic comparison

```sh
cargo +1.88.0 clippy --locked --offline --all-targets --features semantic -- -D warnings
cargo +1.88.0 test --locked --offline --features semantic
unshare -Urn sh -c 'cat /proc/net/dev && cargo +1.88.0 test --locked --offline --features semantic --test cli -- --ignored'

target/release/isle-local-nlu --engine model2vec --model-dir models/potion \
  --catalog datasets/grammar-applications.json evaluate datasets/semantic-heldout.json
python3 scripts/compare.py /tmp/isle-semantic-comparison.json
```

Run these commands from `experiments/local-nlu`. The installed-model test reads the three local files under `models/potion` and the network namespace provides only loopback. The normal tests also cover absent and corrupt model files. The comparison script uses the frozen configuration and all three datasets with the release binary built above. It records initialization, warm and fresh-process latency, CPU time and process RSS. To rerun the validation grid explicitly, use `python3 scripts/calibrate.py`, which writes the calibration report and selected config into the experiment. Rebuild afterward if you want the default CLI config to reflect any changes.

Use the [independent evaluation collector](#milestone-6--independent-evaluation-and-local-voice) to enter requests and typed labels before viewing results. The Rust evaluator also accepts the version 1 dataset structure directly.

The grammar covers explicit English directive families. The semantic engine extends some of those families but still abstains on many indirect requests, unfamiliar verb constructions, and unresolved parameters. It also accepted two physically ambiguous requests in the challenge set. See the [Model2Vec evaluation](docs/model2vec.md) for the comparison and known failure modes.

## Recognition quality experiments

Use the existing pinned model and the semantic release build to run the Milestone 5 engines. The original `model2vec` and `hybrid` engines reproduce the prior recognition baseline. `evidence` adds digital property checks, `linear` uses the trained Potion classifier with those checks, and `hybrid-v2` also tests bounded recovery from lexical grammar rejections.

```sh
cargo +1.88.0 build --release --locked --offline --features semantic
target/release/isle-local-nlu --engine evidence --model-dir models/potion \
  --policy recognize "Raise the monitor"
target/release/isle-local-nlu --engine hybrid-v2 --model-dir models/potion \
  --catalog datasets/grammar-applications.json --policy recognize "Run Why Not Studio now"
python3 scripts/compare-quality.py /tmp/isle-quality-comparison.json
```

For independent evaluation, use the Milestone 6 comparator below. To refit the experiment's checked-in linear head, run `python3 scripts/train-quality.py fit`, rebuild the semantic release binary, run `python3 scripts/train-quality.py calibrate`, and rebuild once more. The fit and calibration commands rewrite the local weights file. Python is only used for development and evaluation. See the [Milestone 5 report](docs/recognition-quality.md) for the failure audit, results, and contribution format.

## Milestone 6 · independent evaluation and local voice

Use Python 3.11 or newer with the semantic release build. Run the commands below from `experiments/local-nlu`. The collector saves labels locally and hides NLU results until comparison. The same dataset can contain typed and spoken requests. Use the scenario guide to plan about 100 independently worded requests across multiple sessions. [Collection protocol, privacy and report definitions](docs/human-evaluation.md)

```sh
cargo +1.88.0 build --release --locked --offline --features semantic

# Collect typed requests. Run the same command to resume or review labels.
python3 scripts/human-eval.py collect

# Generic standalone voice dry run. Enter starts each capture. Transcripts appear
# on screen, with no dataset save. Omit --engines to try all seven engines.
python3 scripts/human-eval.py voice --engines hybrid-v2

# Collect labeled spoken requests into local/human.json. Label the intent before
# capture, then save the raw transcript and any manually corrected wording.
python3 scripts/human-eval.py voice --dataset local/human.json

# After collection, validate and freeze a comparative baseline.
python3 scripts/human-eval.py validate
python3 scripts/human-eval.py compare --output local/baseline.json
python3 scripts/human-eval.py inspect local/baseline.json 1
```

Standalone `compare --text TEXT` runs the same text through all engines and saves nothing by default. Append `--engines grammar evidence` to compare a subset. Append `--json` with `--text` for full JSON on stdout. Dataset comparison writes a JSON report and prints a compact summary. After baseline evaluation, copy selected report rows into a separate local development file with `python3 scripts/human-eval.py export local/baseline.json 1 4`.

The default catalog is `datasets/grammar-applications.json`. For installed apps, generate a snapshot before starting collection. For manual catalogs, supply a file in the [catalog format](#catalog-and-fixture-data). Use the same catalog on collect, voice, validate and compare. `--catalog` and other global options precede the subcommand.

```sh
python3 scripts/human-eval.py catalog
python3 scripts/human-eval.py --catalog local/applications.json collect
```

Voice uses the existing local `isle-whisper` executable and model, and requires a PipeWire microphone and a `pw-record` build with raw capture and sample-count support. Use `voice --help` for the local executable, existing model, duration and language options. Both inference stages stay on the machine. Confirmations, clarifications and automatic eligibility are dry-run outputs.

[Manual volume results](docs/manual-testing.md) · [Compositional recognition proposal](docs/architecture.md#future-investigation--compositional-adjustments) · [Milestone 6 verification](docs/human-evaluation.md#verification)

Run the collection and subprocess fixture tests with:

```sh
python3 -m unittest discover -s scripts -p 'test_human_eval.py' -v
```

## Milestone 7 — compositional recognition

The `compositional` engine runs without the semantic feature or a model. It combines family, operation, speech-act and parameter evidence, and keeps a successful grammar result when the request passes its safety checks. Newly interpreted requests require confirmation. Relative adjustments with a specified amount remain unsupported. The CLI emits dry-run decisions and has no desktop executor.

```sh
cargo +1.88.0 build --release --locked --offline
target/release/isle-local-nlu --engine compositional --policy recognize \
  'Could you bring the volume down to thirty percent?'
target/release/isle-local-nlu --engine compositional --policy interactive
target/release/isle-local-nlu --engine compositional \
  --catalog datasets/grammar-applications.json evaluate datasets/compositional-development.json
python3 scripts/human-eval.py compare --engines compositional \
  --text 'I’d prefer the light theme.' --json
```

The diagnostics include the original UTF-8 byte spans for evidence and parameters, the speech act and negation scope, the grammar outcome, the final route, and the result of typed validation. The Python comparator defaults to all seven engines. It needs the semantic release build and existing pinned model for the five Model2Vec-based engines.

[Design](docs/compositional-design.md) · [Results and reproducible benchmarks](docs/milestone7-results.md)
