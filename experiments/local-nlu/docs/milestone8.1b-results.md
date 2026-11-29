# Milestone 8.1b results

**Stop BERT-Tiny optimization and use this corpus for a controlled MiniLM comparison.** More varied training improved paired recognition substantially. The chosen BERT-Tiny checkpoint still missed the accuracy, macro F1, false-supported and gated-coverage targets. Its gate admitted incorrect operations on known regressions.

## Corpus and training

| Split | Utterances | Authored source lines | Declared families |
|---|---:|---:|---:|
| Train | 2,705 | 1,449 | 101 |
| Validation | 230 | 159 | 21 |
| Fresh synthetic test | 360 | 264 | 24 |

Training contains 1,505 supported requests, 384 unsupported, 453 non-actionable, 243 ambiguous and 120 missing-parameter requests. Each supported label has 100–118 examples. There are 1,814 new aligned semantic variants, 329 new literal utterances and 562 literal utterances reused from M8.1 training. The 2,705 examples fall below the 3,000–4,000 target. The corpus meets the requested per-label ranges without app-name or number generators or generic speech-act wrappers.

All splits passed the duplicate, contradictory-label and cross-split family and template checks. The lexical advisory check found no high-overlap cross-split pairs at its configured threshold. The only known historical masked echo was the generic training pattern “Open [app].” The fresh test had no known masked echoes or exact matches to the original M8.1 training data. The training labels and all variants within a contrast were reviewed against the existing contract. Contrast siblings share wording by design. The audit does not measure full semantic diversity. The source files, full distributions and hashes are available with the reproduction instructions. [Corpus methodology](../training/corpus8.1b/README.md) · [Dataset manifest](../local/training/milestone8.1b/data-v1/manifest.json)

Both runs began from the original Google pretrained BERT-Tiny weights. A one-epoch smoke run passed. The primary run used M8.1's 3e-4 learning rate, batch size 32, 64 token limit and seed 81, with the same optimizer, weighting and schedule. It selected epoch 11 by validation macro F1. Validation loss still improved at epoch 12, so one corrective run extended the schedule to 20 epochs. The corrective checkpoint improved best scorable validation macro F1 from 0.766 to 0.781 and reduced zero-error validation coverage from 19/146 to 6/146. Selection prioritized correct candidates at zero validation errors. The primary checkpoint and its cutoff of **0.8463438153** were frozen before either paired evaluation on the fresh test. The corrective model was assessed on validation only.

| Run | Selected epoch | Training loss at selected epoch | Validation loss | Duration | Peak training RSS |
|---|---:|---:|---:|---:|---:|
| Primary | 11 | 0.374 | 0.832 | 27.73 s | 569,700 KiB |
| Corrective | 16 | 0.110 | 0.844 | 47.18 s | 563,324 KiB |

Selected-checkpoint training accuracy was 95.8%. Validation and fresh test accuracy were 76.1% and 72.8%. The gap persists despite the broader corpus. These AI-authored data do not isolate model capacity from author style, contrast construction or annotation quality. Independent human evaluation remains outstanding. [Training curves and settings](../local/training/milestone8.1b/checkpoint/training.json) · [Validation-only selection](../local/training/milestone8.1b/selection.json)

## Paired results and decision targets

Each column uses the same utterances across the two checkpoints. Supported precision counts exact operation matches among raw supported predictions. Supported recall counts exact operation matches among supported references. Overall metrics count unscorable inputs as misses. The directional denominator includes app open/close, scalar step directions, theme and DND.

| Fresh synthetic test metric | M8.1 | M8.1b | M8.1b target |
|---|---:|---:|---:|
| Accuracy | 199/360 (55.3%) | 262/360 (72.8%) | ≥80% |
| Macro F1 | 0.548 | 0.717 | ≥0.80 |
| Weighted F1 | 0.550 | 0.726 | |
| Raw supported precision | 109/194 (56.2%) | 138/190 (72.6%) | |
| Raw supported recall | 109/200 (54.5%) | 138/200 (69.0%) | |
| Supported label on a non-action | 42/160 (26.3%) | 24/160 (15.0%) | <5% |
| Wrong supported operation on an action | 43/200 (21.5%) | 28/200 (14.0%) | |
| Opposite-operation errors | 31/144 (21.5%) | 26/144 (18.1%) | Substantial reduction |
| Correct gated supported coverage | 0/200 (0%) | 22/200 (11.0%) | ≥60% |
| Incorrect gated supported candidates | 1/1 | 0/22 | 0 observed |
| Warm CPU inference median | 0.642 ms | 0.642 ms | <2 ms |

