#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure family and operation errors from the saved M8.1c predictions."""
import argparse
from collections import Counter
from pathlib import Path
from statistics import median

from common import LABELS, LOCAL, SUPPORTED, digest, read_json, write_json
from compare_reports import comparison, suites
from metrics import OPPOSITES, SLICES, ratio

FAMILIES = {
    "application": ("open_app", "close_app"),
    "volume": ("volume_set", "volume_up", "volume_down"),
    "brightness": ("brightness_set", "brightness_up", "brightness_down"),
    "dark_mode": ("dark_on", "dark_off"),
    "dnd": ("dnd_on", "dnd_off"),
    "screenshot": ("screenshot",),
    "screen_lock": ("lock",),
}
FAMILY = {label: family for family, labels in FAMILIES.items() for label in labels}
NO_FAMILY = "no_supported_family"
UNSCORED = "unscored"
GOLD_FAMILIES = (*FAMILIES, NO_FAMILY)
TAG_SLICES = (*SLICES, "absolute", "relative", "missing")
GROUNDING_REASONS = ("unknown_application", "application_not_running", "invalid_level",
                     "level_out_of_range")
EVAL_ONLY = ("train", "validation", "fresh_synthetic_without_app_actions", "m8.1_opposite_errors")


def family_of(label):
    return UNSCORED if label is None else FAMILY.get(label, NO_FAMILY)


def over(count, total):
    return dict(count=count, total=total, rate=ratio(count, total))


def family_summary(rows):
    matrix = {family: dict.fromkeys((*GOLD_FAMILIES, UNSCORED), 0) for family in GOLD_FAMILIES}
    label_pairs = Counter((r["label"], r["predicted_label"]) for r in rows)
    for (gold, guess), count in label_pairs.items():
        matrix[family_of(gold)][family_of(guess)] += count
    per_family = {}
    for family in GOLD_FAMILIES:
        correct = matrix[family][family]
        per_family[family] = dict(
            precision=over(correct, sum(row[family] for row in matrix.values())),
            recall=over(correct, sum(matrix[family].values())),
        )
        if family in FAMILIES:
            per_family[family]["operation_given_family"] = over(
                sum(label_pairs[label, label] for label in FAMILIES[family]), correct)

    supported = sum(sum(matrix[family].values()) for family in FAMILIES)
    family_correct = sum(matrix[family][family] for family in FAMILIES)
    operation_correct = sum(label_pairs[label, label] for label in SUPPORTED)
    exact = sum(label_pairs[label, label] for label in LABELS)
    fixable = family_correct - operation_correct
    non_actions = matrix[NO_FAMILY]
    unscored = sum(matrix[family][UNSCORED] for family in FAMILIES)
    return dict(
        family_accuracy=over(family_correct + non_actions[NO_FAMILY], len(rows)),
        supported_family_accuracy=over(family_correct, supported),
        per_family=per_family, confusion=matrix,
        operation_given_family=over(operation_correct, family_correct),
        supported_errors=dict(
            wrong_operation_same_family=fixable,
            wrong_supported_family=sum(matrix[gold][guess] for gold in FAMILIES
                                       for guess in FAMILIES if gold != guess),
            guessed_no_supported_family=sum(matrix[gold][NO_FAMILY] for gold in FAMILIES),
            unscored=unscored,
        ),
        false_supported_non_action=over(sum(non_actions[f] for f in FAMILIES), sum(non_actions.values())),
        exact_label_accuracy=over(exact, len(rows)),
        oracle_label_accuracy=over(exact + fixable, len(rows)),
        oracle_supported_recall=over(family_correct, supported),
        label_confusion={gold: {guess or UNSCORED: n for (actual, guess), n in label_pairs.items()
                                if actual == gold} for gold in LABELS},
        opposites={f"{left}/{right}": dict(
            left_as_right=label_pairs[left, right], right_as_left=label_pairs[right, left])
            for left, right in OPPOSITES},
    )


