# Independent typed and spoken evaluation

## Collection protocol

Start with approximately 100 requests across several short sessions. A workable first allocation is about 65 everyday requests and 35 deliberate boundary cases, using both typed and spoken input. Keep each request in the wording you would naturally use. Rotate the scenarios and properties across sessions. Aim to cover each supported label several times, including the less frequent ones. Record totals and gaps by label, style and input modality before interpreting an aggregate.

| Label coverage | Scenarios to author in your own words |
|---|---|
| `open_app`, `close_app` | Launch a particular installed application and close a particular app marked running in the snapshot. Include ordinary names and how you naturally refer to them. |
| `volume_set`, `volume_up`, `volume_down` | Set output audio to an absolute level, then request louder or quieter audio by a single unspecified step. |
| `brightness_set`, `brightness_up`, `brightness_down` | Set display brightness to an absolute level, then request a brighter or dimmer display by a single unspecified step. |
| `dark_on`, `dark_off` | Switch the desktop color scheme in each direction, including natural names for the modes. |
| `dnd_on`, `dnd_off` | Suppress notifications and restore them in separate requests. |
| `screenshot`, `lock` | Open the screenshot controls and lock the session. Distinguish opening the controls from taking or saving a capture. |

Mix direct everyday directions with polite, informal and naturally paraphrased requests. For boundary testing, vary missing versus unknown apps, competing targets, physical movement versus digital adjustments, negation, opposing directions, informational questions, hypothetical statements, quoted or reported instructions, unsupported actions and multiple or conflicting actions. Contrast absolute levels, fixed relative steps, custom relative amounts and invalid levels. For a custom relative amount, write your intended operation, direction and units in the capability note and label the capability unavailable. An ambiguous physical or digital request can have an unsupported recognition expectation with clarification marked appropriate, or an explicit ambiguity expectation when a typed ambiguity applies.

Use the catalog snapshot when labeling app IDs and running status. Record the expected outcome and parameters by intended meaning. Choose `not_applicable` for a non-action without an applicable capability. Mark deliberately tricky phrasing or scenarios as challenging even if they request a supported feature. Spoken collection records the expected outcome and optional intended words before microphone capture. Record a correction only when you know what was actually said, which can differ from the initial plan. Preserve the raw Whisper text including empty text and whitespace. When intended words were entered, the correction menu offers **1 — Use intended utterance as correction**, **2 — Enter a manual correction**, and **3 — Keep transcript without correction**. The first is the default when the transcript differs beyond casing, whitespace or trailing sentence punctuation; otherwise the third is the default. Choose the first only if you really spoke the intended words. If your speech differed from your plan, enter the actual words manually. Without intended words, the original optional correction prompt remains. This changes neither the saved raw transcript nor the expected outcome.

Collection hides all NLU results. Finish collection and corrections before running the baseline. During independent sessions, avoid standalone dry runs on prospective requests and avoid revising expectations in response to engine outputs. The file records collection timestamps, modality, difficulty and catalog hash. Add optional categories to track scenarios or sessions without entering personal identifiers. A version 1 dataset can still be used with the Rust evaluator. The Python comparator interprets the extra metadata and skips unfinished spoken rows.

## Catalog and privacy

Use the controlled default catalog or create a snapshot using `human-eval.py catalog`. This lists visible GIO desktop entries, keeping display names and stable desktop IDs. GIO applies XDG discovery and visibility, and the generator uses the existing GJS runtime. The catalog uses only desktop-entry metadata and user-supplied running IDs. Running status defaults to false. To include a successful close scenario, pass `--running DESKTOP_ID` when generating the snapshot, or set `"running": true` in a manually supplied catalog before starting collection. This is dry-run context. Use the same catalog snapshot for the whole dataset. A manual alternative is a JSON array of `display_name`, `desktop_id`, optional `aliases` and optional `running`. [Controlled catalog](../datasets/grammar-applications.json)

