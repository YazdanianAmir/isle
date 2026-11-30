# M10 — Consolidated local recognition and interaction runtime

## Scope

`training/local_pipeline.py` is the new single dry-run runtime. V1–V4 are
retained unchanged as historical experiment and regression baselines; no
production Isle code, Rust recognizers, model files, thresholds, training data,
proof-language patterns, or dependencies change. This is a structural refactor,
not an accuracy milestone. It does not execute or authorize desktop actions.

The runtime depends on the existing `common` artifact helpers, `human_common`
transport/typed-label helper, and lazily loaded `model`. It imports none of the
four historical policy modules. The evaluation harness deliberately reuses V4's
existing controls and V3's evaluator, so the benchmark remains comparable.

### Boundaries

- `NativeContext.from_wire` is the sole adapter for compositional diagnostic
  nesting. `Route` represents the native scope classification. Raw evidence,
  slot, grammar and intention payloads remain dictionaries: this is not yet a
  versioned Rust contract or a completely typed wire protocol.
- `decide` owns the native-first route, bounded recovery and model fallback.
  Existing reasons, menus and decision payloads remain compatible with V4.
- `Proof`, the shared operation registry and `validated_proposal` are the
  common canonical-validation boundary for source-grounded inference and
  explicit user selections. Exact values and app identity are checked as in V4.
- `PendingChoice` and `ChoiceSession` unify V3/V4 menu state. No selection
  is preselected or executed; invalid, cancelled, stale and repeated selections
  consume the outstanding choice. A new request clears the old menu. Live mode
  checks the returned native input and sets offline model environment flags.

### Complexity accounting

The four historical policy modules contain 1,148 physical lines in total
(284 + 343 + 305 + 216). The consolidated runtime contains 721 physical lines,
including its live CLI. This is a 37.2% smaller **runtime source footprint**
compared with loading the four full modules, not a reduction in total repository
lines or a measurement of active logical rule complexity. Historical replay
entry points and V4 control fixtures are kept outside the runtime. One session
class replaces two; both canonical validation routes use one function; one
operation registry supplies family mapping. Diagnostic nesting is confined to
one adapter; nested payloads are not yet fully typed. The bounded proof rules
remain, so this is not a removal of deterministic linguistic logic.

## Verification

Reconstructed the five V1–V4/evaluator sources and shared helpers from prior
patches and checked their hashes against the V4 report (also checked the fixture
catalog and the 200-case dataset). Local 68 existing lightweight + 12 new tests
passed. The new tests include a 528-case scope/model routing matrix, all 14
explicit operations, exact values, state consumption and report comparison.

Offline replay:

- 200/200 saved V4 rows matched all initial/final decisions, typed intentions,
  selections, categories, native/model snapshots and menu matches.
- 408/408 earlier stress rows matched V4 initial decisions and model/validator
  call sequence; 71 direct proposals and 149 matching menus preserved.
- 20/20 automated controls reproduced exact saved outcomes.

Replay used recorded native/model inputs and reconstructed grammar replies
from recorded validated typed results; those replies are not independent
native executions. The 408-set menus were not newly selected. No claim of new
human data, inference latency, execution safety or accuracy improvement.

## Local acceptance

From `experiments/local-nlu`:

```sh
unshare -Urn local/training/.venv/bin/python -B -m unittest discover -s training -p 'test_*.py' -v
```

Expected 101 tests if the previous 89 are still present. Use the existing
isolated environment, not host Python (older tests import PyTorch).

```sh
mkdir -p local/m9/automated
unshare -Urn local/training/.venv/bin/python -B training/evaluate_pipeline.py \
  --cases evaluation/m9/automated-cases.json \
  --model local/training/milestone8.1c/checkpoint \
  --gate-data local/training/milestone8.1b/data-v1 \
  --binary target/release/isle-local-nlu \
  --catalog datasets/grammar-applications.json \
  > local/m9/automated/interaction-report-m10.json
python3 -B training/evaluate_pipeline.py compare \
  local/m9/automated/interaction-report-v4.json \
  local/m9/automated/interaction-report-m10.json \
  > local/m9/automated/m10-parity.json
```

The comparison checks all prior artifact hashes, individual results, model and
native snapshots (excluding timing fields), aggregate counts and all controls.
A score difference can fail strict parity even if decisions are unchanged;
inspect the reported fields rather than relaxing the check automatically.
Expected: 21 direct + 102 successful scripted choices, 0 incorrect proposals,
20 controls passed, 200 rows compared. Do not overwrite the V4 baseline.

Optional dry-run terminal session:

```sh
unshare -Urn local/training/.venv/bin/python -B training/local_pipeline.py \
  --model local/training/milestone8.1c/checkpoint \
  --gate-data local/training/milestone8.1b/data-v1 \
  --binary target/release/isle-local-nlu \
  --catalog datasets/grammar-applications.json
```

All proposals stop at confirmation. Ctrl+D exits. The live terminal presentation
itself has not been exercised in the offline replay.

Only after local parity: consider a stable native wire contract and Rust model
runtime/quantization feasibility. Human usability, voice and final authorization
remain outstanding; the 87.9% result is scripted completion, not single-turn
accuracy (15%).
