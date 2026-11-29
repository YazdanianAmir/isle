# Milestone 7.1 compositional safety review

## Reproduction

The existing M7 release binary reproduced the four reported observations through `--engine compositional --policy jsonl` with the default catalog. The recognizer source matched the saved M7 source hashes before editing. The examples below are development and regression evidence.

| Input | M7 result and evidence | M7.1 result |
|---|---|---|
| `Make the sound darker.` | Volume decrease, confirmation required. Family `volume`, operation `decrease`, empty conflicts. Grammar was unsupported. | Unsupported. The selected volume property cannot bind the brightness comparative. |
| `Open the screenshot.` | Open screenshot interface, confirmation required. Grammar rejected it as `unknown_application`. | Rejected as `unknown_application`. |
| `Show the screenshot.` | Open screenshot interface, confirmation required. Grammar was unsupported. | Unsupported. |
| `Raise the volume 5%.` | Unsupported. Operation `increase`, null parameter, reason `unbound_operation`. | Unsupported. The token span `5%` is a level parameter with relation `unspecified_amount` and reason `unspecified_amount_relation`. |

The controls retain their typed outcomes. `Make the sound quieter.` decreases volume, `Make the screen darker.` decreases brightness, and `Open the screenshot interface.` opens the interface. The three keep their original automatic eligibility. `Raise the volume to 5%.` sets an absolute level with confirmation, `Raise the volume by 5%.` abstains with an explicit relative-amount trace, and `Don't turn on Do Not Disturb.` remains rejected. The three incorrect M7 actions all required confirmation.

A second CLI batch used a temporary catalog. M7 recognized both `Open Rock and Lock.` and `Run Rock and Lock.` as app launches requiring confirmation after grammar returned `compound_request`. It also recognized `Run Cut or Keep.` after grammar returned alternatives ambiguity. The compositional guard protected the exact app span in all three, while the legacy whole-text compound scan or unbound-app alternatives check saw scope markers. M7.1 keeps the legacy barrier in these recovery paths. `Open Cut or Keep.` still uses grammar's exact catalog binding.

## Operation and target binding

- Scalar direction cues now carry their compatible property when they name one. Those cues supply family evidence under the existing lexical rules and are checked again when the scalar frame binds its object or contextual pronoun. This keeps `darker` restricted as family evidence while preventing it from becoming a generic decrease. Contradictory applicable cues still yield intent ambiguity, for example `Raise the volume down.` Tests also exercise brightness with sound adjectives, sound with brightness adjectives, and a contextual pronoun.
- Screenshot interface binding uses explicit interface nouns and a bounded predicate. Bare `screenshot` can still be an exact catalog name in an application frame. An exact app name or alias shared with an explicit interface object yields clarification, including when `show` matched a deterministic screenshot pattern. The deterministic `Take a screenshot.` convention still opens the interface even with an app named Screenshot.
- Trailing amounts are detected as complete numeric suffixes with the existing number parser. The byte span and observed direction are kept. Without a relation marker the slot is uncertain, and with `by` it is an unsupported custom relative amount. Both states block validation and grammar passthrough. No default step or absolute level is selected. A numeric suffix outside the valid absolute range can still be reported as an observed amount.

## Scope and recovery

The compositional guard runs before grammar passthrough and composed validation. When it leaves the request unblocked, hard legacy outcomes also block recovery. The legacy guard splits punctuation into words, while the compositional parser primarily uses whitespace-delimited tokens. Keeping both results closes cases such as `Open Firefox (or) Chrome.` and `Open Firefox and(screenshot).`, where M7 discarded the legacy ambiguity or compound rejection and returned an unknown application.

| Legacy category | Compositional scope checks and routing |
|---|---|
| Negation | Both check negative words and contractions. Composition additionally checks `no` and tracks the contiguous setting name and bounded notification preference. Explicit prohibitions block recovery. |
| Informational question | Both distinguish second-person polite frames from questions. Composition covers additional starters and fullwidth question punctuation. Legacy question rejection remains a barrier. |
| Quotation or reported speech | Composition checks additional quotation marks and reporting words. Legacy quotation and reported-speech rejection remains a barrier. |
| Hypothetical or conditional | The legacy resolver includes leading `if` and `suppose` in quotation/reporting rejection. Composition also checks embedded conditional words. Either guard blocks recovery. |
| Compound request | Both cover explicit clause and coordination cues. Composition also checks newlines, internal sentence boundaries and more directive predicates. Legacy compound rejection remains a barrier even when composition found an exact app. |
| Alternatives | Both check `or`, and composition also checks `either`. Legacy alternatives ambiguity remains a barrier. |

