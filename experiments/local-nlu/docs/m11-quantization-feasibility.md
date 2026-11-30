# M11 — INT8 feasibility (experiment only)

## Purpose

M10 is the frozen behavior baseline. This study compares the same checkpoint in
FP32, per-output-channel dynamic INT8 linear layers, and the same INT8 linear
layers plus per-row weight-only UINT8 embeddings. Layer normalization and other
unconverted tensors/operations remain floating point. The original checkpoint,
classifier threshold, tokenizer, runtime policy, native binary and catalog are
never modified. No downloads, retraining, dependency additions or action execution.

Linear-only quantization leaves the large word embedding table in FP32, so its
size is expected to exceed the 25 MiB target. Quantizing embeddings separately
may meet it. Quantization uses the existing torch.ao API and x86 (or fbgemm)
CPU backend. A missing backend or unsupported model operation is a reported
worker failure, not a reason to silently change strategy. This is not a Rust
runtime selection or a deployment format.

## Run (from experiments/local-nlu)

```sh
unshare -Urn local/training/.venv/bin/python -B -m unittest discover \
  -s training -p 'test_*.py' -v
mkdir -p local/m11
unshare -Urn local/training/.venv/bin/python -B training/quantization_m11.py \
  --cases evaluation/m9/automated-cases.json \
  --stress local/m9/synthetic/responses.jsonl \
  --baseline local/m9/automated/interaction-report-m10.json \
  --model local/training/milestone8.1c/checkpoint \
  --gate-data local/training/milestone8.1b/data-v1 \
  --binary target/release/isle-local-nlu \
  --catalog datasets/grammar-applications.json \
  --scratch local/m11 > local/m11/quantization-report.json
```

Each variant runs in a fresh Python process, single CPU thread. All variants
run the actual M10 decision/session API, 200 full typed cases, 20 control
fixtures, 408 earlier label-only initial interactions, and raw inference on
all 608 inputs (including those skipped by native routing). Oracle selections
are only supplied after a menu is offered. A missing or wrong menu cannot be
rescued by an oracle. The stress suite is label-only and does not simulate
follow-up selection; a novel or changed typed proposal is flagged for review.
All input hashes are rechecked after each worker; the FP32 baseline must match
the stored M10 report including raw scores, excluding only timing.

The report contains detailed rows, raw predictions, differences, per-suite
raw accuracy and family/gate changes, controls, resource measurements, and
worker failures. Exit 0 requires at least one candidate meeting the criteria
below and no worker failure. Exit 1 means no eligible candidate or a worker
failure; retain and inspect the JSON. Exit 2 means harness/configuration error.

## Feasibility gate (fixed before actual quantized evaluation)

- Exact M10 FP32 anchor; 200 full typed outcomes and all 20 controls preserved.
- Both suites preserve initial behavior, ignoring only raw-label/abstention
  diagnostic metadata when visible decisions, questions, menus and typed
  proposals are identical. No new wrong proposals, wrong-family menus, lost
  successful interactions or unwanted menus on unsupported/non-action statements.
- Raw top-1 accuracy drops by at most one percentage point per suite. Report
  family, top-1 and gate changes even if the operational behavior is unchanged.
- Serialized state_dict <=25 MiB; median warm raw model inference <20 ms.

These are engineering gates on existing synthetic regression sets, not proof
of general safety or usability. Do not tune the threshold or alter routing to
pass them. A candidate failing parity should not replace FP32.

## Measurement caveats

Serialized size is measured using the same torch.save(state_dict) format for
all variants in an anonymous/temporary file under local/m11, discarded after
measurement. No pickle deserialization, persistent quantized checkpoint or
Rust-compatible artifact is produced. State_dict size is not a promise of
runtime RAM or final packaged size. The original safetensors size is reported
separately. RSS is the worker process only (not child native workers), and peak
includes temporary FP32 weights/conversion and framework overhead. Reported RSS
delta is a difference between snapshots, not exact model allocation. Preloading
is deliberate for fair warm inference comparisons; load and conversion times
are separate, may benefit from filesystem cache, and do not measure startup
from a preconverted artifact. Existing pipeline first-model timing excludes
load here. Actual runtime cold start and <100 MiB additional RAM goals need
native deployment measurements. Measurements are single runs, not speedup
claims. User-machine PyTorch 2.7.1 and actual trained checkpoint must be tested.
