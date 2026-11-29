# M9-V1 — Model-first verification pilot (GPL-3.0-or-later)

## Objective and limits

Test a bounded verification/clarification policy around the frozen MiniLM-L6 checkpoint. The classifier predicts a hypothesis, not a command. No execution, training, dependency changes, new downloads, production integration, or changes to any prior recognizer. All direct proposals require explicit confirmation of the native typed intent. No automatic eligibility is emitted. Questions are not proposals, and this utility does not accept a confirmation or execute an action. A user answer to a clarification is a new request; any future UI must validate an explicit selected action, not treat a bare yes as consent to a hidden candidate.

This additive Python pilot deliberately calls the full existing Compositional recognizer to reuse its current scope/safety analysis and typed outcomes. It is not a standalone lightweight replacement for that parser. It also uses the existing native grammar for canonical validation of new scalar proofs. The two native workers are experimental scaffolding, not a proposed production architecture. If the policy proves useful in a human study, extract and share a typed scope guard and typed parameter validator in Rust; avoid preserving the entire legacy parser as a second permanent recognizer. The new scalar proof language is deliberately narrow; do not extend it with sentence-specific exceptions.

## Decision policy

1. MiniLM produces a raw label and top scores from the frozen checkpoint; the original frozen gate is preserved for comparison, not changed or trusted as authorization.
2. The existing native recognizer supplies scope, conflict, negation, and typed outcomes on the **original** request. Hard rejections are not recovered. Alternatives and compound requests can receive a neutral single-action clarification, not a partial action. Unscored/overlength inputs decline. Missing parameters and native ambiguities receive clarification. No unknown app, custom relative adjustment, ambiguous relation or rejected grammar outcome is rescued by the model.
3. A supported raw label may yield an action proposal only when it agrees with an already native-recognized typed operation, or when a deliberately narrow scalar verifier binds an entire explicit single-property request, direction/absolute relation and source amount. New scalar proofs are allowed only after native `unbound_operation`, with an unsupported (not rejected) grammar result, safe request scope and family agreement. The proof produces a canonical dry-run query; a separate invocation of the existing native grammar must recognize it as the same label, with valid typed parameters. Without native validation it is only `pending_native_validation` and carries no typed intention. This canonical form is not shell code and is never executed.
4. Without independently verified evidence, an unresolved request can receive a neutral question only within the tested policy. A corroborated family can receive a family-specific question without proposing a direction; otherwise a generic question is used. DND asks allow vs silence notifications, not the model's possibly reversed on/off label. Screenshot/lock object ambiguity receives a generic question, not a suggested action. Some unsupported requests still receive unnecessary questions; these are interaction errors, not correct recognitions.
5. Every accepted typed action receives a deterministic confirmation displaying the exact typed action, percentage, or stable application identity. The frozen softmax gate is neither lowered nor used as sufficient authorization. No network or external provider is invoked.

The new scalar route matches ASCII, a bounded single amount in digits or words, explicit absolute relations, or explicit default-step wording. It intentionally abstains on unusual syntax, punctuation, Unicode, additional clauses or unbound numerical relations. The native grammar remains the number parser and authority. Canonicalizing a request is only permitted after independent full-utterance matching; do not generalize to free-form paraphrase rewriting.

## Replay results (development evidence, not independent evaluation)

Using the 408 AI-authored, scenario-conditioned M9 stress-set references, and the uploaded saved MiniLM and Compositional JSONL outputs, all inputs were checked for exact alignment. The policy was designed with access to this collection, so its results cannot establish generalization. These references have operation labels, not independently annotated typed parameters, so counts are label-level only.

| Pilot decision | Count | Supported references | Other references |
|---|---:|---:|---:|
| Confirmation (saved native/model agreement) | 42 | 42 | 0 |
| Pending native scalar proof | 6 | 6 | 0 |
| Clarification | 137 | 110 | 27 |
| Declined | 223 | 106 | 117 |
| Total | 408 | 264 | 144 |

