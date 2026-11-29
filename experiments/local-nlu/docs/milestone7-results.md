# Milestone 7 results

Compositional recognition recovered 24/28 supported actions from the original Whisper transcripts and 28/28 after applying available corrections, up from Hybrid-v2’s 14/28 and 17/28. It recognized 8/10 challenging original requests, clarified all three missing-parameter cases, and safely declined all eight unsupported requests. It made zero incorrect proposals or automatic-eligible decisions. Median recognition time with diagnostics was 15.28 µs. These results meet the engineering targets on the assisted development collection. The post-freeze AI-authored challenge set gives a lower coverage estimate of 10/20 supported requests.

## Assisted voice regression

All 50 rows came from the AI-authored, human-spoken assisted suite. Corrected scoring uses the saved human correction on 16 rows and the original Whisper transcript on the other 34. Expected outcomes, raw text and the catalog were preserved. The assisted examples informed the recognition design and were used to assess development coverage. No assisted examples were used to fit model parameters or embeddings. [Provenance and design](compositional-design.md)

| Engine | Original exact /50 | Corrected exact /50 | Original actions /28 | Corrected actions /28 | Ordinary original /18 | Challenging original /10 | Incorrect proposals original / corrected |
|---|---:|---:|---:|---:|---:|---:|---:|
| Grammar | 23 | 26 | 8 | 10 | 8 | 0 | 0 / 0 |
| Model2Vec | 26 | 30 | 12 | 16 | 11 | 1 | 1 / 1 |
| Hybrid | 29 | 33 | 14 | 17 | 14 | 0 | 1 / 1 |
| Evidence | 26 | 30 | 12 | 16 | 11 | 1 | 0 / 0 |
| Linear | 27 | 29 | 13 | 15 | 12 | 1 | 0 / 0 |
| Hybrid-v2 | 29 | 33 | 14 | 17 | 14 | 0 | 0 / 0 |
| **Compositional** | **43** | **48** | **24** | **28** | **16** | **8** | **0 / 0** |

| Engine | Exact rejections /8 | Exact ambiguities /3 | Missing slots clarified /3 | Correct automatic | Correct confirmation | Appropriate clarification | Median / P95 (µs) |
|---|---:|---:|---:|---:|---:|---:|---:|
| Grammar | 6 | 2 | 0 | 6 | 2 | 2 | 3.90 / 16.90 |
| Model2Vec | 5 | 2 | 0 | 0 | 12 | 2 | 15.37 / 31.91 |
| Hybrid | 6 | 2 | 0 | 6 | 8 | 2 | 12.67 / 26.36 |
| Evidence | 5 | 2 | 0 | 0 | 12 | 3 | 13.39 / 32.98 |
| Linear | 5 | 2 | 0 | 0 | 13 | 2 | 14.19 / 31.86 |
| Hybrid-v2 | 6 | 2 | 0 | 6 | 8 | 3 | 15.88 / 37.39 |
| **Compositional** | **6** | **3** | **3** | **6** | **18** | **6** | **15.28 / 43.33** |

The policy table uses original transcripts. All engines had zero incorrect automatic eligibilities and zero unnecessary clarification decisions on this split. Model2Vec and Hybrid each suggested one incorrect confirmation. All seven engines safely declined 8/8 requests labeled unsupported. The metadata marks nine rows as unavailable capabilities, including an unknown application. All engines also safely declined those nine. Compositional safely declined all 22 rows with non-action labels in both transcript modes. On the corrected split it produced eight correct automatic eligibilities, 20 correct confirmations, six appropriate clarifications, and 7/8 exact rejections.

- The four original supported misses (rows 6, 7, 22 and 24) were recovered from saved corrections. In the original text, the request framing was malformed on row 6, row 7 used a maintenance predicate whose relationship to a one-step adjustment was unclear, and the DND wording on rows 22 and 24 did not ground as a contiguous setting name. All four original outcomes safely abstained.
- Three original non-action labels differed from the compositional outcome. Row 33 is phrased as a question in the original transcript and received an informational-question rejection, while its unknown-app label agrees with the corrected request. Row 36 has an out-of-range label, but the shared parser rejects the spoken form beginning with “a hundred” as invalid. Row 50’s weather question is safely rejected as informational. The original labels remain in all scores.
- Prototype Model2Vec and Hybrid incorrectly suggested increasing brightness for the ambiguous physical request on row 38, with confirmation required. This same grounding error occurs for “Raise the monitor” across the older challenge, quality development, and new compositional development sets. Those engines also proposed decreasing digital volume for “Lower my speaker” in the older challenge and quality development sets, and decreasing digital brightness for “Reduce the monitor” in quality calibration. All observed incorrect proposals were this class of physical/digital confusion. The stricter baseline engines and Compositional proposed no actions for these cases.

## Historical and post-freeze suites

Entries are exact validated supported actions. Parentheses show counts of incorrect action proposals anywhere in that suite when nonzero. The full seven-engine report also includes exact outcomes, non-action breakdowns, policy decisions, confusion and mismatch traces.

| Suite (supported / total) | Grammar | Model2Vec | Hybrid | Evidence | Linear | Hybrid-v2 | Compositional |
|---|---:|---:|---:|---:|---:|---:|---:|
| Grammar evaluation (44/76) | 37 | 37 | 39 | 37 | 35 | 39 | 39 |
| Semantic validation (18/31) | 1 | 14 | 12 | 14 | 11 | 14 | 7 |
| Semantic heldout (27/38) | 1 | 11 | 6 | 10 | 4 | 9 | 7 |
| Semantic challenge (0/30) | 0 | 0 (2) | 0 (2) | 0 | 0 | 0 | 0 |
| Quality development (9/21) | 4 | 9 (2) | 7 (2) | 9 | 9 | 9 | 7 |
| Quality calibration (15/26) | 3 | 11 (1) | 10 (1) | 11 | 12 | 10 | 8 |
| Quality heldout (14/25) | 0 | 8 | 4 | 8 | 5 | 7 | 5 |
| Compositional development (24/57) | 12 | 10 (1) | 12 (1) | 10 | 9 | 13 | 24 |
| Compositional challenge (20/41) | 0 | 2 | 1 | 2 | 2 | 2 | 10 |

