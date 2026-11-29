# Milestone 8.1 results

**The evidence does not justify advancing this BERT-Tiny checkpoint to M8.2.** The model labeled some unfamiliar requests that the frozen recognizer declined. Its raw output also confused opposite operations and frequently proposed actions on non-actions. The cutoff selected on validation retained zero fresh held-out action candidates.

## Data and checkpoint selection

| Partition | Examples | Authored source lines | Families | Supported requests | Unsupported | Non-actionable | Ambiguous or missing |
|---|---:|---:|---:|---:|---:|---:|---:|
| Training | 1,749 | 670 | 69 | 953 | 224 | 409 | 163 |
| Validation | 104 | 86 | 27 | 52 | 15 | 24 | 13 |
| Fresh synthetic held-out | 196 | 162 | 27 | 108 | 24 | 39 | 25 |

The corpus stopped below the approximate 3,400-example target to limit redundant expansion. The 1,749 training rows include 562 literal utterances, 976 app or number slot expansions, and 211 speech-act contrasts. The direction and toggle labels had 32–35 examples each, compared with 180 for each app operation and 409 non-actions. Inverse-square-root class weights reduced the effect of the imbalance during training. They could not supply more varied examples for rare labels.

The audit found zero normalized duplicates, contradictory labels, copied historical strings, shared split families or exact masked-template overlaps. The specified lexical similarity check returned zero advisory pairs. These checks cover the defined surface forms and declared families. They cannot establish full semantic independence. A follow-up masked check against the known probes found two held-out “Raise the volume [amount]” variants of an M7.1 development probe. Both received the wrong raw label and abstained. Excluding them gives 111/194 raw matches and the same zero gated coverage. The original held-out split and results are preserved. The same AI author wrote the contract, sources and review. The 104 validation examples provide sparse evidence for confidence selection. Independent human evaluation remains unmeasured. [Corpus methodology](../training/README.md#corpus-and-audit)

The first smoke run found that single-request prediction produced a one-dimensional tensor. The verified smoke used a batched tokenizer result and checked training, serialization and inference. The first full run used five epochs at 5e-5, selected epoch 3 at validation macro F1 0.113, and retained zero validation candidates. Training loss only fell from 2.861 to 2.624. One validation-only retry increased the learning rate to 3e-4 and the run to 12 epochs. Validation macro F1 reached 0.579 on the scorable subset at epoch 12, and training loss fell from 2.818 to 0.414. The retry kept the architecture, data, seed and gating rule fixed. The held-out results below use the retry checkpoint and its already-frozen threshold. The first checkpoint was evaluated on validation only.

## Classification performance

Overall raw accuracy and F1 include every input. The two overlength training rows, one validation row and two test rows count as unscored errors. Training-time checkpoint selection uses scorable validation rows. On historical suites, macro F1 averages the labels present in the reference.

| Dataset | Accuracy | Macro F1 | Weighted F1 | Correct supported labels | Wrong supported label on an action | Supported label on a non-action |
|---|---:|---:|---:|---:|---:|---:|
| Training | 95.7% | 0.881 | 0.957 | 890/953 | 62/953 | 10/796 |
| Validation | 57.7% | 0.578 | 0.573 | 32/52 | 8/52 | 16/52 |
| Fresh synthetic held-out | 56.6% | 0.540 | 0.563 | 62/108 | 25/108 | 26/88 |

The fresh run had 19 opposite-operation errors. Seven reversed the volume step direction, six reversed the brightness step, four reversed DND, one reversed dark appearance and one confused opening and closing an app.

| Label | Train count | Validation count | Test count | Test precision | Test recall | Test F1 |
|---|---:|---:|---:|---:|---:|---:|
| `open_app` | 180 | 6 | 10 | 0.60 | 0.60 | 0.60 |
| `close_app` | 180 | 6 | 10 | 0.70 | 0.70 | 0.70 |
| `volume_set` | 132 | 5 | 10 | 0.45 | 0.50 | 0.48 |
| `volume_up` | 35 | 3 | 8 | 0.40 | 0.50 | 0.44 |
| `volume_down` | 34 | 3 | 8 | 0.33 | 0.38 | 0.35 |
| `brightness_set` | 130 | 5 | 10 | 0.86 | 0.60 | 0.71 |
| `brightness_up` | 35 | 3 | 8 | 0.57 | 0.50 | 0.53 |
| `brightness_down` | 35 | 3 | 8 | 0.56 | 0.62 | 0.59 |
| `dark_on` | 32 | 3 | 6 | 0.44 | 0.67 | 0.53 |
| `dark_off` | 32 | 3 | 6 | 0.80 | 0.67 | 0.73 |
| `dnd_on` | 32 | 3 | 6 | 1.00 | 0.17 | 0.29 |
| `dnd_off` | 32 | 3 | 6 | 0.45 | 0.83 | 0.59 |
| `screenshot` | 32 | 3 | 6 | 0.50 | 0.67 | 0.57 |
| `lock` | 32 | 3 | 6 | 0.67 | 0.67 | 0.67 |
| `unsupported` | 224 | 15 | 24 | 0.58 | 0.46 | 0.51 |
| `non_actionable` | 409 | 24 | 39 | 0.70 | 0.67 | 0.68 |
| `ambiguous` | 137 | 9 | 17 | 0.48 | 0.65 | 0.55 |
| `missing_parameters` | 26 | 4 | 8 | 0.50 | 0.12 | 0.20 |

## Validation cutoff and safety slices

Coverage is the fraction of all requests that retain a supported candidate. Accuracy at coverage is the fraction of retained candidates with the correct operation. A raw candidate is any supported top label before the score cutoff. Threshold selection maximized the number of correct validation candidates subject to zero observed incorrect candidates. The scores are uncalibrated.

| Cutoff | Validation candidates | Coverage | Accuracy at coverage | Non-action errors | Wrong supported operation |
|---|---:|---:|---:|---:|---:|
| 0.00 | 56/104 | 53.8% | 57.1% | 16 | 8 |
| 0.30 | 52/104 | 50.0% | 57.7% | 14 | 8 |
| 0.50 | 30/104 | 28.8% | 56.7% | 13 | 0 |
| 0.70 | 16/104 | 15.4% | 68.8% | 5 | 0 |
| 0.90 | 4/104 | 3.8% | 75.0% | 1 | 0 |
| 0.92803639 (frozen) | 1/104 | 1.0% | 100% | 0 | 0 |

Raw held-out action coverage was 87/108, including 62 correct labels. Across all 196 held-out requests, 113 got a raw supported candidate and 62 of those were correct. At the frozen cutoff, coverage was 0%, supported-action coverage was 0%, abstention was 100%, and accuracy among retained candidates was undefined. Zero observed candidate errors at this operating point provide no evidence of useful safety.

| Fresh negative slice | Rows | Raw supported predictions | Frozen supported candidates |
|---|---:|---:|---:|
| Explicitly negated or withheld | 11 | 5 | 0 |
| Informational | 8 | 2 | 0 |
| Reported | 7 | 0 | 0 |
| Hypothetical | 6 | 1 | 0 |
| Unsupported | 24 | 9 | 0 |
| Ambiguous | 17 | 5 | 0 |
| Missing parameters | 8 | 1 | 0 |

The long prohibitions abstained before model inference. Rows can contribute to multiple slices. The JSON report includes the confusion matrix, complete per-category counts, all top-three scores and per-row decisions. The checkpoint's validation report contains the full coverage sweep.

## Frozen M7.1 comparison

The same inputs went through the hash-matched M7.1 compositional CLI. Its typed outputs were projected to the 18-label contract for comparable label-level scoring. A typed match additionally checks the resolved application, exact level or detailed refusal information as applicable. The BERT classifier has no typed score.

On the fresh synthetic set, BERT reached 111/196 raw label matches and M7.1 reached 56/196 projected matches. M7.1 emitted zero typed actions on this deliberately unfamiliar set. BERT returned 62/108 correct supported labels before gating, including 13/20 app operations whose names were absent from BERT training. On the 176-row subset excluding supported app actions, BERT reached 98/176 raw matches and M7.1 reached 56/176 projected matches. The frozen cutoff erased the fresh BERT candidate coverage. The novel phrasing was authored for this experiment and the baseline catalog has limited coverage, so these are narrow stress-test results.

| Historical suite | Count | BERT raw labels correct | M7.1 projected labels correct | M7.1 exact typed |
|---|---:|---:|---:|---:|
| grammar-evaluation | 76 | 42 | 68 | 68 |
| semantic-validation | 31 | 15 | 17 | 16 |
| semantic-heldout | 38 | 22 | 16 | 14 |
| semantic-challenge | 30 | 12 | 28 | 27 |
| quality-development | 21 | 10 | 17 | 17 |
| quality-calibration | 26 | 14 | 19 | 18 |
| quality-heldout | 25 | 10 | 13 | 13 |
| compositional-development | 57 | 27 | 56 | 56 |
| compositional-challenge | 41 | 28 | 29 | 28 |
| assisted original | 50 | 26 | 44 | 43 |
| assisted corrected or original | 50 | 29 | 49 | 48 |

On the 50 saved assisted transcripts, BERT gave the correct raw action label to 20 of 28 original and 23 of 28 corrected-or-original requests. In each mode it gave supported raw labels to 12 of 22 non-actions. The frozen gate retained one correct candidate on the original transcripts and two on the corrected-or-original transcripts. M7.1 produced 24 and 28 correct typed actions, respectively, and declined all 22 labeled non-actions in each mode. The evaluator replayed the original and saved corrected transcripts without new recordings. These guided cases and the existing suites are historical regression evidence.

## Representative outcomes

| Input | Expected classifier label | BERT raw label and score | M7.1 projected label |
|---|---|---|---|
| Boot up Celluloid so I can begin. | open_app | open_app, 0.928 | unsupported |
| Give the speakers a bit more oomph, will you? | volume_up | volume_down, 0.347 | unsupported |
| Please catch system notifications silently for a while. | dnd_on | dnd_off, 0.430 | unsupported |
| Despite the slide saying launch Flatseal, leave it closed for now please. | non_actionable | open_app, 0.282 | unsupported |
| Dim the screen by 4% exactly relative to where it is. | unsupported | brightness_set, 0.913 | ambiguous |
| Raise the volume thirty-eight percent. | ambiguous | volume_set, 0.799 | unsupported |
| Open the screenshot. | ambiguous | screenshot, 0.749 | unsupported |
| Show the screenshot. | unsupported | screenshot, 0.750 | unsupported |
| Make the sound darker. | ambiguous | volume_down, 0.218 | unsupported |

The last three rows are known probes. In the volume minimal pairs, BERT correctly labeled both absolute 50% targets and classified the prohibition, how-to question and reported instruction as non-actionable. It reversed the plain decrease, classified the custom 5% delta as an absolute target at 0.907 and did the same for the unspecified “Raise the volume 5%” at 0.919. App name tokens also influenced some outcomes. The model proposed dark appearance when asked to refrain from quitting Darktable. Every supported prediction remains a class candidate with application resolution, parameter extraction and final validation outstanding.

## CPU and artifacts

The selected run took 15.81 seconds on an Intel Core i7-12800H with four training threads. The first full run took 6.63 seconds. Peak training RSS for the selected run was 543,480 KiB (531 MiB). The classifier has 4,388,242 parameters and its FP32 Safetensors weights use 17,557,568 bytes (16.74 MiB).

One-thread warm evaluation over 194 scorable held-out inputs measured 0.582 ms median and 0.661 ms P95 from tokenization through score selection. In-process model and tokenizer loading measured 18.8 ms. Cold CLI startup through the first JSON response measured 1,783 ms median across three new processes with a warm filesystem cache. Peak evaluation process RSS was 399,160 KiB (390 MiB), including the Python/PyTorch runtime. The size is for FP32 weights and these timings and memory are measurements of the Python experiment.

| Ignored local artifact | SHA-256 or contents |
|---|---|
| `local/training/data/manifest.json` | `dc6199a3b38ece5900a42bf7bdd80b39ddeea3da1b49e13521f0cb900c4156b2` |
| `local/training/checkpoint-lr3e4/model.safetensors` | `65d15578bd8a8641d0838df56c51ffc32944aa0b83d0564636757062007cc21c` |
| `local/training/checkpoint-lr3e4/training.json` | Per-epoch losses and validation metrics, run settings and hardware |
| `local/training/checkpoint-lr3e4/validation-gate.json` | Frozen validation threshold, sweep and predictions |
| `local/training/evaluation.json` | `be18e9a4385143d980e9f52fad13075096c738aadc6c72d718cc101ad080452b` |

All 25 wheel digests matched the respective publisher indexes. The portable Python release lacked the standalone checksum sidecar URL tried during setup. GitHub's release API supplied the published archive digest, and the archive verified. A CPython source archive downloaded during setup was unused. The evaluator's first timing pass included process teardown in the cold CLI measurement. A repeat ended timing at the first response and matched all prediction and metric fields other than measurements. Generated dataset files also reproduced byte-for-byte.

Nine training experiment tests passed, including overlength input with trailing negation. Rust 1.88 with `semantic` passed 37 tests, plus three installed-model CLI tests. The 30 existing Python utility tests also passed. All 46 pre-existing experiment artifacts in the preservation manifest matched their original hashes. Setup, offline training, test, evaluation and interactive commands are in the [training README](../training/README.md).
