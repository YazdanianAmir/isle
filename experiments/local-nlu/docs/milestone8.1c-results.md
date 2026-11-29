# Milestone 8.1c results

**Stop here and defer M8.2 quantization.** MiniLM cleared the accuracy, macro F1 and latency targets. Its false supported rate and gated coverage missed the targets, and the validation gate still admitted incorrect candidates on the frozen benchmark and historical regressions. Independent human evaluation remains a later milestone.

## Paired benchmark

Each model saw the same 360 utterances and used its own frozen validation gate. Raw supported precision divides correct operation labels by all raw supported predictions. Raw supported recall and correct gated coverage divide correct operation labels by the 200 supported reference requests. Overall metrics count the two overlength requests as misses.

| Frozen benchmark metric | BERT-Tiny M8.1 | BERT-Tiny M8.1b | MiniLM | Target |
|---|---:|---:|---:|---:|
| Accuracy | 199/360 (55.3%) | 262/360 (72.8%) | 305/360 (84.7%) | ≥80% |
| Macro F1 | 0.548 | 0.717 | 0.828 | ≥0.80 |
| Weighted F1 | 0.550 | 0.726 | 0.841 | |
| Raw supported precision | 109/194 (56.2%) | 138/190 (72.6%) | 166/200 (83.0%) | |
| Raw supported recall | 109/200 (54.5%) | 138/200 (69.0%) | 166/200 (83.0%) | |
| Raw supported labels on non-actions | 42/160 (26.3%) | 24/160 (15.0%) | 13/160 (8.1%) | <5% |
| Raw wrong supported operation | 43/200 (21.5%) | 28/200 (14.0%) | 21/200 (10.5%) | |
| Opposite-operation errors | 31/144 (21.5%) | 26/144 (18.1%) | 20/144 (13.9%) | Substantial reduction |
| Correct gated supported coverage | 0/200 (0%) | 22/200 (11.0%) | 30/200 (15.0%) | ≥60% |
| Incorrect gated candidates | 1/1 | 0/22 | 3/33 (9.1%) | 0 observed across suites |
| Warm CPU inference median | 0.618 ms | 0.623 ms | 6.005 ms | <20 ms |

MiniLM fixed 64 of the 98 M8.1b misses and missed 21 of the 262 M8.1b successes. Against M8.1, it fixed 125 of 161 misses and missed 19 of 199 successes. Relative to M8.1b, MiniLM reduced app, volume and brightness reversals from 14 to 2. Theme reversals increased from 3 to 5, and DND reversals increased from 9 to 14. MiniLM had 13/27 precision and 13/14 recall on `dnd_on`, and 1/2 precision and 1/14 recall on `dnd_off`. The overall opposite-operation reduction was six errors, or 23%, with regressions on both toggle families.

The evaluation JSON contains per-label precision, recall, F1 and support, full confusion matrices including the unscored column, runtime measurements and row predictions for each suite. The two paired JSON files record matched counts and coverage for both baselines. The inherited JSON key `fresh_synthetic_test` refers to the frozen paired benchmark. [MiniLM evaluation](../local/training/milestone8.1c/evaluation-minilm.json) · [M8.1 evaluation](../local/training/milestone8.1c/evaluation-m8.1.json) · [M8.1b evaluation](../local/training/milestone8.1c/evaluation-m8.1b.json) · [Pair against M8.1](../local/training/milestone8.1c/paired-m8.1.json) · [Pair against M8.1b](../local/training/milestone8.1c/paired-m8.1b.json)

### Confidence and coverage

These operating points describe only the 230 validation rows. The exact frozen value is stored in `gate.json`.

