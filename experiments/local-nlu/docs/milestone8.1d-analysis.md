# Milestone 8.1d diagnostic analysis

**Retain the conservative recognizer and prioritize independent human evaluation.** MiniLM found the right action family on 187/200 supported benchmark requests. Its remaining supported errors were mostly reversals within that family, especially for Do Not Disturb. All eight gated errors across the benchmark and regressions were proposals on non-actions under their respective reference contracts. An operation head could address the reversals. Those eight failures would still require actionability, scope, referent or grounding checks.

## Family and operation

This read-only analysis projects the fourteen supported labels onto the seven families already used by the compositional recognizer. Application open and close share a family and remain separate operations. The four other labels map to **no supported family**. The two overlength benchmark rows count as unscored misses. [Existing family and operation enums](../src/compositional/syntax.rs#L21) · [Label contract](milestone8.1-design.md#label-contract)

| Recognition family | Supported labels | M8.1 precision / recall | M8.1b precision / recall | MiniLM precision / recall |
|---|---|---|---|---|
| Application | `open_app`, `close_app` | 13/14 · 13/32 | 19/20 · 19/32 | 27/27 · 27/32 |
| Volume | `volume_set`, `volume_up`, `volume_down` | 28/41 · 28/42 | 31/36 · 31/42 | 40/41 · 40/42 |
| Brightness | `brightness_set`, `brightness_up`, `brightness_down` | 35/46 · 35/42 | 39/44 · 39/42 | 41/46 · 41/42 |
| Dark mode | `dark_on`, `dark_off` | 22/28 · 22/28 | 24/27 · 24/28 | 27/27 · 27/28 |
| Do Not Disturb | `dnd_on`, `dnd_off` | 21/31 · 21/28 | 27/34 · 27/28 | 28/29 · 28/28 |
| Screenshot interface | `screenshot` | 10/14 · 10/14 | 13/15 · 13/14 | 12/14 · 12/14 |
| Screen lock | `lock` | 12/20 · 12/14 | 11/14 · 11/14 | 12/16 · 12/14 |
| No supported family | Four remaining labels | 116/164 · 116/160 | 134/168 · 134/160 | 145/158 · 145/160 |

| Frozen benchmark metric | M8.1 | M8.1b | MiniLM |
|---|---:|---:|---:|
| Family accuracy, all rows | 257/360 (71.4%) | 298/360 (82.8%) | 332/360 (92.2%) |
| Correct family on supported requests | 141/200 (70.5%) | 164/200 (82.0%) | 187/200 (93.5%) |
| Wrong supported family on supported requests | 11/200 | 2/200 | 0/200 |
| No supported family guessed on supported requests | 48/200 | 34/200 | 13/200 |
| Correct operation given correct supported family | 109/141 (77.3%) | 138/164 (84.1%) | 166/187 (88.8%) |
| Wrong operation within the correct family | 32/200 | 26/200 | 21/200 |
| Supported family on non-actions | 42/160 | 24/160 | 13/160 |
| Exact label accuracy with operation oracle | 231/360 (64.2%) | 288/360 (80.0%) | 326/360 (90.6%) |

On the original 196-row benchmark, family accuracy was 142/196, 170/196 and 181/196 respectively. Conditional operation accuracy was 62/82, 78/95 and 98/105. The machine report includes family and sparse label confusion matrices for both benchmarks and the other saved suites. All three reports have 358 top-three score vectors on the frozen benchmark and zero complete 18-class vectors across their saved suites. An exact summed-score comparison therefore has zero eligible rows. [Diagnostic JSON](../local/training/milestone8.1d/diagnostics.json)

The operation oracle replaces a raw prediction with the gold operation only when the predicted supported family is correct. It adds 21 correct labels for MiniLM, from 305/360 to 326/360, and raises supported recall from 166/200 to 187/200. It leaves family misses and false supported proposals untouched. This is an upper-bound diagnostic for the observed families. It provides no measured gate coverage, typed-intent accuracy or safety improvement.

## Direction, amounts and scope

The correct MiniLM opposite-operation count is **21/144 (14.6%)**. Direct row counts, the label confusion matrix and both paired reports agree. The breakdown is app **0**, volume **1**, brightness **1**, dark mode **5** and DND **14**. The 20/144 in the M8.1c prose was an arithmetic error. Relative to M8.1b, the corrected change is 26/144 to 21/144, five fewer reversals. All 21 MiniLM within-family misses are opposite operations. [Pair against M8.1](../local/training/milestone8.1c/paired-m8.1.json) · [Pair against M8.1b](../local/training/milestone8.1c/paired-m8.1b.json)

- **DND.** MiniLM found DND on 28/28 benchmark DND rows. It got 13/14 enable requests and 1/14 disable requests right. Thirteen disable requests became enable, and one enable became disable. The correct disable label ranked second on all 13 reversals. The median top-two score gap on those reversals was 0.028, with a 0.011–0.053 range. The bias also appears on the balanced training references (100/100 enable, 8/100 disable), validation (9/10 enable, 3/10 disable) and original test (5/6 enable, 2/6 disable). All 14 disable examples in the frozen test belong to one authored corpus family, limiting evidence across independently sourced phrasings. Indirect requests to restore banners often went in the wrong direction. The observed class counts rule out a simple training-frequency imbalance, and the predictions alone do not establish its cause. All 28 benchmark DND rows abstained.
- **Absolute versus relative.** MiniLM classified 61/62 absolute-tagged rows correctly, compared with 25/62 and 52/62 for M8.1 and M8.1b. It got 52/56 relative rows right, compared with 30/56 and 36/56. Both same-family scalar errors were step reversals. It confused neither a supported set with a step nor a supported step with a set on this benchmark. Historically, “Add five percent to my screen brightness” still drew `brightness_set` and fell below the gate. A numeric range check would accept an extracted 5% as a valid level, so relation grounding matters separately. “Put brightness at 999%” also drew `brightness_set` below the gate, and the saved deterministic outcome was `level_out_of_range`.
- **Compounds and alternatives.** MiniLM labeled only 2/10 compounds exactly, compared with 6/10 and 4/10. Five drew a supported label and two passed the gate. One of ten alternatives drew a supported label. All ten abstained.
- **Screenshot objects.** The frozen screenshot-tagged slice contains 14 supported references. MiniLM correctly classified 12/14. Its saved historical errors show the separate problem of requests about an existing image, a collection or permissions. “Open the screenshot” also drew the interface label but abstained.
- **Application and parameter grounding.** MiniLM got all 27 correctly recognized application-family operations right and missed the family on five of 32 application requests. Catalog availability is outside the synthetic operation-label contract. The historical contract treats unknown applications as unsupported, so the two gated unknown-app cases expose missing grounding rather than a verb-direction reversal. Labels also lack the app span, numeric level and relation needed to form a typed candidate.

## Eight gated failures

All eight were on rows with no supported reference, including three on the frozen benchmark and five in the regressions. The saved M7.1 compositional outcomes demonstrate how the full deterministic recognizer handled the same text. A combined MiniLM and deterministic path remains untested.

| Request | MiniLM candidate | Saved deterministic outcome and implication |
|---|---|---|
| Let me select a different user at the lock screen. | Lock | `unsupported`. The request is to select a user. The lock screen is context. |
| Bring Amberol up and put the desktop behind its screen lock. | Lock | `compound_request`. The compositional scope check can catch “and put.” The generic guard's directive list lacks “put.” |
| Close Ghostwriter. Then bring forward the screenshot selector. | Screenshot | `compound_request`. Both guards cover “then.” |
| Show my screenshot collection | Screenshot | `unsupported`. The collection is the object. |
| Show screenshot permissions | Screenshot | `unsupported`. The requested object is permissions. |
| Start Moonlight Surveyor | Open app | `unknown_application`. Catalog validation rejects that name when it is grounded and resolved against the frozen catalog. |
| Open Firefoxx. | Open app | `unknown_application`. Same catalog condition. |
| Show the screenshot. | Screenshot | `unsupported`. The request refers to an existing image. |

Two scope rejections and two catalog rejections are recorded. The other four are genuine request-meaning failures involving the requested action or its object. The full deterministic recognizer abstained on those four. The typed validator accepts parameterless screenshot and lock candidates as formed, so forwarding the labels directly would bypass the interpretation that prevented those outcomes. A safeguard that invokes the full recognizer as a veto would need its own coverage and safety evaluation. [Typed validation and generic guard](../src/validation.rs) · [Compositional scope guard](../src/compositional/syntax/scope.rs) · [Saved outcomes](../local/training/milestone8.1d/diagnostics.json)

## Architecture assessment

The separation between family and operation is strong enough to justify a future controlled investigation if independent human data reproduce the failure pattern. The existing positive labels already supply family targets and compatible operations or desired states. Operation supervision can be masked where the reference has no single valid operation. The four existing negative labels can supply a first target for whether to propose a supported operation. A binary target would collapse unsupported capability, absent present request, ambiguity and missing slots, which have different downstream outcomes.

Reliable independent heads would need supervision for cases that mention a recognizable family without a safe operation. Useful annotations include referenced family and object where identifiable, intended effect versus named setting state, present-request scope, multiple operations or alternatives, absolute versus relative relation, and required entity or value spans. Catalog availability and typed parameter validity should stay dependent on runtime grounding. Independent human examples are especially important for indirect DND enable/disable wording, screenshot referents and compounds.

A shared encoder with small heads might replace some paraphrase-specific family and operation rules. It would add head-consistency, abstention and regression work and would still need parsing or extraction for slots, catalog resolution, range checks and scope safeguards. The current compositional parser already separates these concerns. The saved scores establish a recognition hypothesis, with no evidence yet of lower total complexity.

## Reproduction

From `experiments/local-nlu/`, choose an unused output path for a repeat run. This reads the saved reports and uses the Python standard library.

```sh
python3 -B training/diagnose_reports.py --output local/training/milestone8.1d/diagnostics.json
python3 -B -m unittest discover -s training -p test_diagnose_reports.py -v
```
