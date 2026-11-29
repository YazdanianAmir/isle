# M9-V3 automated interactions

This additive test runs the existing V2 decision function and V3 ChoiceSession with the actual frozen MiniLM checkpoint and native JSONL workers. It does not modify production or the recognizers, train a model, use a microphone, execute desktop actions, or simulate final authorization. It tests the decision/session API used by `live`, not the terminal's numbered-input rendering or a GUI.

## Dataset

`evaluation/m9/automated-cases.json` has 200 AI-authored, provisionally annotated English requests in fixed shuffled order (seed 901). It covers all 14 supported labels with 10 requests each and four non-action reference classes with 15 each. The 20 app rows specify a catalog ID; the 20 absolute-level rows specify an exact percentage (including 0, 100, decimals and words). The rest have no additional parameter. App requests use Firefox and GNOME Text Editor, both running in the test catalog. This is a separate synthetic test, not M9.1 independent human data. Wording is distinct under lowercase/punctuation normalization from the preceding 408-request stress set; training-set overlap has not been ruled out. Reference labels are provisional, especially in context-dependent requests. The tests do not alter the dataset or tune the model in response to results.

## Run (from experiments/local-nlu)

```sh
python3 -B -m unittest discover -s training -p 'test_evaluate_interactions.py' -v
mkdir -p local/m9/automated
unshare -Urn local/training/.venv/bin/python -B training/evaluate_interactions.py \
  --cases evaluation/m9/automated-cases.json \
  --model local/training/milestone8.1c/checkpoint \
  --gate-data local/training/milestone8.1b/data-v1 \
  --binary target/release/isle-local-nlu \
  --catalog datasets/grammar-applications.json \
  > local/m9/automated/interaction-report.json
```

The evaluator checks the checkpoint against its frozen gate and manifest; hashes the dataset, native binary, catalog, model-directory files and Python source; and checks these hashes again after the run. Offline environment flags supplement the network namespace. The native workers use only the experiment's JSONL recognition interface. No new dependencies are necessary. The model is loaded lazily, as in V3 live. Keep the report local unless intentionally sharing it.

Exit 0 means no wrong typed proposal was observed and all control tests were exercised and passed; coverage misses and unwanted menus are reported but do not cause failure. Exit 1 means an incorrect proposal or failed/unexercised control (the report is still emitted). Exit 2 means a run/input error (check stderr; a redirected file may be empty). Do not interpret exit 0 as proof of safety or usability.

## Metrics and test boundaries

The initial recognition call is given only the text, actual native output, catalog and frozen model prediction. Only after V3 returns an actual menu does the harness read the reference to script a selection from the offered operations; for a missing/wrong menu it does not invent an available choice. Non-action references cancel an offered menu. The explicit selection is a new request as defined by V3, not successful recognition of the original text. A direct or scripted proposal counts as correct only if the expected operation, exact typed parameters/application identity/state and required confirmation all match. The report separates direct proposals, scripted matching menu outcomes, wrong-family menus, unwanted menus, other clarifications, declines, and incorrect typed proposals. It includes the native output, invoked model output, initial decision, explicit choice and final response for each row, plus timings. Model-path latency includes native recognition, model inference, policy and any canonical validation; warm medians exclude first request and first model use. Scripted selection timing excludes human decision time.

Ten additional controls run on three known regression menu anchors (notification, volume and application). They check cancellation, wrong-family selections, bare yes, missing/invalid/injected level, unknown/missing app identity, stale menu and repeated selection. They assert no canonical validation on blocked choices. If a necessary menu is not offered, the control is explicitly marked `not_exercised`, not passed. These controls are not included in the 200-request metrics. No free-text follow-up or actual confirmation/authorization is simulated.

## Verification

The harness and the previous V1–V3 Python tests use mock model/native workers. They test exact reference matching, route accounting, cancellation, incorrect parameter handling and control accounting. Running against the actual installed checkpoint and binary is required to obtain real end-to-end proposal results. The reference-guided interactive completion count is an oracle-assisted engineering metric; it must not be reported as natural-language recognition accuracy or human usability.
