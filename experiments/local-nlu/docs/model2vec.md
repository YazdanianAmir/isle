# Milestone 4 · local semantic recognition

The optional Model2Vec engine improved coverage on fresh written requests. It also produced two incorrect acceptances on the challenge set. The observed improvement supports further dry-run experiments. For desktop execution, retain the grammar baseline while evaluating a stricter semantic directive check on independently written requests.

## Model and runtime

Model2Vec reduces a text to a pooled vector of static token embeddings. Potion models distill token representations from a larger model, with no transformer inference at request time. Pooling makes inference cheap and loses word-order information, so commands with opposite meanings can have similar vectors. Available English base checkpoints checked for this experiment are listed by the size of their actual `model.safetensors` files. [Model2Vec](https://github.com/MinishLab/model2vec) · [Potion 2M](https://huggingface.co/minishlab/potion-base-2M) · [Potion 4M](https://huggingface.co/minishlab/potion-base-4M) · [Potion 8M](https://huggingface.co/minishlab/potion-base-8M) · [Potion 32M](https://huggingface.co/minishlab/potion-base-32M)

| Checkpoint | Weights in bytes |
|---|---:|
| Potion base 2M | 7,559,256 |
| Potion base 4M | 15,118,424 |
| Potion base 8M | 30,236,760 |
| Potion base 32M | 129,210,456 |

Potion base 2M is the smallest of the four. It has 64-dimensional FP32 embeddings, with no quantization in this experiment. The MIT model is pinned to `389b9f64be5aa4ae7a6bc6fe95ef20ce485ae5da`. Including the tokenizer and config, the installed model payload is 8,243,122 bytes (7.86 MiB). [Pinned model revision](https://huggingface.co/minishlab/potion-base-2M/tree/389b9f64be5aa4ae7a6bc6fe95ef20ce485ae5da)

| Local file | SHA-256 |
|---|---|
| `config.json` | `b2a89173391ca774c2d7323090a993a9a1553faa5b40eb37bb7cec6685fbea47` |
| `tokenizer.json` | `e67e803f624fb4d67dea1c730d06e1067e1b14d830e2c2202569e3ef0f70bb50` |
| `model.safetensors` | `f95ffde02ad06f63ae38eb9d400038cd5ccaf8411ec3cb650c6025113f96cbb8` |

The experiment pins `model2vec-rs` 0.5.1. The published crate declares Rust 1.88 and carries an MIT license file. The `semantic` feature disables the crate's defaults (`hf-hub` and `onig`), enables `local-only` and `fancy-regex`, and adds `sha2` 0.10 for artifact integrity. The application verifies and passes the same bytes to `StaticModel::from_bytes`, then uses `encode_single` with L2 normalization. The crate also offers `from_pretrained` for local directories. The bytes API allows the application to pin all inputs before parsing. The active Linux feature graph has no Hub or HTTP client. [Published crate source](https://docs.rs/crate/model2vec-rs/0.5.1/source/Cargo.toml.orig) · [Rust API](https://docs.rs/model2vec-rs/0.5.1/model2vec_rs/model/struct.StaticModel.html) · [Upstream repository](https://github.com/MinishLab/model2vec-rs)

Cargo metadata for x86-64 Linux resolved 93 dependency packages with `semantic`, compared with 11 for the default build. Larger components include Tokenizers 0.21.4, Safetensors 0.5.3, Rayon, regex, and the tokenizer's `esaxx-rs` native C++ build. Both builds succeeded on Fedora Silverblue with the existing user-local Rust toolchain and C++ compiler. Runtime memory figures below come from the actual benchmark with this model. The MIT model and runtime are compatible with GPL-3.0-or-later. The resolved Linux metadata exposes allowlisted license options or an MIT license file. Some crates use legacy license expressions and `cargo deny` was unavailable, so the production policy and advisory gate still needs verification before integration. [Isle dependency policy](../../../deny.toml) · [Experiment lockfile](../Cargo.lock)

OpenVoiceOS provides an architectural reference for using registered utterances and Model2Vec classifiers alongside deterministic intent handling. Its Apache-2.0 project is separate. This experiment uses original examples and a small Rust implementation. [OpenVoiceOS Model2Vec pipeline](https://github.com/OpenVoiceOS/ovos-m2v-pipeline)

## Grounding and calibration

The semantic recognizer checks up to 512 bytes and 32 whitespace-delimited words. It finds exact catalog spans and parseable numeric spans in the request. It retains borrowed slices of the original input for validation, including app punctuation and casing. Masking replaces these spans with `application` and `level` for embeddings, while the original spelling, alias or desktop ID goes to the shared resolver. Multiple detected slots cause abstention. Numeric evidence requires an explicit target such as “to fifty-five percent” or “at fifty-five percent”. Relative adjustments have no numeric slot and use the existing one-step intention.

The classifier ranks 14 distinct action labels and one unsupported label using cosine similarity. The evidence check independently requires an eligible directive, compatible domain and polarity, and the slots needed by that action. If the top class lacks evidence, the engine declines. Shared validation then checks catalog identity, running state, numeric bounds and request guards. The guards can reject benign phrases with command-like words. The semantic app lookup protects exact app spans that the grammar may fail to bind. Hybrid preserves grammar outcomes other than `unsupported`, so it also preserves those early rejections. [Semantic implementation](../src/semantic.rs) · [Shared validation](../src/validation.rs)

The training set has 56 action examples and eight unsupported examples. Nearest-example scoring takes the best score within each label. Centroid scoring averages each label's examples and normalizes the result. Calibration swept these two strategies with and without masking, six score floors and five margin cutoffs. Selection prioritized fewer incorrect acceptances, then correctly recognized actions, then larger margin and score floors. Exact ties already cause abstention. The selected centroid used masking, a minimum cosine of 0.50 and no positive margin cutoff.

| Best validation configuration per mode | Correct actions / 18 | Incorrect acceptances / 31 |
|---|---:|---:|
| Nearest with masking | 13 | 0 |
| Nearest without masking | 13 | 0 |
| Centroid with masking | 14 | 0 |
| Centroid without masking | 14 | 0 |

Masking allowed a higher score floor at the same observed centroid coverage. Its main practical benefit here is reducing direct dependence on names and numbers. At a score floor of 0.50, margin cutoffs of 0.02, 0.05 and 0.10 reduced masked-centroid coverage to 12, 11 and 10 of 18, respectively. All had zero validation false accepts, so this validation set provides no evidence that adding a margin would prevent the challenge failures. A trained classifier was left for a future comparison. [Training examples](../datasets/semantic-training.json) · [Validation split](../datasets/semantic-validation.json) · [Full calibration grid](../benchmarks/semantic-calibration.json) · [Frozen configuration](../datasets/semantic-config.json)

Examples were authored with Codex as written text. The held-out and challenge requests were written after freezing the configuration, and the baseline implementation and 76-example snapshot were retained. These are small, deliberately constructed sets with overlapping desktop vocabulary and no independent authors or real Whisper transcriptions. The 38 fresh requests emphasize paraphrases that stretch grammar coverage. The 30 challenge examples are all non-action labels. The historical benchmark is a known comparison snapshot. [Historical benchmark](../datasets/grammar-evaluation.json) · [Fresh requests](../datasets/semantic-heldout.json) · [Challenge requests](../datasets/semantic-challenge.json)

## Comparative results

Each row counts exact outcomes, including rejection reason and parameters when present. Incorrect acceptance counts all wrongly accepted actions. False acceptance counts the subset where the expected outcome was a non-action. Incorrect rejection counts expected actions receiving a non-action outcome. Rejecting an unsupported request allows any non-action outcome. Per-intent, per-category and individual mismatches are in the JSON report. [Complete measured results](../benchmarks/semantic-comparison.json)

| Set | Engine | Exact | Correct actions | Incorrect accepts | False accepts | Incorrect rejects | Unsupported rejected |
|---|---|---:|---:|---:|---:|---:|---:|
| Historical | Grammar | 67/76 | 37/44 | 0 | 0 | 7 | 12/12 |
| Historical | Model2Vec | 62/76 | 37/44 | 0 | 0 | 7 | 12/12 |
| Historical | Hybrid | 69/76 | 39/44 | 0 | 0 | 5 | 12/12 |
| Fresh | Grammar | 10/38 | 1/27 | 0 | 0 | 26 | 8/8 |
| Fresh | Model2Vec | 22/38 | 11/27 | 0 | 0 | 16 | 8/8 |
| Fresh | Hybrid | 15/38 | 6/27 | 0 | 0 | 21 | 8/8 |
| Challenge | Grammar | 29/30 | — | 0 | 0 | 0 | 20/20 |
| Challenge | Model2Vec | 26/30 | — | 2 | 2 | 0 | 18/20 |
| Challenge | Hybrid | 27/30 | — | 2 | 2 | 0 | 18/20 |

No opposite-intent acceptances were observed. Both semantic modes recognized “Could you boost my speaker playback?” as a volume increase and “Can you put my audio at fifty-five percent?” as an absolute volume setting. Standalone Model2Vec resolved “Run Why Not Studio now” to `org.example.WhyNot.desktop` using the supplied catalog. The hybrid preserved the grammar's negation rejection for that wording. Both semantic modes declined indirect commands such as “Give me a little more volume”. Some supported phrases also differed in whether they produced `unsupported` or a specific rejection.

Both semantic configurations misread “Raise the monitor” as increasing brightness and “Lower my speaker” as decreasing volume. The independent evidence filter accepted verbs and nouns that can also describe moving a physical object. An unsupported grammar result therefore does not establish eligibility for fallback. Static scores also cannot fill missing targets or resolve unstated intent. The frozen evaluation retains these failures. Further experiments should tighten positive evidence for the property being adjusted, then use fresh validation and independently written test pairs for physical versus digital requests, opposite commands and ambiguous catalog names.

## Runtime measurements

The comparison used the same semantic-enabled release binary for all engines, Rust 1.88.0, Fedora Silverblue 45 x86-64, Intel Core i7-12800H, and 31.0 GiB total RAM. Tokenizer parallelism was disabled and Rayon was capped at one thread. The table uses the 76-example benchmark, with 1,520 warm calls after scoring. Initialization includes file reads, checksum verification, tokenizer and weights loading, and prototype preparation. Fresh-process wall time covers initialization and the single input “Please boost speaker volume” with warm filesystem caches. GNU Time measures RSS and CPU for the CLI process. CPU is rounded to 0.01 s, so grammar was below its reporting resolution on this run. Warm timing includes shared validation and excludes process startup and writing JSON to stdout. [Environment and all process measurements](../benchmarks/semantic-comparison.json)

| Engine | Initialization | Fresh process | Warm median / P95 | Eval peak RSS | Eval CPU user + system |
|---|---:|---:|---:|---:|---:|
| Grammar | < 1 µs | 2.52 ms | 3.318 / 11.024 µs | 6.57 MiB | < 0.01 s |
| Model2Vec | 40.54 ms | 45.56 ms | 9.125 / 24.156 µs | 28.86 MiB | 0.05 s |
| Hybrid | 37.96 ms | 40.79 ms | 7.552 / 19.554 µs | 28.39 MiB | 0.04 s |

The release CLI was 1,021,968 bytes in the default build and 6,740,832 bytes with `semantic`. The optional model payload is in addition to the binary. These files and the process RSS measure different costs. The available coverage gain does not yet justify shipping the additional footprint for automatic desktop actions, given the two challenge false accepts. The costs are small enough to continue evaluating a local prototype.

## Verification

Rust 1.88 formatting, Clippy with warnings denied, offline tests and release builds passed for the default and semantic configurations. The 20 default tests and 22 model-independent semantic-feature tests passed. The installed-model regression also passed under `unshare -Urn` with only `lo` visible in `/proc/net/dev`. The release semantic and hybrid CLI both recognized a semantic-only request in that namespace. Missing or corrupt inputs failed explicitly and emitted no recognition result. See the [README](../README.md#verify-and-reproduce-the-semantic-comparison) for commands.
