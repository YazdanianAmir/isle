# Milestone 5 · recognition quality and decision policy

Keep Potion 2M as the local comparison model. On the Milestone 4 test sets, the property check removed both false accepts at the cost of one correct action. Revised hybrid routing recovered three actions on each paraphrase-heavy set compared with the original hybrid. The linear classifier had lower end-to-end coverage than centroids on both sets. A larger embedding model would leave several observed directive and routing failures untouched.

## Where Milestone 4 missed

The raw audit lists every missed expected action and incorrect acceptance for every engine. Each case includes the expected and observed outcomes and the available trace. The trace records the top label and runner-up, score type, threshold, margin, masked frame, extracted spans, directive result, property cue, the result of shared validation on a grounded candidate and, where applicable, the originating grammar outcome. Stages identify the first observable blocker. A misclassified request may have additional blockers under the correct label. The grammar-only engine exposes its final outcome, which sometimes leaves its pattern and validation failures grouped. [Per-request audit and measurements](../benchmarks/quality-comparison.json)

| Milestone 4 engine and set | Wrong label | Directive | Missing level span | Grammar routing or ambiguity | Other pattern or validation |
|---|---:|---:|---:|---:|---:|
| Grammar, historical | — | — | — | — | 7 |
| Grammar, prior fresh | — | — | — | — | 26 |
| Model2Vec, historical | 4 | 3 | 0 | 0 | 0 |
| Model2Vec, prior fresh | 6 | 9 | 1 | 0 | 0 |
| Hybrid, historical | 2 | 3 | 0 | 0 | 0 |
| Hybrid, prior fresh | 6 | 8 | 0 | 7 | 0 |

Standalone Model2Vec selected the correct label on 40/44 historical and 21/27 prior-fresh expected actions. Grounding declined 3/40 and 10/21 of those correct labels, respectively. The prior-fresh grounding failures include indirect or unfamiliar directives, such as “Give me a little more volume,” and one unparsed fractional level, “Turn volume down to a quarter of its maximum.” The trace showed no score-cutoff, margin-cutoff, wrong accepted parameter, or shared-validation failures among these standalone expected-action misses. The latter stages still matter for invalid inputs. The original hybrid masked seven prior-fresh semantic opportunities by returning grammar outcomes, including a literal app name containing “or.” Both Milestone 4 semantic routes accepted the two ambiguous physical requests because the domain check inferred a digital property from the object alone.

## Evidence, routing, and policy

- **Evidence** adds a property predicate to the centroid pipeline. A generic adjustment requires a property word, domain-specific comparative, or property-identifying verb in addition to the existing scope and direction checks. For example, “Raise the monitor brightness” identifies a property, and “Make the display brighter” identifies it via the comparative. “Raise the monitor” supplies an object and direction only. The original numeric binding and shared range checks remain in place. This reduced false acceptance but also deferred “Could you change the display to sixty-eight percent?” A number provides a target level, while the property may still be unstated.
- **Revised hybrid** retains grammar decisions by default. It considers a retry on the coarse negation or alternatives guard and on unknown app resolution. It replaces those outcomes only if an independently grounded complete app or Do Not Disturb request passes shared validation. The app candidate must resolve against the exact supplied catalog. Negation outside the bound app name or the Do Not Disturb setting name survives revalidation, as do true alternatives, invalid levels, and competing app identities. Informational questions, invalid levels, compound-request rejections, and reported commands do not enter this retry path. The revised route recovered “Run Why Not Studio now,” “Shut Cut or Keep down please,” and “Can you switch off Do Not Disturb for me?” from the prior-fresh set. Each goes to confirmation with the policy enabled.
- **Policy** is a dry-run layer over the typed result. Valid grammar matches qualify for automatic eligibility except app closures and screen locking, which require confirmation because they can interrupt work. Every accepted semantic result requires confirmation. Ambiguous, incomplete, or plausible property-ambiguous requests can ask for clarification. Clearly unsupported and rejected results have no confirmation prompt. The CLI supplies the typed action alongside a confirmation question. There is no execution or confirmation follow-through.

A learned label helps rank paraphrases but cannot establish polarity, property, or whether a level is absolute. Exact catalog resolution, numeric interpretation, polarity checks, clause guards and policy belong downstream of the learned label. The existing strict directive pass still rejects many correct labels. A separate learned request-applicability model could reduce dependence on word lists, but would need its own labeled data and evidence requirements. This milestone leaves the original directive rules in place and isolates the stricter property check as a distinct experiment.

## Linear classifier

