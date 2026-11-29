# M9-V4: bounded recovery and parameter-specific choices

Status: experimental dry-run. No executor, production integration, new dependencies,
model training or checkpoint changes. The frozen V1–V3 recognition policies and
choice validation remain unchanged; the automated evaluator now accepts an
explicit policy/session factory and still defaults to the original V3 behavior.

## Routing

- Preserve all V2 typed proposals, including bounded proofs for unbound levels.
- Recover only to a new explicit choice, never by rewriting the rejected native
  result or passing it as a valid intention. A catalog failure may offer an
  application choice when exactly one available display name occurs in the
  native source-bound object span. An explicit capture-interface span may offer
  the screenshot interface. The operation and identity are still selected by
  the user. An unmatched application remains declined.
- A known scalar family with an unresolved operation may offer its supported
  operations. A known missing/invalid absolute level may offer only the
  corresponding set operation, requiring a new explicit percentage. A known
  missing application may offer only the identified open/close operation.
  The original amount is never silently retained by this route.
- Keep negation, quotation, hypothetical/informational scope, alternatives,
  compound requests, range errors, custom relative amounts and unspecified
  amount relations out of recovery. The recovery gate also rejects conjunctions
  and clause separators conservatively. This may block legitimate requests.
- A small capability exclusion prevents output-volume menus for microphone/input
  gain and screen brightness menus for keyboard illumination. It does not
  certify the native direct path or eliminate every possible unsupported target.
- Every selection uses the unchanged V3 explicit proof, catalog lookup,
  canonical grammar validation and confirmation-only result; no operation or
  numeric parameter is filled from a model score. A rejected request is not
  made executable, and stale or repeated selections are consumed/rejected.

## Run (from experiments/local-nlu)

```sh
python3 -B -m unittest discover -s training -p 'test_*.py' -v
mkdir -p local/m9/automated
unshare -Urn local/training/.venv/bin/python -B training/routing_v4.py \
  --cases evaluation/m9/automated-cases.json \
  --model local/training/milestone8.1c/checkpoint \
  --gate-data local/training/milestone8.1b/data-v1 \
  --binary target/release/isle-local-nlu \
  --catalog datasets/grammar-applications.json \
  > local/m9/automated/interaction-report-v4.json
```

The report schema is `isle-m9-automated-interactions-v4`. It reuses the 200
frozen development requests and exact typed references. It runs the existing 10
controls and 10 additional checks (five explicit recovery/parameter submissions
and five boundary checks). Reference selections are scripted, not human.
Missing/ambiguous reference cases in the main suite are cancelled by the scorer;
separate controls check completion of explicitly supplied missing parameters.
A control that cannot be exercised is not a pass. Exit 1 means an incorrect
proposal or an unsuccessful control; exit 2 means an evaluation error.

The V3 evaluator remains available as `training/evaluate_interactions.py` with
its original default policy and schema. Preserve the existing V3 report.

## Saved-response development replay

The prior 200-row actual V3 report and 408-row V2/choice regression files were
replayed using the saved native/model responses and the previously validated
canonical results for direct proposals. No new native validation or inference
was performed for this replay. The 200-row suite retains 21 direct proposals
and all 93 prior matching menus, gains nine matching menus, and leaves 11
supported declines plus six other supported clarifications. The 408-row suite
retains 71 direct proposals and all 143 prior matching menus, gains six menus.
These are menu opportunities, not completed interactions. The 200-row suite
also has 11 targeted missing-parameter menus (not false supported proposals),
one ambiguous menu and two unnecessary statement menus. The microphone menu
is suppressed. Statements and genuine unsupported requests may still cause
unnecessary questions. Actual live inference, native validation, final
confirmation/authorization, voice and independent human usability remain
unverified for V4. The new route uses existing diagnostic JSON and is still
experimental scaffolding. Avoid adding more phrase rules to tune these suites.