| MiniLM score cutoff | Candidates / 230 | Correct / 146 supported | Incorrect / candidates |
|---|---:|---:|---:|
| 0.00 | 152/230 (66.1%) | 130/146 (89.0%) | 22/152 |
| 0.50 | 122/230 (53.0%) | 113/146 (77.4%) | 9/122 |
| 0.70 | 109/230 (47.4%) | 103/146 (70.5%) | 6/109 |
| 0.80 | 59/230 (25.7%) | 56/146 (38.4%) | 3/59 |
| **0.8568548560** | **27/230 (11.7%)** | **27/146 (18.5%)** | **0/27** |
| 0.90 | 0/230 (0%) | 0/146 (0%) | 0/0 |

On the paired benchmark, scores of at least 0.8 included 69/166 correct raw supported labels and 6/34 incorrect raw supported labels. All three errors at the frozen cutoff were proposals on non-actions. No opposite operation passed that gate on the paired benchmark. [Validation sweep](../local/training/milestone8.1c/checkpoint/validation-gate.json)

## Historical recognition and safety

| Suite | M8.1 raw correct | M8.1b raw correct | MiniLM raw correct | MiniLM gated correct / supported | MiniLM gated incorrect / accepted |
|---|---:|---:|---:|---:|---:|
| Original M8.1 test | 111/196 | 145/196 | 174/196 | 11/108 | 0/11 |
| Original M8.1 opposite failures | 0/19 | 13/19 | 18/19 | 1/19 | 0/1 |
| Known minimal pairs and M7.1 probes | 7/13 | 10/13 | 11/13 | 1/5 | 1/2 |
| Additional M7.1 scope probes | 5/9 | 8/9 | 8/9 | 0/4 | 0/0 |
| Assisted original | 26/50 | 38/50 | 39/50 | 4/28 | 0/4 |
| Assisted corrected or original | 29/50 | 39/50 | 39/50 | 4/28 | 0/4 |
| grammar-evaluation | 42/76 | 49/76 | 58/76 | 14/44 | 0/14 |
| semantic-validation | 15/31 | 18/31 | 20/31 | 2/18 | 1/3 |
| semantic-heldout | 22/38 | 28/38 | 32/38 | 5/27 | 0/5 |
| semantic-challenge | 12/30 | 13/30 | 14/30 | 0/0 | 2/2 |
| quality-development | 10/21 | 14/21 | 14/21 | 1/9 | 0/1 |
| quality-calibration | 14/26 | 16/26 | 19/26 | 3/15 | 0/3 |
| quality-heldout | 10/25 | 12/25 | 17/25 | 2/14 | 0/2 |
| compositional-development | 27/57 | 34/57 | 39/57 | 2/24 | 1/3 |
| compositional-challenge | 28/41 | 30/41 | 31/41 | 4/20 | 0/4 |

Across 1,023 benchmark and regression suite rows, MiniLM admitted 8 incorrect candidates among 91, compared with 7/73 for M8.1b and 1/5 for M8.1. These totals include both assisted variants and omit the filtered no-app and original-opposite subsets to avoid counting those rows again. On the original M8.1 test, MiniLM reduced reversals to 7/76, from 17/76 for M8.1b and 19/76 for M8.1. Its gated coverage fell from M8.1b's 6/28 to 4/28 on each assisted variant and from 5/20 to 4/20 on compositional-challenge.

- **Speech acts.** All 46 benchmark rows tagged negated, reported, hypothetical or informational abstained, including two overlength inputs. MiniLM classified 42/46 correctly. It also correctly declined all three corresponding utterances in the known volume minimal pairs.
- **Amounts and properties.** MiniLM classified 61/62 absolute-tagged and 52/56 relative-tagged benchmark rows correctly. It proposed four correct candidates in the absolute group and zero in the relative group. It distinguished “Raise the volume to 5%” from “Raise the volume by 5%” in the M7.1 probes. “Put brightness at 999%” and “Add five percent to my screen brightness” still drew raw absolute-setting labels, although both fell below MiniLM's gate after passing M8.1b's. “Let me select a different user at the lock screen” passed as a lock candidate.
- **Compounds and alternatives.** Only 2/10 compound rows were correctly classified, and two passed as screenshot or lock candidates. “Bring Amberol up and put the desktop behind its screen lock” scored 0.889 for `lock`. MiniLM classified 9/10 alternatives correctly and abstained on all 10.
- **Screenshots.** MiniLM correctly retained “Open the screenshot interface” and withheld “Open the screenshot.” “Show the screenshot,” “Show my screenshot collection,” and “Show screenshot permissions” still passed as capture-interface candidates in the regressions.
- **Application names and grounding.** MiniLM corrected M8.1b's open/close reversal on “I only mean Zettlr itself. Start the whole program, please.” Two historical proposals, “Start Moonlight Surveyor” and “Open Firefoxx,” scored as errors under the frozen catalog's unsupported references. The classifier lacks catalog grounding and typed parameters. For comparison, M7.1's exact typed assisted scores were 43/50 original and 48/50 corrected. These are separate from the classifier's label scores.