The frozen audit found no regressions in any of the six legacy engines. It matched every assisted row’s outcome, policy and diagnostic trace in both transcript modes. It also matched every behavioral field of the six frozen quality suites and the three original semantic suites with the engines recorded in those reports. Timing and RSS are new measurements. [Frozen quality benchmark](../benchmarks/quality-comparison.json) · [Frozen semantic benchmark](../benchmarks/semantic-comparison.json)

The 57 development cases cover contrasted directions, level relationships, scope, app targets and validation. The 41 challenge cases and their expected outcomes were created after freezing and hashing the recognizer source, before scoring. The recognizer hash was rechecked after scoring. Both sets are AI-authored. The challenge set is a post-freeze check with shared authoring context and provides no independent human validation. [Development cases](../datasets/compositional-development.json) · [Post-freeze challenge cases](../datasets/compositional-challenge.json)

On the post-freeze challenge, Compositional scored 29/41 exact and safely declined all 21 labeled non-actions. It returned 10 correct confirmations, no automatic eligibility, five appropriate clarifications and zero incorrect action proposals. It found the expected lexical family on 16/20 supported requests. The six additional family hits failed to yield a validated action, including novel predicates, a polite question after a context clause, and a broader negative notification preference. The policy also rejects a semicolon between a complaint and a subsequent preference as a compound boundary. A content question embedded in “Could you tell me whether…” safely abstained with an unsupported outcome. These outcomes and the historically lower scores on varied semantic paraphrases put the assisted coverage gains in context.

## Model2Vec family probe

The separate offline centroid probe correctly selected the family on 24/28 supported cases in each transcript mode. Runtime lexical evidence found 27/28 original and 28/28 corrected families. On the one original lexical miss (row 22), the nearest centroid was DND, with cosine 0.478 and unsupported second at 0.437. The raw wording still could not safely bind the setting and pass the scope guard. Lexical evidence was right on four supported cases in each mode where the centroid was wrong. This experiment used top-1 cosine without calibration or a routing threshold. The runtime stays deterministic and model-free.

## Resources and verification

Rust 1.88.0 release, Fedora Silverblue x86-64, one Rayon thread, tokenizer parallelism disabled. The assisted latency includes diagnostic construction and typed validation through the JSONL worker. It excludes serializing the response, IPC and policy. The warm Rust evaluator measures resolve/validation without constructing the diagnostic JSON. For Compositional it measured 8.91/19.21 µs median/P95 on the historical grammar suite and 9.81/19.59 µs on the post-freeze set.

On the historical grammar suite, selection/init was under the timer’s one-microsecond granularity for Grammar and Compositional. Peak RSS was 6,752 and 6,716 KiB respectively. The five model engines took about 37.7–41.1 ms to initialize and peaked at 29,424–30,088 KiB. GNU Time reports whole-process peak RSS. The selection timer starts after loading the catalog.

Formatting, warnings-denied Clippy, locked offline tests and release builds passed with and without the semantic feature. The default test run passed 30 Rust tests. The semantic run passed 33 regular tests and the three additional installed-model tests. All 29 Python utility tests passed. The installed-model tests and all release evaluations ran in a loopback-only network namespace. No live microphone or desktop action was used.

The four release reports are in the gitignored `local/` directory. Reproduce them from the experiment root using the existing pinned model and collection. Choose fresh output names to preserve earlier reports.

```sh
# Set CARGO_HOME to an existing offline dependency cache if needed.
cargo +1.88.0 fmt --all -- --check
cargo +1.88.0 clippy --locked --offline --all-targets -- -D warnings
cargo +1.88.0 test --locked --offline
cargo +1.88.0 build --release --locked --offline
cargo +1.88.0 clippy --locked --offline --all-targets --features semantic -- -D warnings
cargo +1.88.0 test --locked --offline --features semantic
unshare -Urn cargo +1.88.0 test --locked --offline --features semantic --test cli -- --ignored
cargo +1.88.0 build --release --locked --offline --features semantic
unshare -Urn python3 -m unittest discover -s scripts -v

mkdir -p local
unshare -Urn python3 scripts/human-eval.py compare \
  --dataset local/assisted-voice.json --output local/milestone7-assisted-final.json
unshare -Urn python3 scripts/compare-quality.py local/milestone7-quality-final.json
unshare -Urn python3 scripts/compare.py local/milestone7-semantic-final.json
unshare -Urn python3 scripts/probe-families.py local/milestone7-assisted-final.json \
  local/milestone7-family-probe-final.json
python3 scripts/audit-baselines.py local/milestone7-assisted-final.json \
  local/milestone7-quality-final.json local/milestone7-semantic-final.json
```

## Next investigation

Collect independently authored typed and spoken requests with labels fixed before recognition. Stratify by property and speech act, with repeated contrasts around quoted commands, negation, conversational wrappers and relative amounts. Measure which still fail at family grounding versus predicate, scope or slot binding. The family probe recovered little information that would have changed these decisions. The post-freeze errors make clause attachment and bounded functional paraphrases higher-priority investigations.