By default, datasets, catalogs, reports and regression exports use the gitignored `local/` directory. Keep custom destinations private and outside tracking. The collector atomically replaces saves and preserves pending spoken labels across interruption. Audio goes to a private temporary directory and is removed as soon as transcription finishes or unwinds with an error, Ctrl-C or SIGTERM. SIGKILL, a crash, or power loss can leave an `isle-nlu-audio-*` directory in the system temporary directory. Check for a stale directory you own after abnormal termination. Default voice dry runs display transcripts in the terminal and keep them in process memory while recognizing; terminal scrollback or user redirection may retain what is displayed. Using `voice --dataset` explicitly saves transcripts. Reports and copied development cases also contain the original text. Everything runs locally with no assistant daemon, provider, conversation log, telemetry or action executor.

The local helper was verified at `~/.local/bin/isle-whisper` (version 1.7.3). It resolves the model from `$XDG_DATA_HOME/isle/models` or `~/.local/share/isle/models`. This installation has `ggml-small-q8_0.bin` and `ggml-silero-v5.1.2.bin`. The tool defaults to the existing small model, CPU mode, English and five seconds of capture. Override the helper, installed model, language or duration using `voice --help`. The warm helper writes a readiness object, receives `{"audio":"<path>"}`, and replies with a text or error object. PipeWire 1.6.12 here advertises `--raw` and `--sample-count`. The experiment requires both for bounded mono 16 kHz s16 capture. Older PipeWire versions without these options and systems without a usable PipeWire input device are outside this path. The helper expects raw little-endian s16 PCM, as supplied on this machine. Ctrl-C exits and the selected process and audio are cleaned up.

### PipeWire bounded-recording compatibility

Live testing observed `pw-record --sample-count 80000` return status 1 despite producing exactly 160000 bytes (five seconds of mono 16 kHz s16 PCM), with no reported stderr. The recorder now requires the exact requested byte count. It accepts status 1 only when the capture is complete and stderr is empty, emitting a compatibility warning; other nonzero statuses, incomplete or oversized files, status 1 with diagnostics, and timeouts remain failures. Errors include the byte counts, exit status when available, and stderr. This is a conservative workaround for the observed behavior, not a verified upstream root cause or proof of speech quality. Live transcription still needs verification on the affected machine.

The focused recorder regression tests use synthetic subprocesses and require neither a microphone nor a Rust build:

```sh
(cd scripts && python3 -m unittest -v test_human_eval.RecorderTests)
```

## Reading a baseline report

The report contains original and corrected transcript results separately, the engine diagnostics, and the dry-run decision for each engine. The original aggregates are in `summary`. The `corrected_summary` aggregates use an explicit saved correction where available and the original transcript for other rows. It also records the dataset and catalog hashes, source revision and working source hashes, runtime binary hash, semantic configuration and model payload hashes. Spoken rows carry the helper, model and language metadata for that capture. Baseline reproducibility assumes the selected binary was rebuilt from the reported checkout with the frozen inputs. Compare all seven engines on the same catalog and complete dataset.

- Exact matches include the full outcome and any parameters, ambiguity candidates or rejection reason. Correct actions require the same typed intent and slots. Coverage, incorrect proposals, and correct/incorrect automatic eligibility and confirmation are separate measures. Confirmation may be correct yet introduce friction. Clarification is judged against the pre-labeled expectation. An unsupported case counts as declined if no action was proposed, including clarification and rejection. The capability note and separate unavailable-capability count distinguish these cases from missed supported requests.
- Inspect style and modality groups and use per-row traces and signals to audit the counts. A correct family and wrong operation, opposing direction, correct label blocked by grounding, entity or parameter errors, actual ambiguity, and wrong-parameter actions can overlap. The paired routing signals compare the hybrids with their standalone nearest peers, Model2Vec and Evidence. They approximate what a different routing choice might have done. Grammar-only paths expose outcomes and, for hybrids, a route, but may lack intermediate evidence about matching or extraction.
- A corrected transcript recovering the expected outcome flags a recognition-critical transcription difference. If both fail, inspect each result for NLU or policy issues and use your knowledge of the speech to attribute the error. A changed raw result alone does not establish the cause. The comparator always runs actual Whisper text first with no automatic cleanup or correction.
- `recognition_ns` measures the Rust explain, grounding and validation path before policy and JSON emission. It includes optional trace construction. `nlu_round_trip_ns` also includes policy, serialization, subprocess IPC and scheduling. The first request may include remaining model startup. `whisper_ns` measures warm helper request/response, including its audio read. `recording_ns` includes the recording subprocess and requested capture window. `component_sum_ns` adds recorded capture and Whisper times to the new NLU round trip during batch evaluation. Standalone voice also shows live elapsed time from recording start to each engine response, so later engines in an all-engine run include the earlier engines' responses. These are distinct from the dedicated warm latency benchmarks.

