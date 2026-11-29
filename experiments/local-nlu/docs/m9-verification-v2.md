# M9-V2 — Native-first bounded verification pilot

## Scope

Additive successor to M9-V1. Preserve every existing recognizer, checkpoint, gate, dataset and V1 script. No execution, confirmation handling, training, downloads, new dependencies or production integration. This is a dry-run Python experiment, not a standalone Rust recognizer. The native Compositional diagnostics and grammar validator remain scaffolding; no safety logic was extracted from Rust in this patch.

## Policy

1. Classify explicit native safety vetoes separately from an unresolved operation. Preserve final native rejections, conflicting/relative/unspecified operations, unsupported capabilities, informational requests, reports and hypothetical requests. Compounds and alternatives may receive a neutral single-action question only. Native missing-parameter questions are reused.
2. A recognized native typed intent with permitted policy status is returned as a **confirmation-required** proposal without consulting MiniLM. Native validation remains trusted; no claim of independent verification of its underlying semantics is made.
3. On unresolved requests only, consult the unchanged MiniLM model. Its supported label is a family hypothesis, not a command, and its frozen score/abstention are diagnostic only. If native evidence names another family, no proposal. Absence of a parsed operation or an ambiguous speech act is not itself a hard veto. A full, narrowly matched source proof is required for a direct fallback; it can establish a different operation within the same family. All text outside the bounded proof language remains unresolved. Only exact catalog display names (not fuzzy or partial matches) can establish an application target; close requires a running entry. Scalar absolute amounts are bound from the source and checked against the returned native number. Relative custom amounts are never synthesized. State proofs require explicit setting or behavior wording. Existing screenshot files, capture permissions and unrelated screen-lock objects are not proofs.
4. Setting-name exception: when the native analysis explicitly marks the single contiguous `Do Not Disturb` name rather than a prohibition, an `unbound_operation` result with grammar reason `negated` can enter the DND fallback. External negative wording blocks this exception; a final native rejection is never recovered. No arbitrary clauses are stripped. Unmatched text can receive a neutral question only.
5. A bounded proof generates a canonical **dry-run** grammar query. The reply must match engine, input, allowed policy, exact action label, numeric level or application identity where relevant. Without a real validator the output is `pending_native_validation` without a typed intention. A successful response requires confirmation of the displayed typed action. No inferred action is automatic. A clarification is not consent, not a proposal and not recognition; a future explicit answer would need fresh validation. No conversation or confirmation state machine is implemented.

The native bridge remains coupled to current diagnostics; the Python code adds a bounded proof language, so it has not yet demonstrated a smaller production implementation. Do not keep expanding proof phrases just to optimize the known synthetic benchmark. The direct-coverage target was not reached. A follow-up should use independent human data and assess whether neutral interactive clarification is useful before moving to Rust or broadening the proof language.

## Development replay

Replay on the same 408 AI-authored scenario-conditioned rows. The model, reference and original-native JSONL SHA-256 values match the uploaded V1 native report; the reconstructed grammar catalog hash matches its catalog hash. This is a regression set seen during design, with provisional operation labels rather than independently annotated full typed outcomes. No held-out or production safety claim follows.

| Outcome | V1 native report | V2 saved-output replay |
|---|---:|---:|
| Correct labels with confirmation required | 48 | 45 |
| Pending native proofs (all label-correct) | 0 | 26 |
| Clarifications | 137 | 185 |
| Declines | 223 | 152 |
| Total | 408 | 408 |

V2 preserves all 45 original native recognized results. Six of its 26 pending source proofs have the exact same original input and canonical query as the previously validated V1 scalar paths; all 26 are still counted pending until V2 itself runs the native validator. There are 15 distinct canonical queries. If all pending proofs pass, direct coverage is 71/264 (26.9%), versus V1's 48/264 (18.2%). The V2 50% target is unmet even at that upper bound. Zero mismatched labels were seen among the 45 saved-native proposals and zero among the 26 pending proof labels. This is label-level agreement, not independent validation of parameter values or proof safety. Of 185 questions, 156 concern supported references, 15 ambiguous, four missing parameters, eight unsupported and two non-actionable. The two non-actionable questions are unnecessary. No model or native process was run for this saved-output replay. The model would be consulted on 234/408 rows and skipped on 174/408; 45 of those skips are the native fast path. No inference speedup was measured.

Both old and new unit suites pass (14 V1 + 15 V2, fixtures). Tests include native fast-path bypass, hard vetoes, DND exception boundaries, relative amounts, cross-property directions, exact numeric and application identity verification, malformed responses, unsupported screenshot and lock requests, and alignment checks. The saved-output replay reproduces byte-for-byte. The actual Rust 1.88 CLI and frozen MiniLM checkpoint are not available in the development container. Native integration is not yet verified. No desktop actions executed.

## Run locally

From the repository root, apply the V2 additive patch after the V1 patch has been applied. Do not commit until reviewing the files and results. Then from `experiments/local-nlu/`:

```sh
python3 -B -m unittest discover -s training -p 'test_verify_candidate*.py' -v
```

Run native replay (no model inference):

```sh
run=local/m9/synthetic
unshare -Urn python3 -B training/verify_candidate_v2.py replay \
  --minilm "$run/minilm-predictions.jsonl" \
  --compositional "$run/compositional-predictions.jsonl" \
  --references "$run/responses.jsonl" \
  --binary target/release/isle-local-nlu \
  --catalog datasets/grammar-applications.json \
  > "$run/verification-v2-native.json"
```

The replay refuses any original-native behavior mismatch (recognition timing excluded). It validates all canonical proofs with the actual grammar and reports input/binary/catalog hashes. Omitting `--binary` performs the saved-output replay with pending proofs only. The output must be inspected for exact typed parameters, incorrect verified labels and native declines. No change to frozen gates. Do not treat questions as correct recognitions.

Optional dry-run live test (existing Python model environment):

```sh
unshare -Urn local/training/.venv/bin/python -B training/verify_candidate_v2.py live \
  --model local/training/milestone8.1c/checkpoint \
  --gate-data local/training/milestone8.1b/data-v1 \
  --binary target/release/isle-local-nlu \
  --catalog datasets/grammar-applications.json
```

The native fast path and vetoes do not instantiate the model; the first unresolved request loads the frozen checkpoint. The two native workers are still experimental. Every proposal requires confirmation, and no response can execute anything.
