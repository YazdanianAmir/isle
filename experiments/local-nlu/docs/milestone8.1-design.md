# Milestone 8.1 design

## Label contract

The input is one stand-alone English utterance. The target is one of 18 sequence labels. A supported label names a requested operation with enough textual evidence to propose it. Application availability, level extraction, typed validation and authorization lie outside this classifier. A named app can receive an app label even if it is absent from the baseline catalog. A bare app name is insufficient.

| Labels | Required evidence |
|---|---|
| `open_app`, `close_app` | A request to launch or quit one named application. |
| `volume_set`, `brightness_set` | A request for an absolute output-volume or display-brightness target in the inclusive range 0–100. An explicit destination overrides direction words, as in “turn it down to 50%” when the property is known. |
| `volume_up`, `volume_down`, `brightness_up`, `brightness_down` | One relative step in an identifiable direction and property. Vague modifiers such as “a little” are compatible with the default step. |
| `dark_on`, `dark_off` | Enable or disable the desktop dark appearance. |
| `dnd_on`, `dnd_off` | Enable or disable desktop Do Not Disturb. The setting name itself does not express prohibition. |
| `screenshot` | Open the screenshot interface, including the conventional “take a screenshot” request. Capturing automatically, editing, finding, or displaying an existing screenshot is outside this action. |
| `lock` | Lock the current desktop session or screen. |
| `unsupported` | A grounded directive outside the action inventory or range. Examples include a specified custom relative change, changing a microphone level, and requesting an existing screenshot file. |
| `non_actionable` | No grounded present request. Includes descriptions, informational questions, reports, quotations, explicit prohibitions and hypothetical conditions. A physical symptom alone is insufficient. |
| `ambiguous` | A directive with conflicting evidence, multiple actions, alternatives, uncertain property or direction, an unmarked relation for a supplied amount, or an ambiguous screenshot/app referent. |
| `missing_parameters` | One bounded operation is clear and its required app name or absolute destination is absent or a placeholder. |

Apply the speech-act boundary first. Then resolve scope and conflicting evidence. Use the missing-parameter label only when the operation is clear. A clear specific but unsupported action falls under `unsupported`. A spoken approximation such as “halfway” can identify an absolute position when bound to the property. Grounded dark appearance and notification preferences require a current requested setting change. Merely reporting an uncomfortable display, bothersome alerts, or a desired eventual result goes under `non_actionable`.

Scope-sensitive examples include “Turn the volume up” (volume_up), “Turn the volume down” (volume_down), both directions “to 50%” (volume_set), and “up by 5%” (unsupported). Explicit negation, a how-to question and a friend's report of the command are non-actionable. The M7.1 volume/brightness mismatch is conflicting evidence. A request to “open the screenshot” has a possible app or image referent. “Show the screenshot” refers to an existing capture unless the interface is made explicit. A number without an absolute or relative relation can require clarification. These examples inform corpus policy. The evaluation tracks historical wording separately.

## Experiment

Use the pinned Google BERT-Tiny encoder with one randomly initialized 18-way sequence-classification head. Fine-tune all parameters on CPU. Select the checkpoint by validation macro F1 with validation loss as the tie-breaker. The starting run uses 64 tokens including special tokens, batch size 32, AdamW at 5e-5 with linear decay, five epochs and seed 81. Detect overlength input before inference and abstain across the whole utterance. Blank input also abstains.

Select a single supported-candidate softmax cutoff on validation only. Sweep observed supported scores and retain the cutoff that yields the most correct supported candidates with zero false or wrong supported candidates on validation. Include a cutoff above the score range to allow complete abstention. Retain raw labels and top scores for all scored examples. Acceptance means retaining the supported label as a candidate for later validation. Explicit negative labels and inputs that cannot be scored still abstain from proposing an action. Scores rank model outputs and have no calibration guarantee.

Measure both raw classification and gated candidate behavior, including separate safety slices. Use the frozen Rust CLI only as a classifier-projection baseline on shared text. Preserve its typed outputs for historical scoring. A legacy projected action is the label of its typed outcome. Rejected speech acts map to non-actionable, compound requests and alternatives to ambiguous, missing parameters to missing_parameters, and unsupported, invalid levels and unknown app outcomes to unsupported. A missing baseline catalog entry limits this comparison. Historical exact typed accuracy remains a separate metric.

Decide on M8.2 using fresh synthetic held-out breadth, historical regression and errors. Independent human evaluation remains later. The experiment neither extracts action parameters nor performs actions.
