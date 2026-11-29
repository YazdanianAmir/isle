# Manual testing

## Volume adjustment · 2026-11-29

The user independently encountered “Raise the volume by 5 percent.” ChatGPT suggested the other five requests to diagnose it. All six are known development diagnostics. The original log at `/tmp/isle-volume-tests.log` included all five semantic and hybrid engines. Grammar had failed at startup because the invocation included a model option. The rerun below supplies model options only to semantic engines. All 30 logged outcomes, decision statuses and diagnostics matched the rerun.

| # | Request | Intended operation | Grammar | Model2Vec | Hybrid | Evidence | Linear | Hybrid-v2 |
|---|---|---|---|---|---|---|---|---|
| 1 | Raise the volume | `Volume(Increase)` | Auto | Confirm | Auto | Confirm | Confirm | Auto |
| 2 | Increase the volume | `Volume(Increase)` | Auto | Unsupported | Auto | Unsupported | Unsupported | Auto |
| 3 | Raise the volume to 50 percent | `Volume(Set { level: 50 })` | Unsupported | Unsupported | Unsupported | Unsupported | Unsupported | Unsupported |
| 4 | Raise the volume by 5 percent | Volume increase with amount 5% (outside the current type) | Unsupported | Unsupported | Unsupported | Unsupported | Unsupported | Unsupported |
| 5 | Lower the volume by 5 percent | Volume decrease with amount 5% (outside the current type) | Unsupported | Unsupported | Unsupported | Unsupported | Unsupported | Unsupported |
| 6 | Set the volume to 5 percent | `Volume(Set { level: 5 })` | Auto | Confirm | Auto | Confirm | Confirm | Auto |

Auto and Confirm both returned the typed intent in the third column. They mean automatic eligibility and confirmation required, respectively. Unsupported returned no typed intent and an unsupported dry-run decision. Runs proposed zero wrong actions. The hybrid engines used the grammar route for rows 1, 2 and 6, so those rows have no hybrid classifier score. Grammar alone emits the final outcome without numeric spans or a classifier trace.

| # | Extracted numeric span on semantic route | Semantic stage | Model2Vec and Evidence (cosine) | Linear (raw logit) |
|---|---|---|---|---|
| 1 | — | `validation` passed | `volume_up` 0.717523 / `volume_set` 0.668831 | `volume_up` 1.969461 / `unsupported` 1.733327 |
| 2 | — | `level_span` | `volume_set` 0.765760 / `volume_up` 0.740560 | `volume_set` 2.209126 / `volume_up` 2.064478 |
| 3 | 50 percent | `directive` | `volume_set` 0.802793 / `volume_up` 0.699702 | `volume_set` 2.299328 / `volume_up` 1.778059 |
| 4 | 5 percent | `directive` | `volume_set` 0.806041 / `volume_up` 0.703781 | `volume_set` 2.293902 / `volume_up` 1.774017 |
| 5 | 5 percent | `directive` | `volume_set` 0.839531 / `volume_down` 0.675461 | `volume_set` 2.704597 / `volume_down` 1.810585 |
| 6 | 5 percent | `validation` passed | `volume_set` 0.891259 / `volume_up` 0.565346 | `volume_set` 3.061484 / `volume_up` 1.063441 |

Scores are top label followed by runner-up. Hybrid and Hybrid-v2 had the same cosine results and stages on rows 3–5. Cosines measure similarity in the embedding space. Linear logits are unnormalized classifier outputs with a different scale. All semantic traces had a null application span.

The grammar compensated for the wrong top label on row 2. The correct label and extracted number on row 3 were insufficient to pass directive grounding, making it a recognition miss on an available capability. Rows 4 and 5 supplied extractable numbers but ranked as absolute set requests and failed directive grounding. Declining these avoided proposing a different operation. The experimental type and Isle action contract both offer absolute settings and fixed relative steps. A fixed step changes volume or brightness by 10 percentage points, subject to the property's bounds. Neither representation offers a caller-supplied relative amount. [Experimental intent](../src/intent.rs) · [Isle action inventory](architecture.md#shell-dispatched-actions-34) · [Shell handlers](../../../gnome-extension/src/voice.js)

Run from `experiments/local-nlu` after building the semantic release binary. This uses the frozen configuration, pinned Potion artifact and benchmark application catalog. Add `--json` to print the full machine-readable traces.

```sh
for request in \
  'Raise the volume' \
  'Increase the volume' \
  'Raise the volume to 50 percent' \
  'Raise the volume by 5 percent' \
  'Lower the volume by 5 percent' \
  'Set the volume to 5 percent'
do
  python3 scripts/human-eval.py compare --text "$request"
done
```

For later sessions, append the date, provenance, configuration, expected and observed outcomes, and the reproduction command. Keep personally authored evaluation data in the local collector until the independent baseline is recorded.