def score_availability(rows):
    complete = [r for r in rows if len(r["top_candidates"]) == len(LABELS)
                and {s["label"] for s in r["top_candidates"]} == set(LABELS)]
    top1_correct = summed_correct = different = 0
    for row in complete:
        masses = dict.fromkeys(GOLD_FAMILIES, 0.0)
        for candidate in row["top_candidates"]:
            masses[family_of(candidate["label"])] += candidate["score"]
        gold = family_of(row["label"])
        top = family_of(row["predicted_label"])
        summed = max(masses, key=masses.get)
        top1_correct += top == gold
        summed_correct += summed == gold
        different += summed != top
    return dict(saved_scores_per_row=dict(Counter(len(r["top_candidates"]) for r in rows)),
                complete_rows=len(complete), top1=over(top1_correct, len(complete)),
                summed=over(summed_correct, len(complete)), different_predictions=different)


def dnd_rows(rows):
    details = []
    for row in rows:
        if row["label"] in FAMILIES["dnd"]:
            scores = {x["label"]: x["score"] for x in row["top_candidates"]}
            margin = (scores["dnd_on"] - scores["dnd_off"]
                      if scores.keys() >= {"dnd_on", "dnd_off"} else None)
            details.append(dict(text=row["input"], corpus_family=row.get("family"), gold=row["label"],
                                predicted=row["predicted_label"], scores=scores, on_minus_off=margin,
                                accepted=not row["abstained"]))
    return details


def subset_summary(rows):
    return {key: value for key, value in family_summary(rows).items()
            if key in ("family_accuracy", "operation_given_family", "exact_label_accuracy",
                       "false_supported_non_action", "supported_errors", "label_confusion")}


def diagnose(report):
    groups, failures = {}, []
    accepted = evaluation_rows = 0
    for name, group in suites(report):
        rows = group["predictions"]
        result = family_summary(rows)
        result["class_scores"] = score_availability(rows)
        result["tag_slices"] = {tag: subset_summary(tagged) for tag in TAG_SLICES
                                if (tagged := [r for r in rows if tag in r["tags"]])}
        result["grounding_slices"] = {
            reason: subset_summary(tagged) for reason in GROUNDING_REASONS
            if (tagged := [r for r in rows if r.get("legacy_expected", {}).get("reason") == reason])
        }
        groups[name] = result
        if name in EVAL_ONLY:
            continue
        evaluation_rows += len(rows)
        for row in rows:
            if row["abstained"]:
                continue
            accepted += 1
            if row["label"] != row["predicted_label"]:
                failures.append(dict(suite=name, text=row["input"], gold=row["label"],
                                     predicted=row["predicted_label"], score=row["score"],
                                     tags=row["tags"], legacy_typed=row.get("legacy_typed"),
                                     legacy_expected=row.get("legacy_expected")))
    details = dnd_rows(report["benchmarks"]["fresh_synthetic_test"]["predictions"])
    margins = [r["on_minus_off"] for r in details if r["gold"] == "dnd_off"
               and r["predicted"] == "dnd_on" and r["on_minus_off"] is not None]
    return dict(suites=groups, evaluated_gate_rows=evaluation_rows, gated_accepted=accepted,
                gated_failures=failures, test_dnd_rows=details,
                dnd_off_to_on_score_gap=dict(count=len(margins), minimum=min(margins, default=None),
                                             median=median(margins) if margins else None,
                                             maximum=max(margins, default=None)))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--reports", type=Path, default=LOCAL / "milestone8.1c")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("use a new output file")

    paths = {model: args.reports / f"evaluation-{model}.json" for model in ("m8.1", "m8.1b", "minilm")}
    reports = {model: read_json(path) for model, path in paths.items()}
    for model in ("m8.1", "m8.1b"):
        comparison(reports[model], reports["minilm"])
    write_json(args.output, dict(
        schema=1, families=FAMILIES, no_supported_family=list(LABELS[len(SUPPORTED):]),
        source_sha256={model: digest(path) for model, path in paths.items()},
        gate_aggregate_excludes=EVAL_ONLY,
        oracle="Correct only wrong operations on correctly predicted supported families. "
               "The oracle uses gold labels and leaves all other raw predictions untouched.",
        models={model: diagnose(report) for model, report in reports.items()},
    ))


if __name__ == "__main__":
    main()