M8.1b corrected 89 rows that M8.1 missed and missed 26 rows that M8.1 got right. Its remaining opposite-operation errors include nine DND reversals, eight brightness reversals, five volume reversals, three theme reversals and one app reversal. On the fresh set it proposed 22 candidates and abstained on 338/360 (93.9%). Its 24 raw supported labels on non-actions included 11 ambiguous, seven non-actionable and six unsupported requests. Four of 12 informational requests got supported top labels. All 14 negated or withheld requests, including two overlength inputs, abstained before or at the gate. The JSON reports contain the full confusion matrices, per-label precision, recall and F1, and typed legacy outcomes where available. [Paired report](../local/training/milestone8.1b/paired-comparison.json) · [M8.1 rows and metrics](../local/training/milestone8.1b/evaluation-original.json) · [M8.1b rows and metrics](../local/training/milestone8.1b/evaluation-selected.json)

### Confidence and coverage

The cutoff was chosen by maximizing correct supported candidates at zero observed false supported or wrong supported predictions on validation. The scores are uncalibrated. These rows describe validation only.

| M8.1b cutoff | Candidates / 230 | Coverage | Incorrect / candidates |
|---|---:|---:|---:|
| 0.00 | 146 | 63.5% | 35/146 (24.0%) |
| 0.50 | 106 | 46.1% | 16/106 (15.1%) |
| 0.70 | 54 | 23.5% | 5/54 (9.3%) |
| 0.80 | 32 | 13.9% | 2/32 (6.3%) |
| 0.8463438153 | 19 | 8.3% | 0/19 |
| 0.90 | 3 | 1.3% | 0/3 |

On the fresh set, 42/138 correct candidates for M8.1b scored at least 0.8, compared with 2/52 incorrect candidates. At the same score, M8.1 yielded 16/109 correct and 9/85 incorrect candidates. The score distributions separated better with the new data, but high scores still overlapped. Zero errors among 22 fresh candidates says little about rarer failures, and errors appeared on the frozen regressions. [Validation curve](../local/training/milestone8.1b/checkpoint/validation-gate.json)

## Frozen regressions and M7.1

On the original M8.1 held-out set, M8.1b improved raw accuracy from 111/196 to 145/196 and macro F1 from 0.540 to 0.730. Raw false supported predictions fell from 26/88 to 11/88. It classified 13 of the 19 original opposite-operation failures correctly, reversed five again, and declined one. Total opposite errors on the original set moved from 19 to 17. The frozen gate retained eight correct and two incorrect candidates on that set.

| Regression suite | M8.1 raw correct | M8.1b raw correct | M8.1b gated correct / incorrect | M7.1 projected correct | M7.1 exact typed |
|---|---:|---:|---:|---:|---:|
| Original M8.1 test | 111/196 | 145/196 | 8 / 2 | 56/196 | |
| Known minimal pairs and M7.1 probes | 7/13 | 10/13 | 1 / 2 | 10/13 | |
| Additional M7.1 scope probes | 5/9 | 8/9 | 0 / 0 | 9/9 | |
| Assisted original | 26/50 | 38/50 | 6 / 0 | 44/50 | 43/50 |
| Assisted corrected or original | 29/50 | 39/50 | 6 / 0 | 49/50 | 48/50 |
| grammar-evaluation | 42/76 | 49/76 | 6 / 0 | 68/76 | 68/76 |
| semantic-validation | 15/31 | 18/31 | 1 / 1 | 17/31 | 16/31 |
| semantic-heldout | 22/38 | 28/38 | 3 / 0 | 16/38 | 14/38 |
| semantic-challenge | 12/30 | 13/30 | 0 / 0 | 28/30 | 27/30 |
| quality-development | 10/21 | 14/21 | 1 / 0 | 17/21 | 17/21 |
| quality-calibration | 14/26 | 16/26 | 3 / 0 | 19/26 | 18/26 |
| quality-heldout | 10/25 | 12/25 | 2 / 1 | 13/25 | 13/25 |
| compositional-development | 27/57 | 34/57 | 2 / 0 | 56/57 | 56/57 |
| compositional-challenge | 28/41 | 30/41 | 5 / 1 | 29/41 | 28/41 |

