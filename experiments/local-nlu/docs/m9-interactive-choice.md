# M9-V3 — Explicit-choice interaction pilot

Status: isolated Python dry-run prototype layered on V2. No executor, no model
training, no new dependencies, no new linguistic patterns. Existing V1/V2 and
native engines are unchanged. This tests interaction, not a production feature.

## Policy

Keep V2's existing direct proposals, hard vetoes, compound/alternative handling,
missing-parameter questions and family-conflict handling. For the two recoverable
clarification reasons only, expose every supported operation of the candidate
family in fixed order, with cancel first and no preselected operation. Do not use
the model's direction, confidence, app identity or inferred amount to populate a
selection. This is a new explicit user request, not approval of a guessed intent.
A selection must belong to the currently active menu, which is consumed once,
including on invalid or stale input. Starting another request clears the menu.
Application identity is selected from the catalog, with closing restricted to
entries marked running. Absolute levels must be explicitly entered as a decimal
percentage from 0 to 100. No arbitrary shell command or free-form choice input.

Reuse V2's Proof, canonical native grammar transport, exact label/parameter and
identity checks, and typed confirmation display. All proposals require confirmation;
this pilot never accepts a confirmation or executes it. Snapshot running status
is not live desktop state. An app name that the grammar cannot resolve is declined,
not silently substituted. The terminal UI is sequential; this is not a GUI/voice
integration or a persistent multi-client session protocol.

## Replay (known synthetic regression set)

Input: user's `verification-v2-native.json`, the original two prediction files,
and the original synthetic references. Replay verifies the three input hashes,
row alignment and stored model labels; checks recoverable native scope and family
compatibility for every menu. It does not rerun native recognition or models.

| Metric | Count |
|---|---:|
| Supported references | 264 |
| Existing correct V2 direct proposal labels | 71 |
| Existing incorrect direct proposal labels | 0 |
| Menus offered | 152 |
| Menus containing supported reference operation | 143 |
| Supported reference with wrong menu family | 0 |
| Matching menus where native family was unknown | 69 |
| Matching menus where native family was known | 74 |
| Menus on unsupported references | 7 |
| Menus on non-actionable references | 2 |
| Other clarification questions unchanged | 33 |
| Declines unchanged | 152 |

71 + 143 = 214/264 (81.1%) supported rows have a correct direct label or a menu
containing the reference label. This is only an opportunity ceiling for this
restricted interface, not completed recognition or typed accuracy. The 143
menus have not been answered by humans and their parameters have not been bound.
The 69 cases with unknown native family indicate an informational contribution
from MiniLM, not a controlled comparison with all alternative family selectors.
The nine inappropriate menus (microphone, saved screenshots, informational lock,
and keeping Firefox open) are important usability/safety limitations. The user
must explicitly select a new action or cancel. No claim of production safety.

## Local verification

Run from `experiments/local-nlu/`:

```bash
python3 -B -m unittest discover -s training -p 'test_interactive_choice.py' -v
python3 -B -m unittest discover -s training -p 'test_verify_candidate*.py' -v
run=local/m9/synthetic
python3 -B training/interactive_choice.py replay \
  --v2 "$run/verification-v2-native.json" \
  --minilm "$run/minilm-predictions.jsonl" \
  --compositional "$run/compositional-predictions.jsonl" \
  --references "$run/responses.jsonl" > "$run/interactive-choice-replay.json"
unshare -Urn python3 -B training/interactive_choice.py smoke \
  --binary target/release/isle-local-nlu \
  --catalog datasets/grammar-applications.json \
  --desktop-id org.mozilla.firefox.desktop > "$run/interactive-choice-native-smoke.json"
```

Smoke uses fixture menus and 14 explicit scripted selections, one per supported
label, including 37% for absolute levels and the supplied running app ID. No
model inference or human evaluation is implied. A failed selection is reported
and returns nonzero. Use the actual catalog's running application ID if different.

Live dry-run (no execution):

```bash
unshare -Urn local/training/.venv/bin/python -B training/interactive_choice.py live \
  --model local/training/milestone8.1c/checkpoint \
  --gate-data local/training/milestone8.1b/data-v1 \
  --binary target/release/isle-local-nlu \
  --catalog datasets/grammar-applications.json
```

Try `Please stop suppressing desktop alerts.` Select Allow desktop notifications,
not the model-predicted direction. Try cancel, select a different value explicitly
on an unresolved scalar request, and test a clear prohibition. Ctrl+D exits.

## Evaluation after smoke

Use independent participants, not the known 408 rows as a new held-out set.
Record first utterance, initial decision, offered choices, selected choice/cancel,
explicit parameters, final typed proposal and participant's own intended result.
Measure completed exact typed matches, incorrect proposals, inappropriate menus,
cancellation, number of turns and time to completion. Keep participant and
AI-authored results separate. Compare against V2 on matched scenarios with
counterbalanced order where possible. Do not optimize on this replay.

Local author-side checks: 13 new fixture tests and 29 V1/V2 fixture tests passed;
replay on the uploaded predictions reproduced. Actual native smoke and live
checkpoint inference remain to be verified on the user's machine.
