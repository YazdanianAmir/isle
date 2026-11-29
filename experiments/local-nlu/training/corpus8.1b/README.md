# M8.1b corpus and reproduction

The AI-authored v1 sources are [train.txt](train.txt), [validation.txt](validation.txt) and [test.txt](test.txt). They use the [existing 18-label contract](../../docs/milestone8.1-design.md#label-contract). Each header names a family, its ordered labels and its tags. Alternatives within braces are aligned across a line. Every alternative is authored in context, including changes that require multiple linked phrases. An unbraced line is one literal utterance. Review aligned rows together so changes in scope, relation or direction stay visible.

Preparation carries forward literal M8.1 training rows. The original number and app expansions and derived speech-act wrappers are omitted. The new corpus uses nine categories of contrast across the action inventory, including opposite directions, absolute targets versus deltas, missing slots, alternatives, compound actions, conflicting properties, scope, screenshot referents and unsupported neighbors. Supported directions and toggles now receive 100–118 total examples per label. Negative examples also include observations and questions without a request. The source review retained the existing labels for explicit screenshot app names, existing screenshot images and the capture interface respectively. For scalar adjustments, an explicit destination is absolute regardless of direction words. Custom amounts with a relative relation are unsupported, and bare amounts with unclear relations are ambiguous. An explicit directive about the current desktop can follow background context. Statements, quoted directives, unresolved future conditions and requests to leave a setting as it is are non-actionable. The label contract required no changes.

The splits were separately authored. All variants of a local contrast family stay together. The preparation audit rejects normalized duplicate text, disagreements on normalized text, exact old benchmark wording, shared families, exact masked app and number templates across splits, and unapproved appearances of reserved validation/test application names. It also checks the new evaluation text against all original M8.1 training rows. The manifest records within-split masked repeats, high lexical-overlap advisories, known historical template echoes, full counts, input hashes and provenance. The reserved names are masked by exact name and multiword phrase. The number mask covers digits and the original known word-form pool. The checks cannot prove semantic independence or identify all app aliases and word-form numbers.

The final fresh test file matches the pre-training freeze byte-for-byte. It has 360 rows including aligned contrasts. Row counts therefore exceed the number of distinct formulations. All sources and the annotation review are AI-authored. The assisted voice suite is historical regression evidence. Independent human labeling and evaluation remain outstanding.

## Offline commands

Run from `experiments/local-nlu/`. These commands reuse the prepared [M8.1 environment and weights](../README.md#setup-and-dependency-provenance). All training and inference ran inside an isolated Linux network namespace.

```sh
py=local/training/.venv/bin/python
run=local/training/milestone8.1b
data="$run/data-v1"
unshare -Urn "$py" -B training/prepare_corpus_b.py
unshare -Urn "$py" -B training/train.py --data "$data" --smoke --output "$run/smoke"
unshare -Urn "$py" -B training/train.py --data "$data" --learning-rate 3e-4 \
  --epochs 12 --output "$run/checkpoint"
unshare -Urn "$py" -B training/train.py --data "$data" --learning-rate 3e-4 \
  --epochs 20 --output "$run/checkpoint-20e"
unshare -Urn "$py" -B -m unittest discover -s training -v
```

For the original experiment, the selected model was the 12-epoch run's epoch 11 checkpoint. Cross-run selection maximized the validation count of correct candidates with zero observed incorrect candidates, breaking ties on validation macro F1. `selection.json` records the compared validation outcomes and SHA-256 values.

The paired evaluator uses each checkpoint's own frozen gate. Both models receive the same fresh test, new validation, original M8.1 held-out, saved transcripts and historical inputs. Pass a new output path when reproducing existing files.

```sh
old=local/training/data
unshare -Urn "$py" -B training/evaluate.py --data "$data" --gate-data "$old" \
  --regression-data "$old" --output "$run/evaluation-original.json"
unshare -Urn "$py" -B training/evaluate.py --data "$data" --model "$run/checkpoint" \
  --regression-data "$old" --output "$run/evaluation-selected.json"
unshare -Urn "$py" -B training/compare_reports.py "$run/evaluation-original.json" \
  "$run/evaluation-selected.json" --output "$run/paired-comparison.json"
```

The evaluator verifies the old catalog and release binary against the frozen M7.1 reports. See [M8.1b results](../../docs/milestone8.1b-results.md) for the benchmark and artifact hashes. The offline CLI emits one JSON record per input and reports whole-input abstention for overlength requests.

```sh
unshare -Urn "$py" -B training/predict.py --model "$run/checkpoint" <<'REQUESTS'
Make the current audio output a little softer.
Put the display brightness at 42 percent.
Please don't pause incoming notifications.
REQUESTS
```