All 42 confirmed labels match the provisional reference labels. All six pending proofs match the provisional labels but **have not been run against the native binary in this environment** and must not be counted as verified. There were zero mismatched labels among the 42 confirmation candidates; this is not evidence of zero typed or production errors. Of the 27 clarification decisions on other references, 15 were ambiguous, 4 missing parameters, 8 unsupported, and 0 non-actionable. Clarifications are not action recognition or evidence of successfully resolved user intentions. The baseline Compositional run had 45 recognized actions with correct labels. The frozen MiniLM gate had 48 correct and one incorrect candidate. This pilot does not establish improved direct action coverage (42 verified labels or at most 48 with six pending proofs). It shows a way to avoid guessing and to ask a neutral question; the benefit to users is untested.

The exact replay is deterministic; its JSON reproduces byte-for-byte. Fourteen Python unit tests pass using mock model/native results. No live model inference or native validation was executed in the development container. The Python dependencies for `live` are the existing training environment. Native JSONL integration, proof validation, and local model execution need to be tested on the actual repository and frozen artifacts.

## Run locally

From the repository root, apply the additive patch after `git apply --check`. No Git commit or push is needed. From `experiments/local-nlu/`:

```sh
python3 -B -m unittest discover -s training -p 'test_verify_candidate.py' -v
```

Replay the existing synthetic data without loading any model or running Rust:

```sh
run=local/m9/synthetic
python3 -B training/verify_candidate.py replay \
  --minilm "$run/minilm-predictions.jsonl" \
  --compositional "$run/compositional-predictions.jsonl" \
  --references "$run/responses.jsonl" \
  > "$run/verification-replay.json"
```

For actual native validation, use the same M7.1 binary and catalog that produced the saved original rows. `replay` with both paths also replays the original native rows and refuses a behavioral mismatch (only recognition timing is ignored):

```sh
unshare -Urn python3 -B training/verify_candidate.py replay \
  --minilm "$run/minilm-predictions.jsonl" \
  --compositional "$run/compositional-predictions.jsonl" \
  --references "$run/responses.jsonl" \
  --binary target/release/isle-local-nlu \
  --catalog datasets/grammar-applications.json \
  > "$run/verification-native.json"
```

If `unshare -Urn` is unavailable, do not change the OS; use the existing approved offline environment. The replay verifies saved behavior, not independent provenance of the uploaded logs. Hashes of the input files and supplied binary/catalog are recorded. Review the report and any pending/declined proof. `python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["counts"])' "$run/verification-native.json"` prints only the summary.

For interactive dry-run testing, verify the frozen checkpoint/tokenizer/gate first (from the experiment directory, `sha256sum -c local/training/milestone8.1c/selected.sha256`). Run using the existing venv and no network namespace:

```sh
unshare -Urn local/training/.venv/bin/python -B training/verify_candidate.py live \
  --model local/training/milestone8.1c/checkpoint \
  --gate-data local/training/milestone8.1b/data-v1 \
  --binary target/release/isle-local-nlu \
  --catalog datasets/grammar-applications.json
```

Type one English request per line; Ctrl+D to exit. Results are JSON with a confirmation, clarification or decline. They are dry-run outputs only. The utility checks model weights against the frozen gate and dataset manifest. Verify the saved artifact manifest externally as above, and keep the original binaries/checkpoints unchanged.

## Next decision

Evaluate the unchanged policy on independently authored participant requests, annotate both actual operation/parameters and whether a clarification is useful, and measure direct correctness, unnecessary clarification and completion after explicit user clarification. Do not tune against the independent study or claim a question is a correctly recognized action. The prototype does not yet justify replacing the existing recognizer, quantization or production integration. If worth continuing, implement a typed standalone verifier rather than expanding the temporary anchored proof grammar or permanently requiring full Compositional analysis. Prioritize a correct DND desired-state contract and one explicit parameter/target source; check the original utterance and don't let a confident label substitute for semantic evidence.