Save the first complete report as the frozen independent baseline. Read failures by family, operation, extraction, grounding, routing, and transcription before deciding what to investigate. Use `export` to copy selected report rows to a particular development dataset when you are ready to use them for development. Reclassify the independent set as development if it influences tuning and collect a new untouched evaluation set. Keep frozen reports, known volume diagnostics, development rows, training, calibration and independent requests separate.

## Milestone 6 verification

Rust 1.88.0 formatting, warnings-denied Clippy, automated tests and locked offline release builds passed for both feature configurations. The existing experiment cache at `/tmp/isle-local-nlu-cargo` was used because Cargo's default cache lacked the semantic dependency index. The default build passed 24 tests. The semantic build passed 27 regular tests and three installed-model tests inside an `unshare -Urn` namespace with only loopback. Those tests compare direct recognition, line-interactive recognition, and JSONL batch recognition across all six engines, including exact preservation of multiline JSONL input. The policy tests cover all 14 typed intentions across grammar and semantic routes, plus each non-action decision category.

```sh
cargo +1.88.0 fmt --all -- --check
cargo +1.88.0 clippy --locked --offline --all-targets -- -D warnings
cargo +1.88.0 test --locked --offline
cargo +1.88.0 build --release --locked --offline
cargo +1.88.0 clippy --locked --offline --all-targets --features semantic -- -D warnings
cargo +1.88.0 test --locked --offline --features semantic
cargo +1.88.0 build --release --locked --offline --features semantic
unshare -Urn sh -c 'cat /proc/net/dev && cargo +1.88.0 test --locked --offline --features semantic --test cli -- --ignored'
python3 -m unittest discover -s scripts -p 'test_human_eval.py' -v
unshare -Urn python3 scripts/compare-quality.py /tmp/isle-m6-frozen-comparison.json
```

Across all six engines and all six datasets in the frozen quality report, recognition counts, policy totals, classifier counts and mismatch audits matched the checked-in results. The new comparator also matched the controlled held-out exact, correct-action and incorrect-proposal counts for all six engines. Timing and RSS were rerun by the retrospective script as environment-dependent measurements. The checked-in benchmark reports remain historical. [Frozen benchmark](../benchmarks/quality-comparison.json) · [Manual rerun](manual-testing.md)

Five Python integration tests passed with temporary synthetic data and controlled subprocesses. They exercised catalog validation, interruption and resume, blind label editing, raw and corrected voice rows, batch reporting, regression export, malformed and timed-out responses, recording failure, cancellation cleanup and absent Whisper models. The installed-app catalog command generated and validated a temporary 96-entry snapshot, which was removed after the check.

The installed CPU helper loaded the existing small model in a loopback-only namespace and handled three requests in a single process. It returned empty text for both silence samples and transcribed a locally synthesized speech fixture as `Set the volume to 50%.` The helper emitted a Vulkan 1.2 diagnostic on stderr but reported CPU readiness and returned normal responses. The fixture was generated with the installed `espeak-ng`, converted with `ffmpeg -ar 16000 -ac 1 -af apad=pad_dur=1 -f s16le`, and removed after verification. This exercised the actual helper and local inference. The live microphone and real human speech remain untested. No independent human examples have been collected or scored.

A test of the local helper with an existing, explicitly selected raw PCM fixture can be repeated without accessing the microphone:

```sh
python3 -c 'import json,sys; print(json.dumps({"audio":sys.argv[1]}))' /absolute/path/to/fixture.pcm |
  unshare -Urn "$HOME/.local/bin/isle-whisper" --model small --language en --cpu
```

## Assisted voice collection

The 50-case assisted voice collection was AI-authored and human-spoken. The first six-engine report was frozen before Milestone 7. The collection informed the compositional design and serves as development and regression data. Use the same catalog snapshot and original transcript fields when rerunning it. Keep the local data and its detailed reports private. [Milestone 7 results](milestone7-results.md)