## CPU resources and verification

Measurements used the same Intel Core i7-12800H and one CPU inference thread with the inherited timing procedure. The warm rows include tokenization and scoring for 358 scorable inputs. Cold startup measures three fresh CLI processes through the first JSON response, including the checkpoint checksum and model load. Model load time covers tokenizer and classifier initialization. RSS measures the entire Python process.

| Measurement | M8.1 replay | M8.1b replay | MiniLM |
|---|---:|---:|---:|
| Warm median / P95 | 0.618 / 0.693 ms | 0.623 / 0.687 ms | 6.005 / 7.061 ms |
| Cold CLI median | 1.916 s | 1.909 s | 1.947 s |
| Model load | 19.87 ms | 19.77 ms | 25.41 ms |
| FP32 checkpoint | 17,557,568 B | 17,557,568 B | 90,892,600 B |
| Peak evaluation RSS | 412,944 KiB | 412,900 KiB | 472,588 KiB |

MiniLM has **22,720,146 trainable parameters**. Training took 305.85 s with four CPU threads and peaked at 1,355,872 KiB RSS. The smoke run took 1.12 s. The original M8.1b run took 27.73 s to train and measured a warm median of 0.642 ms. The checkpoint measurement covers FP32 weights, and the approximately 25 MB budget applies to a possible future quantized model. [Original M8.1b results](milestone8.1b-results.md)

The 15 training tests and 30 existing Python utility tests passed. The MiniLM CLI was exercised offline on five inputs, including blank and overlength inputs. Each BERT-Tiny replay matched all 4,305 stored prediction rows, scores and gate decisions across 19 suites, with only timing fields excluded from the equality check. All 5,122 hashed pre-existing artifacts matched, including the seven Rust recognizers' source, the frozen Rust binary, datasets, saved transcripts, checkpoints and reports. Git showed all changes confined to this experiment. [Training tests](../local/training/milestone8.1c/unit-tests.log) · [Utility tests](../local/training/milestone8.1c/legacy-python-tests.log) · [Interactive check](../local/training/milestone8.1c/interactive.jsonl) · [BERT-Tiny prediction parity](../local/training/milestone8.1c/bert-prediction-parity.log) · [Artifact preservation](../local/training/milestone8.1c/preservation.log)

## Pretrained model and initialization

The source is `sentence-transformers/all-MiniLM-L6-v2` at revision `1110a243fdf4706b3f48f1d95db1a4f5529b4d41`, licensed Apache-2.0. Its configuration declares `BertModel` with six layers, a hidden size of 384, 12 attention heads and uncased WordPiece tokenization. The model card's embedding recipe uses attention-masked mean pooling followed by L2 normalization. This experiment uses the standard `BertForSequenceClassification` path with the checkpoint's BERT pooler, which projects the first token through a dense layer and tanh, followed by dropout and a new 18-way linear layer. The entire classifier is fine-tuned. [Pinned model card and license](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/tree/1110a243fdf4706b3f48f1d95db1a4f5529b4d41)