M7.1 produced zero typed action results on the fresh synthetic set and projected 95/360 labels correctly. On the 328-row subset excluding supported app actions, M7.1 projected 95 correctly, M8.1 labeled 188 correctly, and M8.1b labeled 244 correctly. This synthetic corpus favors novel wording and includes reserved app names outside the frozen catalog. The shared text comparison projects M7.1 typed results to the existing class labels. BERT cannot resolve app identities, check a level, validate a parameter or authorize execution. Exact typed scores are available only for historical examples with typed references.

On the original assisted transcripts, M8.1b found 25/28 correct raw action labels and proposed supported raw labels on 5/22 non-actions. M7.1 produced 24/28 correct typed actions and declined all 22 non-actions. The tests used saved transcripts and corrections. [M7.1 review and mapping context](milestone7.1-review.md)

- M8.1b recovered “Call forth the desktop picture tool so I can pick a rectangle on-screen myself” as a screenshot-interface candidate at 0.898. M8.1 missed it.
- On a fresh M8.1b input, “Would you raise the screen illumination seventy-nine percent?” is ambiguous. M8.1 proposed an absolute brightness setting through its gate at 0.931. M8.1b abstained.
- The M8.1b gate still called “Open the screenshot” and “Show the screenshot” supported capture-interface actions at 0.905 and 0.880. The requests could refer to an app or an existing image. It also gated a dark-operation reversal and a hypothetical lock on the original M8.1 test.
- “Put brightness at 999%” and “Add five percent to my screen brightness” passed the M8.1b gate as absolute settings on historical suites. Both are outside the action contract.

## Runtime and preservation

Both checkpoints contain 17,557,568 bytes of FP32 weights. On an Intel Core i7-12800H with one inference thread, M8.1b took **0.642 ms median** and **0.716 ms P95** across 358 scorable fresh inputs. M8.1 took 0.642 ms median and 0.724 ms P95 in the same procedure. M8.1b peak evaluation-process RSS was 412,524 KiB and median cold CLI startup was 1.94 s. These are Python measurements.

The four corpus JSON files reproduced byte-for-byte. The 13 training tests, 30 existing Python utility tests, 37 Rust 1.88 semantic tests and three separately enabled installed-model CLI tests passed. The interactive offline CLI was exercised with three inputs. All 115 hashed pre-existing artifacts, including original checkpoints, reports, datasets, transcripts, model weights and the frozen release binary, matched their original checksums. All work stayed in the local NLU experiment.

| Artifact | SHA-256 |
|---|---|
| Fresh test | `8f70cc8e340d639e4947c77670fd5765e13345039812fa795ce31c3961001556` |
| Corpus manifest | `ca1daea314b8dfe0a74b27ef69ac6d0f02815d2687ce3ba596dc7e01663edcb4` |
| Selected checkpoint | `fbacfba9848fa59f7b6594538195cea89c8bdb5cc89b0a89a6b15c5d50ce888b` |
| Paired comparison | `5dc1b8e8656e88d93c06ee2c1b5d5d549364a86841f3ec0c167557ac41dffb48` |

Use the fixed M8.1b splits, label contract and validation-only gate for a later controlled MiniLM comparison. The now-inspected synthetic test can serve as a frozen paired benchmark. Independent human utterances remain necessary to establish generalization. [Offline reproduction and interactive command](../training/corpus8.1b/README.md#offline-commands)