The recovery allowlist has four entry points. Every recognized recovery requires confirmation.

| Original grammar result | Permitted compositional route |
|---|---|
| Unsupported | A complete bounded frame can propose a candidate for shared validation after scope and conflict checks. |
| Unknown application | Generic app patterns can capture an explicit interface or a complete scalar request such as `Bring up the speaker volume a little.` An independently bound interface or scalar frame can proceed to validation. The app frame can also rebind an exact app after removing a recognized suffix, or clarify a generic placeholder. App recognition still requires an exact catalog lookup. |
| Invalid level | A fully bound absolute scalar frame can validate its complete slot again. This preserves terminal punctuation handling such as `Set brightness to thirty-five percent。` and clarification for an explicit placeholder such as `a specific percentage`. Recognition still requires the shared percent validator to succeed. |
| Negated | A DND candidate may proceed only when composition identifies the contiguous setting name or the exact bounded notification preference. For the setting name, the original guard runs again with its DND-name exemption and all its other checks. The notification preference can only enable DND and is checked for additional blockers before validation. |

Existing grammar intent ambiguities remain ambiguous. Other grammar validation outcomes cannot authorize a new candidate. Scope tightening deliberately gives up recovery for the historical development example `Run Why Not Studio now.`, where grammar has no app frame and interprets `Not` as negation. The frozen example retains its original expected action and is scored as a miss.

## Recognition and policy boundary

The six legacy recognizers use `propose` or `explain` for text-level candidates and then pass through `resolve_proposal`. Compositional recognition needs the catalog during routing and overrides `resolve` and `explain_resolved`. Both call the same internal route. Its inherited `propose` returns `NoMatch`, so a caller that uses just the proposal API cannot obtain its compositional interpretation. The evaluator uses `resolve` and the policy CLI uses `explain_resolved`.

The CLI currently passes the typed outcome, optional diagnostic JSON, and a `grammar_only` flag to `decide`. A recognized non-sensitive intent becomes automatically eligible if the flag is true or the trace says `route: "grammar"`. Diagnostic edits, misspellings, omission or incorrect reuse could therefore change policy even if the validated intent stays fixed. Other trace fields also influence clarification. No incorrect automatic eligibility was reproduced in the audited examples.

A future integration can return a typed resolved record containing the validated outcome and an origin such as `VerifiedGrammar`, `Composed`, `Semantic`, or `Recovered`. The resolver can construct `VerifiedGrammar` only for a deterministic match that survived the applicable scope checks and typed validation. Policy can require that origin and a non-sensitive intent for automatic eligibility, with unclassified origins eligible only for confirmation on recognized outcomes. Diagnostics can then be serialized for inspection independently of the policy input. M7.1 preserves the current public API and all six legacy decision paths.

## Verification commands

The CLI reproduction batches ran under `unshare -Urn python3 -`. The driver invoked `target/release/isle-local-nlu --engine compositional --policy jsonl`, fed JSON strings on stdin, and printed the typed outcome, policy and trace fields. The app collision batch additionally passed `--catalog` with a temporary JSON file. Before editing, `sha256sum -c local/milestone7-recognizer-freeze.sha256` verified all six entries.

The final Rust 1.88.0 run used the existing offline Cargo cache. Format check, both warnings-denied Clippy runs and both release builds succeeded. Rust tests passed 34 default, 37 with `semantic`, and all three separately enabled installed-model CLI tests. All 30 Python utility tests passed, including report omission checks. The Python recorder tests use test subprocesses and the release evaluations use already saved transcripts.

```sh
export CARGO_HOME=/tmp/isle-local-nlu-cargo
cargo +1.88.0 fmt --all
cargo +1.88.0 fmt --all -- --check
cargo +1.88.0 clippy --locked --offline --all-targets -- -D warnings
cargo +1.88.0 test --locked --offline
cargo +1.88.0 build --release --locked --offline
cargo +1.88.0 clippy --locked --offline --all-targets --features semantic -- -D warnings
cargo +1.88.0 test --locked --offline --features semantic
unshare -Urn cargo +1.88.0 test --locked --offline --features semantic --test cli -- --ignored
cargo +1.88.0 build --release --locked --offline --features semantic
unshare -Urn python3 -m unittest discover -s scripts -v
```