The development script trains a multinomial logistic head on 64-dimensional masked Potion vectors. It uses the original 64 training rows plus 68 added rows, batch gradient descent and L2 regularization. The artifact stores one weight vector and bias per label. Inference uses Rust dot products, with no training framework dependency. All engines use identical evaluation rows, and the evidence and linear engines have the same property, directive, and validation checks. The linear head had the benefit of more training examples, so the comparison measures the two configurations together and cannot isolate the effect of the learning algorithm. Raw logits and score margins are ranking signals.

A grid on the 26-row calibration split selected a logit floor of 1.5 and margin of 0.05. Selection minimizes wrong accepted actions, maximizes correct actions and uses stricter thresholds as ties. It recovered 12/15 actions with zero incorrect acceptances on calibration. On the new held-out split it chose 13/14 labels correctly, compared with 12/14 for masked centroids. Six of the linear head's correct labels failed directive grounding and two more fell below the score floor. The resulting 5/14 actions trailed the 8/14 from masked centroids with improved evidence. [Training examples](../datasets/quality-training.json) · [Calibration grid](../benchmarks/quality-calibration.json)

## Comparison

Each action count requires the correct intent and parameters. The first three datasets are preserved Milestone 4 snapshots. They are retrospective comparisons. The new held-out examples were authored with Codex after freezing the recognition settings. They deliberately stress novel phrasing and boundary pairs. The grammar's 0/14 on that sample is specific to this selection. The original false accepts also appear in the development regression set. There are no independently authored human requests or Whisper transcriptions in these results.

| Engine | Historical actions / 44 | Prior-fresh actions / 27 | Challenge false accepts / 30 | New held-out actions / 14 |
|---|---:|---:|---:|---:|
| Grammar | 37 | 1 | 0 | 0 |
| Model2Vec | 37 | 11 | 2 | 8 |
| Hybrid | 39 | 6 | 2 | 4 |
| Evidence | 37 | 10 | 0 | 8 |
| Linear | 35 | 4 | 0 | 5 |
| Revised hybrid | 39 | 9 | 0 | 7 |

All six engines declined the six new held-out requests labeled unsupported, with no accepted wrong actions or opposite actions on that set. Full counts for unsupported rejection, exact outcomes, policy, and opposite actions are in the JSON. The stricter engines also declined all 20 unsupported cases on the prior challenge set. No opposite-action errors were observed on the three original snapshots.

On the prior-fresh set the revised hybrid yielded **one correct automatic-eligible action and eight correct confirmation suggestions**. On the historical set it yielded **30 correct automatic-eligible actions and nine correct confirmations**. All seven recognized actions on the new held-out set required confirmation. The two challenge cases that the original hybrid would have suggested as confirmations became clarification requests. The new engines produced no incorrect confirmations or automatic eligibilities on these four sets. One clarification on the prior-fresh set deferred a labeled supported action. The report also counts correct confirmations on requests the grammar had already recognized and marked eligible, which measures possible extra friction without treating those suggestions as wrong intents.

Timing uses the existing evaluator's 20 warm passes in a common Rust 1.88 release build, Fedora Silverblue x86-64, Intel Core i7-12800H, one Rayon thread, tokenizer parallelism disabled. Linux GNU Time measures peak process RSS. The benchmark measures recognition latency, including grounding and validation. It excludes policy emission, CLI JSON output, and model startup. On the historical set, median / P95 were 4.07 / 14.78 µs for grammar, 8.99 / 19.98 µs for Model2Vec, 9.04 / 20.44 µs for improved evidence, 8.96 / 19.94 µs for linear, and 8.38 / 22.81 µs for revised hybrid. The three new engines peaked at 28.7–29.1 MiB RSS. See the machine-readable report for all splits. [Benchmark report](../benchmarks/quality-comparison.json)

## Independently authored contributions

Keep your test file separate from the supplied development, training and calibration data. Use the existing version 1 JSON schema with one `text`, `category`, and typed `expected` outcome per row. Write the intended outcome before running any engine. Use `physical_ambiguity` for cases where a clarification would be appropriate despite an `unsupported` expected recognition. Record the source of the examples separately, including whether they were written by a human or transcribed by Whisper. Leave independently authored evaluation data out of model fitting, configuration selection, and prompt design. The benchmark script accepts an external file as its second argument after the output path. It uses `datasets/grammar-applications.json` as the app catalog. [Example schema](../datasets/quality-heldout.json)

For the next milestone, retain Potion 2M and collect independent examples testing the same property and polarity with several ways of expressing intent. First measure how often the correct label is blocked by directive scope. Consider a contextual transformer only if misclassification of context or word order remains a substantial source of error after that comparison.