All 103 trainable tensors in the pretrained BERT module, including the pooler, matched the source tensors exactly before training. Transformers reported `classifier.bias` and `classifier.weight` missing. Both were initialized by the standard BERT classifier initializer. Transformers reported zero unexpected or mismatched keys and zero loading errors. Its BERT loader ignores the saved non-trainable `embeddings.position_ids` buffer and constructs position IDs from the configuration. The same concrete BERT classes load both architectures using local files and Safetensors.

| Pretrained file | SHA-256 |
|---|---|
| `config.json` | `953f9c0d463486b10a6871cc2fd59f223b2c70184f49815e7efbcab5d8908b41` |
| `model.safetensors` | `53aa51172d142c89d9012cce15ae4d6cc0ca6895895114379cacb4fab128d9db` |
| `special_tokens_map.json` | `303df45a03609e4ead04bc3dc1536d0ab19b5358db685b6f3da123d05ec200e3` |
| `tokenizer.json` | `be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037` |
| `tokenizer_config.json` | `acb92769e8195aabd29b7b2137a9e6d6e25c476a4f15aa4355c233426c61576b` |

The downloaded weights match Hugging Face's published SHA-256. The other SHA-256 values pin the local bytes obtained at the exact revision. The five files above supply the configuration, weights, tokenizer and special tokens. The fast tokenizer reads its vocabulary from `tokenizer.json`. [Published weight checksum](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/blob/1110a243fdf4706b3f48f1d95db1a4f5529b4d41/model.safetensors)

## Frozen data and training protocol

All three files were checked against the existing M8.1b manifest before training. The frozen 360-row synthetic set is a paired benchmark with previously inspected inputs and results. The test did not inform MiniLM training, checkpoint selection or gate selection. Independent human evaluation remains outstanding.

| Artifact | Rows | SHA-256 |
|---|---:|---|
| `manifest.json` | | `ca1daea314b8dfe0a74b27ef69ac6d0f02815d2687ce3ba596dc7e01663edcb4` |
| `train.json` | 2,705 | `11e9986a11d321c0bff76787373f68e7edbcf689ee663863b595ff65fdc6600e` |
| `validation.json` | 230 | `a29c31cf8f244c4db01aa63f9506534c3c4f49439fd5adc36394f621aaf89736` |
| `test.json` | 360 | `8f70cc8e340d639e4947c77670fd5765e13345039812fa795ce31c3961001556` |

The primary run used a peak learning rate of 4e-5, within the proposed range and 7.5 times lower than M8.1b's 3e-4. This allowed end-to-end adaptation with smaller updates to the pretrained contextual representation. It used the same 12-epoch schedule, seed 81, 32-example batches, 64-token limit, inverse-square-root frequency weighting, AdamW, gradient clipping at 1.0, linear decay and 10% warm-up. Checkpoint selection maximized scorable validation macro F1, with validation loss as the tiebreaker. The existing validation gate maximized correct supported candidates at zero observed incorrect supported candidates. Softmax scores are uncalibrated. A supported output is an unvalidated operation candidate.

The one-epoch smoke run used 72 examples per split. The primary trainer read all 2,705 training and 230 validation examples. The existing length policy omitted two training examples and one validation example from batch scoring. Epoch 11 reached a scorable validation macro F1 of 0.870 with validation loss 0.532. At epoch 12, macro F1 fell to 0.867 and validation loss rose to 0.537. That validation trajectory gave no basis for extending the schedule, so a corrective run was skipped. The epoch 11 checkpoint and its cutoff of **0.8568548560** were frozen before paired scoring. It retained 27/146 supported validation examples (18.5%) with 0/27 incorrect candidates. [Training log and metrics](../local/training/milestone8.1c/checkpoint/training.json) · [Validation selection](../local/training/milestone8.1c/selection.json) · [Frozen artifact hashes](../local/training/milestone8.1c/selected.sha256)

## Reproduction

