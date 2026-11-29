#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare two evaluations made on identical inputs with their respective frozen gates."""
import argparse
from collections import Counter
from pathlib import Path

from common import digest, read_json, write_json
from metrics import OPPOSITES, ratio


def suites(report):
    for name, group in report["benchmarks"].items():
        if name == "historical":
            for name, result in group.items():
                yield f"historical/{name}", result
        else:
            yield name, group


def compare_group(reference, candidate):
    accuracy = Counter()
    for old, new in zip(reference["predictions"], candidate["predictions"], strict=True):
        if any(old.get(key) != new.get(key) for key in
               ("input", "label", "tags", "legacy_expected", "legacy_typed")):
            raise ValueError("evaluation rows, labels or legacy outcomes differ")
        accuracy[old["predicted_label"] == old["label"], new["predicted_label"] == new["label"]] += 1
    eligible = set().union(*OPPOSITES)
    denominator = sum(row["label"] in eligible for row in reference["predictions"])
    result = {
        "rows": len(reference["predictions"]),
        "paired_accuracy_counts": dict(both=accuracy[True, True], reference_only=accuracy[True, False],
                                       candidate_only=accuracy[False, True], neither=accuracy[False, False]),
    }
    for name, group in (("reference", reference), ("candidate", candidate)):
        raw = group["classification"]
        opposite_count = sum(raw["opposite_confusions"].values())
        result[name] = dict(
            classification={key: raw[key] for key in ("accuracy", "macro_f1", "weighted_f1")},
            opposite_operations=dict(count=opposite_count, eligible=denominator,
                                     rate=ratio(opposite_count, denominator)),
            supported=group["candidate_quality"],
            raw=group["candidates_raw"], gated=group["candidates_frozen"],
        )
    if "legacy_projected" in reference:
        result["legacy"] = {key: reference[key] for key in
                            ("legacy_projected", "legacy_candidates", "legacy_exact_typed") if key in reference}
    return result


def comparison(reference, candidate):
    base, new = dict(suites(reference)), dict(suites(candidate))
    for key in ("shared_dataset_manifest_sha256", "original_test_sha256", "original_evaluation_sha256"):
        if reference["paired_inputs"][key] != candidate["paired_inputs"][key]:
            raise ValueError(f"evaluation inputs differ in {key}")
    if base.keys() != new.keys() or reference["baseline"] != candidate["baseline"]:
        raise ValueError("evaluation suite or legacy baseline differs")
    return {name: compare_group(group, new[name]) for name, group in base.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference", type=Path)
    parser.add_argument("candidate", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.output.exists():
        parser.error("select a new output file")
    summary = comparison(read_json(args.reference), read_json(args.candidate))
    write_json(args.output, dict(schema=1, reference_sha256=digest(args.reference),
                                 candidate_sha256=digest(args.candidate), benchmarks=summary))


if __name__ == "__main__":
    main()
