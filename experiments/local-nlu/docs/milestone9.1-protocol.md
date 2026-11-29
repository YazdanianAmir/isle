# M9.1 — Independent typed-request collection

## Scope and evidence

This adds a collection protocol and adapter, not another recognizer. M7.1 Compositional and both BERT-Tiny/MiniLM checkpoints remain frozen. No action execution, voice capture, training, dependency installation or model downloads are necessary. The first independent dataset has **not** been collected. The participant questionnaire is a single local HTML file, and the organizer uses existing Python utilities. The new tests use artificial fixtures, not independent human data.

## Collection design

Recruit 3–5 English-speaking participants who have not seen Isle Local NLU's rules, training corpus, recognizer outputs or evaluation results. Ask each for one session. At 34 situations each, 3–5 complete sessions yield 102–170 opportunities before skips. The questionnaire contains 22 situations intended to elicit supported single desktop actions and 12 intended boundary situations. These are **scenario intentions, not reference labels**. The first 14 cover the 14 supported labels, the next eight revisit applications, scalar changes and notification directions. The remaining situations cover an unrelated capability, a different audio property, an existing screenshot, a custom relative amount, a how-to question, negation, reported speech, alternatives, a compound request, a missing app, a symptom and a hypothetical question.

The 34 situations are AI-authored prompts; participants' *responses* must be human-authored and unaided. This is a scenario-conditioned elicitation study, not a random sample of real-world assistant traffic. The same situations recur across people, so rows are not independent statistical observations. Report counts and results by participant, along with aggregate denominators, actual label distributions and skips. Do not present this small sample as proof of production safety or population-level accuracy. A later unprompted-use study can complement this design.

### Participant experience

Share only `evaluation/m9/participant.html`, not the source tree, this organizer guide, reference labels or evaluation results. Ask the person to download the HTML file, open it in a regular local browser (not an email preview), read the consent text, and respond in their own English. They need no account, model, Python, assistant installation or microphone. They can skip a situation or stop. No example utterances or feedback are displayed. Order is shuffled for each session. The page has no external assets, network calls or analytics. Answers stay in page memory until manually exported. The exported JSON is plaintext; ask for private transfer and do not commit it. The participant should check that the file actually saved before closing the page. They can resume by opening the same HTML and selecting their saved JSON. Only submitted answers/skips, not a current unsubmitted draft, are exported.

The study asks for a random session identifier, a self-reported familiarity category and consent; it does not ask for names or emails. A participant could enter identifying text anyway. Treat all files as confidential, inspect for unexpected personal information before model evaluation, and ask people not to supply personal details. A random identifier is not proof of anonymity. One session ID per person is a recruitment rule, not something software can authenticate. Keep the final version of each participant's submission, not every partial export. Honor withdrawals before evaluation and avoid sharing personal text publicly. No public hosting or cloud submission is required. If a browser blocks local HTML or downloads, try a normal desktop browser or the existing local typed collector; do not bypass managed security policies.

Suggested invitation (do not include labels or example requests):

> I'm testing how people naturally phrase requests to a desktop assistant. Would you be willing to answer some short situations in English? Please open the attached HTML file in a browser, write your own wording without AI help, and send me the exported JSON privately. You can skip anything or stop. No software is installed, no commands are executed, and no names or recordings are needed.

### Independence and annotation

Collect all submissions before running any recognition. Do not show participants engine outputs or help them rephrase failures. Participants reporting prior familiarity go into `project_familiar`; those who are unsure go into `unsure`. Neither cohort is pooled into the primary `independent` results. The organizer should self-report project familiarity and keep their own pilot separate.

A reviewer labels the **actual utterance**, not the intended scenario. For example, a complaint without a grounded present request may be non-actionable even if a scenario would normally have prompted a brightness command. Conversely, if a participant supplies a missing app name despite the scenario, annotate the supplied app request. Use the existing M8.1 18-label contract and existing native outcome contract. Where possible, have a second reviewer independently inspect the blind queue and adjudicate disagreements before freezing. If there is only one reviewer, disclose this. The collector does not automatically produce gold labels or certify that responses were unaided.

