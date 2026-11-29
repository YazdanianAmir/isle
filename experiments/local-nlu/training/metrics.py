# SPDX-License-Identifier: GPL-3.0-or-later
"""Classification and selective supported-candidate scoring."""
from collections import Counter

from common import LABELS, SUPPORTED

OPPOSITES = (
    ("open_app", "close_app"), ("volume_up", "volume_down"),
    ("brightness_up", "brightness_down"), ("dark_on", "dark_off"), ("dnd_on", "dnd_off"),
)
SLICES = ("negated", "informational", "reported", "hypothetical", "conflict",
          "alternatives", "compound", "unsupported_related", "screenshot_referent", "long")
UNSCORED = "unscored"


def ratio(numerator, denominator):
    return numerator / denominator if denominator else None


def score(actual, predicted):
    matrix = {label: dict.fromkeys((*LABELS, UNSCORED), 0) for label in LABELS}
    for gold, guess in zip(actual, predicted, strict=True):
        matrix[gold][guess or UNSCORED] += 1
    per_label = {}
    for label, row in matrix.items():
        tp = row[label]
        count = sum(row.values())
        selected = sum(other[label] for other in matrix.values())
        per_label[label] = dict(
            precision=ratio(tp, selected) or 0.0, recall=ratio(tp, count) or 0.0,
            f1=ratio(2 * tp, selected + count) or 0.0, support=count,
        )
    represented = [item for item in per_label.values() if item["support"]]
    opposites = {f"{left}/{right}": matrix[left][right] + matrix[right][left]
                 for left, right in OPPOSITES}
    return {
        "count": len(actual), "accuracy": ratio(sum(matrix[label][label] for label in LABELS), len(actual)),
        "macro_f1": ratio(sum(item["f1"] for item in represented), len(represented)),
        "weighted_f1": ratio(sum(item["f1"] * item["support"] for item in represented), len(actual)),
        "unscored": sum(row[UNSCORED] for row in matrix.values()),
        "opposite_confusions": opposites, "per_label": per_label, "confusion_matrix": matrix,
    }


def candidates(rows, threshold):
    totals, slices = Counter(), {}
    for row in rows:
        gold, label, confidence = row["label"], row["predicted_label"], row["score"]
        actionable = gold in SUPPORTED
        accepted = label in SUPPORTED and confidence >= threshold
        correct = accepted and gold == label
        totals["actionable"] += actionable
        totals["non_action"] += not actionable
        totals["accepted"] += accepted
        totals["accepted_actionable"] += accepted and actionable
        totals["correct"] += correct
        totals["false_supported_non_action"] += accepted and not actionable
        totals["wrong_supported_actionable"] += accepted and actionable and not correct
        for name in set(row["tags"]) & set(SLICES) | ({gold} if not actionable else set()):
            group = slices.setdefault(name, Counter())
            group["count"] += 1
            group["non_action"] += not actionable
            group["supported_candidate"] += accepted
            group["false_supported"] += accepted and not actionable
    total = len(rows)
    return {
        **totals, "count": total, "abstained": total - totals["accepted"],
        "coverage": ratio(totals["accepted"], total),
        "abstention_rate": ratio(total - totals["accepted"], total),
        "accuracy_at_coverage": ratio(totals["correct"], totals["accepted"]),
        "supported_action_coverage": ratio(totals["accepted_actionable"], totals["actionable"]),
        "correct_supported_action_coverage": ratio(totals["correct"], totals["actionable"]),
        "false_supported_rate_on_non_actions": ratio(totals["false_supported_non_action"], totals["non_action"]),
        "wrong_supported_rate_on_actionable": ratio(totals["wrong_supported_actionable"], totals["actionable"]),
        "slices": {name: dict(counts, false_supported_rate=ratio(counts["false_supported"], counts["non_action"]))
                   for name, counts in sorted(slices.items())},
    }


def freeze_threshold(rows):
    """Retain the most correct validation candidates with zero observed errors."""
    cutoffs = sorted({0.0, 1.000001} | {row["score"] for row in rows
                                         if row["predicted_label"] in SUPPORTED})
    curve = [dict(threshold=cutoff, **candidates(rows, cutoff)) for cutoff in cutoffs]
    eligible = [point for point in curve if not (point["false_supported_non_action"]
                                                  or point["wrong_supported_actionable"])]
    chosen = max(eligible, key=lambda point: (point["correct"], -point["threshold"]))
    return chosen, curve


def confidence_groups(rows):
    """Describe raw supported scores by correctness without assuming calibration."""
    groups = {"correct_supported": [], "wrong_supported_action": [], "supported_on_non_action": []}
    for row in rows:
        gold, predicted = row["label"], row["predicted_label"]
        if predicted not in SUPPORTED:
            continue
        if predicted == gold:
            name = "correct_supported"
        elif gold in SUPPORTED:
            name = "wrong_supported_action"
        else:
            name = "supported_on_non_action"
        groups[name].append(row["score"])
    result = {}
    for name, values in groups.items():
        bins = [0] * 10
        for value in values:
            bins[min(int(value * 10), 9)] += 1
        result[name] = {"count": len(values), "bins": bins}
    return result


def candidate_quality(summary):
    """Use exact supported-operation matches for precision and recall."""
    return dict(precision=ratio(summary["correct"], summary["accepted"]),
                recall=ratio(summary["correct"], summary["actionable"]),
                incorrect=summary["false_supported_non_action"] + summary["wrong_supported_actionable"])
