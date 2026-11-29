#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Score a frozen M9.1 cohort with an existing frozen classifier; never fit a gate."""
import argparse
from collections import defaultdict
from pathlib import Path
import sys

from common import ROOT, LABELS, check_frozen_model, digest, read_json
from metrics import score, candidates, candidate_quality

sys.path.insert(0, str(ROOT / "scripts"))
from human_common import save_json, outcome, label as typed_label

COHORTS = ("independent", "project_familiar", "unsure")


def verify_inputs(frozen, cohort, native_report_path):
    manifest = read_json(frozen / "manifest.json")
    if manifest["protocol"] != "isle-m9.1-typed-v1" or cohort not in COHORTS:
        raise ValueError("Invalid M9.1 manifest or cohort")
    typed_name, class_name = f"{cohort}-typed.json", f"{cohort}-classification.json"
    for name in (typed_name, class_name, "catalog.json"):
        if digest(frozen / name) != manifest["files"][name]:
            raise ValueError(f"Frozen input changed: {name}")
    typed = read_json(frozen / typed_name)["examples"]
    cases = read_json(frozen / class_name)
    report = read_json(native_report_path)
    if (report["dataset"]["sha256"] != manifest["files"][typed_name]
            or report["configuration"]["catalog"]["sha256"] != manifest["files"]["catalog.json"]
            or report["configuration"]["binary"]["sha256"] != manifest["native_validation_binary_sha256"]
            or report["pending_rows"] or len(typed) != len(cases) or len(typed) != len(report["rows"])):
        raise ValueError("Native report does not match the frozen dataset, catalog and binary")
    seen, legacy = set(), []
    for index, (case, expected, row) in enumerate(zip(cases, typed, report["rows"], strict=True), 1):
        if (case["case_id"] in seen or case["label"] not in LABELS or case["cohort"] != cohort
                or case["case_id"] != expected["metadata"]["case_id"] or case["text"] != expected["text"]
                or case["legacy_expected"] != expected["expected"] or row["index"] != index or row["case"] != expected):
            raise ValueError(f"Reference or native report row mismatch: {index}")
        seen.add(case["case_id"])
        actual = row["actual"]["compositional"]
        if actual["engine"] != "compositional" or actual["input"] != case["text"]:
            raise ValueError("Unexpected native result")
        legacy.append(outcome(actual))
    if not cases:
        raise ValueError("No scored requests for selected cohort")
    return cases, legacy, report


def project(typed):
    if typed["outcome"] == "recognized":
        return typed_label(typed["intention"])
    if typed["outcome"] == "rejected":
        if typed["reason"] == "compound_request":
            return "ambiguous"
        if typed["reason"] in ("negated", "informational_question", "quoted_or_reported"):
            return "non_actionable"
        return "unsupported"
    return typed["outcome"]


def summary(rows, threshold):
    raw, gated = candidates(rows, 0.0), candidates(rows, threshold)
    return {"classification": score([r["label"] for r in rows], [r["predicted_label"] for r in rows]),
            "raw_candidates": raw, "frozen_candidates": gated,
            "raw_candidate_quality": candidate_quality(raw), "frozen_candidate_quality": candidate_quality(gated),
            "native_label_projection": score([r["label"] for r in rows], [r["native_label"] for r in rows]),
            # Native exact typed scores use typed gold, not the independent classifier label.
            "native_typed": {"count": len(rows),
                "exact": sum(r["native_typed"] == r["legacy_expected"] for r in rows),
                "supported": sum(r["legacy_expected"]["outcome"] == "recognized" for r in rows),
                "correct_supported": sum(r["legacy_expected"]["outcome"] == "recognized" and r["native_typed"] == r["legacy_expected"] for r in rows),
                "incorrect_proposals": sum(r["native_typed"]["outcome"] == "recognized" and r["native_typed"] != r["legacy_expected"] for r in rows)}}


def evaluate(predictor, cases, legacy, threshold):
    rows = []
    groups = defaultdict(list)
    for case, typed in zip(cases, legacy, strict=True):
        prediction = predictor.predict(case["text"])
        if prediction["input"] != case["text"]:
            raise ValueError("Prediction input mismatch")
        row = dict(case, **prediction, native_typed=typed, native_label=project(typed))
        rows.append(row)
        groups[case["participant"]].append(row)
    return {"all": summary(rows, threshold), "by_participant": {k: summary(v, threshold) for k, v in groups.items()},
            "predictions": rows}


def model_hashes(model):
    names = ("model.safetensors", "gate.json", "config.json", "tokenizer.json", "tokenizer_config.json", "special_tokens_map.json", "vocab.txt")
    return {name: digest(model / name) for name in names if (model / name).is_file()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--frozen", type=Path, required=True)
    parser.add_argument("--cohort", choices=COHORTS, default="independent")
    parser.add_argument("--native-report", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--gate-data", type=Path, required=True)
    parser.add_argument("--previous-report", type=Path, required=True,
                        help="Existing M8 evaluation report proving the checkpoint/gate predates M9")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.output.exists() or not args.output.resolve().is_relative_to((ROOT / "local/m9").resolve()):
            raise ValueError("Choose a new report path inside ignored local/m9")
        cases, legacy, native = verify_inputs(args.frozen, args.cohort, args.native_report)
        gate = check_frozen_model(args.model, args.gate_data)
        previous = read_json(args.previous_report)
        if gate["smoke"] or previous["validation_gate"] != gate or previous["checkpoint_sha256"] != gate["checkpoint_sha256"]:
            raise ValueError("Model/gate differs from the preserved M8 report")
        if previous["baseline"]["binary_sha256"] != native["configuration"]["binary"]["sha256"]:
            raise ValueError("Native executable differs from the preserved M8 baseline")
        fingerprints = model_hashes(args.model)
        from model import Predictor, cpu_threads
        cpu_threads(1)
        predictor = Predictor(args.model, gate["threshold"])
        results = evaluate(predictor, cases, legacy, gate["threshold"])
        if fingerprints != model_hashes(args.model):
            raise ValueError("Model files changed during evaluation")
        save_json(args.output, {"schema": 1, "cohort": args.cohort,
            "manifest_sha256": digest(args.frozen / "manifest.json"), "native_report_sha256": digest(args.native_report),
            "previous_report_sha256": digest(args.previous_report), "model_sha256": fingerprints,
            "validation_gate": gate, "threads": 1, "limitations": "Classification candidates are not validated actions. No threshold selection or training performed.", **results})
        overall = results["all"]
        print(f"{args.cohort}: {overall['classification']['count']} requests; raw accuracy {overall['classification']['accuracy']:.1%}; "
              f"gated correct/accepted {overall['frozen_candidates']['correct']}/{overall['frozen_candidates']['accepted']}")
        print(f"Report: {args.output}")
    except (ValueError, KeyError, TypeError, OSError, RuntimeError) as error:
        parser.exit(1, f"Error: {error}\n")


if __name__ == "__main__":
    main()