Classifier reference labels describe textual intent. Native references also consider catalog availability, typed slots and the execution contract. An unambiguous named-app request can be `open_app` at the classifier level while its native reference is `rejected/unknown_application`. Document a rationale for any difference between these references. The existing controlled catalog contains Firefox and GNOME Text Editor, both marked running so successful close requests can be tested. The scenario states are imagined; the shared catalog is a static test fixture, and opening an already-running app is not excluded by the current native app validator. App availability results are therefore conditional on that catalog. Do not infer the participant's real desktop state. Use the same frozen catalog for all participants and engines.

## Organizer workflow

Run commands from `experiments/local-nlu/`. The utility writes under the existing ignored `local/` tree. Use an existing Python 3.11+ installation (the project already provisions Python 3.12); no new packages are needed for collection and annotation. Preserve the exact M7.1 executable used by M8 and the earlier frozen model artifacts. Do not rebuild it for this study unless you explicitly accept a different baseline and document the new fingerprint. Check the existing M8.1c `selected.sha256` and model preservation reports before opening independent inputs.

First run the new unit tests:

```sh
python3 -B -m unittest discover -s scripts -p 'test_m9_typed.py' -v
python3 -B -m unittest discover -s training -p 'test_evaluate_human.py' -v
```

These tests need neither PyTorch nor a native binary. They verify the protocol, reference freeze behavior and metric distinctions with mocked validation/predictions. The real native validation and model evaluation must run on your checkout and frozen artifacts.

### 1. Import returned files

```sh
mkdir -p -m 700 local/m9/inbox
# Copy only one final exported JSON per person into this folder.
python3 -B scripts/m9-typed.py prepare study1 local/m9/inbox/*.json
```

`prepare` refuses duplicate IDs, malformed order, missing consent, repeated scenario entries and unfinished sessions by default. To retain an intentionally partial submission, explicitly add `--allow-partial`. Skipped and unpresented counts remain in the manifest. Raw responses are preserved byte-for-byte in the private run directory, and exact duplicate wording across different people is retained. The utility copies a catalog snapshot and hashes the collector, raw inputs and catalog. Use a new run name rather than overwriting old evidence. Do not preview the scenario mapping during labeling.

### 2. Annotate without model feedback

```sh
python3 -B scripts/m9-typed.py annotate study1
```

The tool reuses the established native outcome menus. It shows a shuffled request and no scenario, cohort, participant ID or recognizer prediction. It asks for the native outcome/parameters, then the separate classifier reference (the native projection is offered as a convenience, not an automatically asserted label), clarification expectation, difficulty and rationale. The default label may be overridden, with an explanation. Press Ctrl-C to stop; completed labels are saved atomically. Rerun the same command to continue. Review `local/m9/study1/blind.json` **before** freezing. If necessary, correct only a `reference` object, or set it to `null` and rerun annotation. Do not change any raw text, order or case ID. A second reviewer can independently annotate a copy of the unlabeled queue; disagreement reconciliation is manual and must precede scoring.

### 3. Freeze references

```sh
python3 -B scripts/m9-typed.py freeze study1 --reviewed \
  --annotation-note 'One project reviewer; no recognition outputs seen during reference annotation.'
```

Change the note to reflect what actually happened. This uses the existing Rust CLI's `validate` command for typed schema and catalog checks; it does not run recognition or execute actions. Freeze rejects unfinished labels, tampered inputs, inconsistent references and failed native validation. It writes one native dataset and one classifier dataset per nonempty cohort, plus a manifest containing counts, labels, skips, raw hashes, catalog and frozen reference hashes. It refuses to overwrite an existing frozen directory. Do not use the example annotation note if it does not describe your process. Reference annotation is a human judgment and cannot be guaranteed by schema validation.

### 4. Evaluate the frozen native recognizer

Use the existing dry-run comparator with Compositional only. (If you wish to compare other historical engines, do so as a separately documented secondary analysis, not a new implementation.)