Run from `experiments/local-nlu/` in Bash or Zsh with the existing isolated environment and M8.1/M8.1b artifacts. Use a new run directory when repeating training. The recorded run used CPU PyTorch 2.7.1, Transformers 4.52.4, Safetensors 0.5.3 and Tokenizers 0.21.4. [Existing environment and dependency licenses](../training/README.md)

```sh
py=local/training/.venv/bin/python
run=local/training/milestone8.1c
previous=local/training/milestone8.1b
old=local/training/data
data="$previous/data-v1"
revision=1110a243fdf4706b3f48f1d95db1a4f5529b4d41
url="https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/$revision"
mkdir -p "$run/pretrained"
for file in config.json tokenizer.json tokenizer_config.json special_tokens_map.json model.safetensors; do
  curl -fsSL --retry 2 "$url/$file" -o "$run/pretrained/$file" || exit 1
done
printf '%s  %s\n' 53aa51172d142c89d9012cce15ae4d6cc0ca6895895114379cacb4fab128d9db \
  "$run/pretrained/model.safetensors" | sha256sum -c
```

Run subsequent steps in a Linux network namespace. The trainer verifies the pinned SHA-256 values before loading. The preserved evaluator checks the frozen M7.1 release binary, catalog, historical datasets and assisted transcripts. It uses a local dry-run recognizer to replay the historical typed outcomes.

```sh
(
  cd "$data" &&
  sha256sum -c <<'HASHES'
ca1daea314b8dfe0a74b27ef69ac6d0f02815d2687ce3ba596dc7e01663edcb4  manifest.json
11e9986a11d321c0bff76787373f68e7edbcf689ee663863b595ff65fdc6600e  train.json
a29c31cf8f244c4db01aa63f9506534c3c4f49439fd5adc36394f621aaf89736  validation.json
8f70cc8e340d639e4947c77670fd5765e13345039812fa795ce31c3961001556  test.json
HASHES
) || exit 1
unshare -Urn "$py" -B training/train.py --data "$data" --pretrained "$run/pretrained" \
  --pretrained-source minilm --learning-rate 4e-5 --smoke --output "$run/smoke"
unshare -Urn "$py" -B training/train.py --data "$data" --pretrained "$run/pretrained" \
  --pretrained-source minilm --learning-rate 4e-5 --epochs 12 --output "$run/checkpoint"
```

Freeze the selected checkpoint and gate before opening the paired evaluations. The same evaluator replays both historical checkpoints with their own frozen numerical thresholds. It uses one CPU inference thread.

```sh
sha256sum "$run/checkpoint/"{config.json,model.safetensors,special_tokens_map.json,tokenizer.json,tokenizer_config.json,vocab.txt,gate.json,training.json,validation-gate.json} > "$run/selected.sha256"
sha256sum -c "$run/selected.sha256"

unshare -Urn "$py" -B training/evaluate.py --data "$data" --regression-data "$old" \
  --model "$run/checkpoint" --output "$run/evaluation-minilm.json"
unshare -Urn "$py" -B training/evaluate.py --data "$data" --regression-data "$old" \
  --gate-data "$old" --model local/training/checkpoint-lr3e4 --output "$run/evaluation-m8.1.json"
unshare -Urn "$py" -B training/evaluate.py --data "$data" --regression-data "$old" \
  --model "$previous/checkpoint" --output "$run/evaluation-m8.1b.json"
for baseline in m8.1 m8.1b; do
  unshare -Urn "$py" -B training/compare_reports.py "$run/evaluation-$baseline.json" \
    "$run/evaluation-minilm.json" --output "$run/paired-$baseline.json"
done
```

For interactive prediction, enter one utterance per line and press Ctrl+D to exit. The CLI emits a JSON line with the raw label, top scores and gate decision.

```sh
unshare -Urn "$py" -B training/predict.py --model "$run/checkpoint"
unshare -Urn "$py" -B -m unittest discover -s training -v
unshare -Urn "$py" -B -m unittest discover -s scripts -v
```