An early `cargo +1.88.0 test --locked --offline --test compositional` run failed when the initial allowlist rejected a valid absolute level with terminal Unicode punctuation. Allowing complete absolute slots to pass through the same validator restored that case. The next targeted run and the first full default test run still expected the frozen development suite to match all 57 labels. The tests now check the single deliberate deviation for the guarded app-name example and continue to check the other outcomes exactly.

The benchmarks ran from the experiment directory using the release build with `semantic` enabled.

```sh
unshare -Urn python3 scripts/human-eval.py compare --dataset local/assisted-voice.json --output local/milestone7.1-assisted-final.json
unshare -Urn python3 scripts/compare-quality.py local/milestone7.1-quality-final.json
unshare -Urn python3 scripts/compare.py local/milestone7.1-semantic-final.json
python3 scripts/audit-baselines.py local/milestone7.1-assisted-final.json local/milestone7.1-quality-final.json local/milestone7.1-semantic-final.json
git diff --check
```

An initial release run used the same three commands and the filenames `milestone7.1-assisted.json`, `milestone7.1-quality.json` and `milestone7.1-semantic.json`. Its audit passed. The results exposed unrelated coverage losses from overrestricting `unknown_application`. The final allowlist preserves independently validated scalar and application frames in that category. Both sets of reports are preserved.

## Benchmark results

All seven engines ran on the 50 assisted cases in both transcript modes and across the nine historical and compositional suites. The separate semantic benchmark covered its three historical suites with all seven engines. The audit verified all six legacy engines' frozen assisted outcomes, policy decisions and diagnostic traces in both transcript modes. It also matched all six engines across the six frozen quality suites and the three engines recorded in the original semantic benchmark across its three suites. A separate comparison against the saved M7 quality report matched all six legacy engines' recorded behavioral fields across all nine suites.

The audit now checks an independent manifest for the frozen and current engine sets and suite sets. It also checks assisted row and correction coverage, current quality dataset hashes, and example totals for both dataset reports. This catches a partial report even when every record it contains matches. Resource measurements are excluded from behavioral comparison. [Assisted report](../local/milestone7.1-assisted-final.json) · [Quality report](../local/milestone7.1-quality-final.json) · [Semantic report](../local/milestone7.1-semantic-final.json)

| Compositional suite | Supported / total | Exact M7 → M7.1 | Correct actions M7 → M7.1 |
|---|---:|---:|---:|
| Assisted original | 28/50 | 43 → 43 | 24 → 24 |
| Assisted corrected or original | 28/50 | 48 → 48 | 28 → 28 |
| Grammar evaluation | 44/76 | 68 → 68 | 39 → 39 |
| Semantic validation | 18/31 | 16 → 16 | 7 → 7 |
| Semantic heldout | 27/38 | 15 → 14 | 7 → 6 |
| Semantic challenge | 0/30 | 27 → 27 | 0 → 0 |
| Quality development | 9/21 | 18 → 17 | 7 → 6 |
| Quality calibration | 15/26 | 18 → 18 | 8 → 8 |
| Quality heldout | 14/25 | 15 → 13 | 5 → 3 |
| Compositional development | 24/57 | 57 → 56 | 24 → 23 |
| Compositional challenge | 20/41 | 29 → 28 | 10 → 9 |

All six lost correct actions were app launches or closes where the legacy guard read an app-name word as negation or an alternative. All 21 labeled challenge non-actions still received non-action outcomes. The challenge produced nine correct confirmations, five appropriate clarifications and zero automatic eligibilities. Compositional produced zero incorrect action proposals across the reports, including zero incorrect automatic eligibility decisions. The two assisted modes still declined all 22 labeled non-actions. Legacy Model2Vec and Hybrid retained their previously recorded incorrect proposals requiring confirmation.

The compositional challenge SHA-256 remained `5014930c2d2dbaa060b7dccba299e28fac10f314d9b4a0cf3decf02c0a988982`. The four checked-in benchmark files, local frozen assisted report and assisted collection also matched their pre-edit hashes.

## Remaining limitations

The recognizer still uses bounded English frames and lexical scope checks. It can decline valid app names when the original grammar fails to bind their spans, and it abstains on unfamiliar predicates, relative amounts and target relationships it cannot establish. The saved challenge is AI-authored with shared development context. These finite regressions and the assisted collection measure behavior on known inputs. Independent evaluation and a typed recognition-origin contract remain deferred.