```sh
run=local/m9/study1
frozen="$run/frozen"
python3 -B scripts/human-eval.py --catalog "$frozen/catalog.json" \
  compare --dataset "$frozen/independent-typed.json" \
  --engines compositional --output "$run/independent-compositional.json"
```

The command assumes a nonempty independent cohort. If the cohort is empty, do not report independent results. The existing report records exact typed outcomes and parameters, correct/incorrect proposals, automatic eligibility, confirmation, and clarification. The classifier adapter requires the same native binary as the frozen validation and the previous M8 report; changing the native binary is not silently allowed.

### 5. Evaluate the preserved classifiers (only after freeze)

Reuse the existing isolated CPU Python environment. The adapter verifies the checkpoint's weight hash, frozen gate and original corpus manifest against a preserved M8 report; checks that the native report matches the same frozen inputs, catalog and executable; then calls the existing Predictor and metrics. It does not fit thresholds, train or execute actions. Run the commands in an offline network namespace, as in M8.1c. Use the documented existing paths (verify they exist first):

```sh
py=local/training/.venv/bin/python
run=local/m9/study1
frozen="$run/frozen"
base=local/training
for model in "$base/checkpoint-lr3e4" "$base/milestone8.1b/checkpoint" "$base/milestone8.1c/checkpoint"; do
  case "$model" in
    */checkpoint-lr3e4) name=m8.1; data="$base/data"; previous="$base/milestone8.1c/evaluation-m8.1.json" ;;
    */milestone8.1b/checkpoint) name=m8.1b; data="$base/milestone8.1b/data-v1"; previous="$base/milestone8.1c/evaluation-m8.1b.json" ;;
    */milestone8.1c/checkpoint) name=minilm; data="$base/milestone8.1b/data-v1"; previous="$base/milestone8.1c/evaluation-minilm.json" ;;
  esac
  unshare -Urn "$py" -B training/evaluate_human.py \
    --frozen "$frozen" --native-report "$run/independent-compositional.json" \
    --model "$model" --gate-data "$data" --previous-report "$previous" \
    --output "$run/independent-$name.json" || break
done
```

The model adapter evaluates `independent` by default. For a secondary cohort use `--cohort project_familiar` or `--cohort unsure`, and pass a matching native report and new output path. Never pool them into the independent headline. If `unshare` is unavailable, stop and use the established project's offline environment; do not silently substitute online model loading. All paths refer to previously documented local artifacts; there are no downloads or training steps.

### 6. Interpret results before changing anything

Report the actual number of eligible participants, completed answers, skips, unpresented scenarios, label balance, and annotation procedure. Compare models on identical utterances using raw classification accuracy, per-label metrics, supported-label precision/recall, opposite operations, incorrect raw/gated candidates, and gated coverage. The new adapter reports aggregate and per-participant results. It also reports native label projection and separate native exact typed counts. The existing native report remains authoritative for automatic eligibility and confirmation. A supported classifier candidate is not a fully validated action; a correct native rejection of a missing app may disagree with the classifier reference by design. Do not equate these metrics. Review participant-level differences rather than treating all requests as independent. There is no new acceptance threshold selection in M9.1.

Even zero observed incorrect proposals cannot establish production safety on a small study. If the data inform further development, mark this cohort as development evidence and obtain a new untouched cohort for final evaluation. Do not optimize models or modify the frozen protocol mid-study. Any voice follow-up is M9.2, not part of this typed evaluation.

## Verification status of this additive patch

The participant page was exercised in offline headless Chromium with the HTML content loaded into a blank page. Consent gating, exact-text preservation, skips, partial export, resume, complete export, invalid resume rejection and zero page network requests passed. Direct `file://` navigation was blocked by the test environment's managed browser policy, so opening the downloaded file locally still requires a user smoke test. Fifteen new Python tests passed using the relevant existing utility sources reconstructed from the uploaded M6/M7.1/M8 patches, with mocked native validation and classifier predictions. No real native executable or trained checkpoint was available in the test environment. The actual Rust validation and classifier commands must be checked on the user's existing checkout and frozen local artifacts. No genuine participant data was generated, collected or evaluated. The patch changes only new files inside the experimental workspace and contains no generated datasets or model files.
