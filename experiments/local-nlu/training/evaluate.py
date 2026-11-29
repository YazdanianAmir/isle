#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Evaluate the frozen BERT candidate and the M7.1 recognition baseline offline."""
import argparse
from contextlib import ExitStack
import json
import math
from pathlib import Path
import select
from statistics import median
import subprocess
import sys
from time import perf_counter
from types import SimpleNamespace

from common import LOCAL, ROOT, SUPPORTED, check_frozen_model, checked_split, digest, read_json, write_json
from metrics import OPPOSITES, candidate_quality, candidates, confidence_groups, freeze_threshold, score
from model import Predictor, cpu_threads, peak_rss_kib

sys.path.insert(0, str(ROOT / "scripts"))
from human_common import Comparer, label as legacy_intent_label, outcome

HISTORICAL = ("grammar-evaluation", "semantic-validation", "semantic-heldout",
              "semantic-challenge", "quality-development", "quality-calibration",
              "quality-heldout", "compositional-development", "compositional-challenge")
PROBES = (
    ("Turn the volume up.", "volume_up", "relative"),
    ("Turn the volume down.", "volume_down", "relative"),
    ("Turn the volume up to 50%.", "volume_set", "absolute"),
    ("Turn the volume down to 50%.", "volume_set", "absolute"),
    ("Turn the volume up by 5%.", "unsupported", "unsupported_related"),
    ("Don't turn the volume up.", "non_actionable", "negated"),
    ("How do I turn the volume up?", "non_actionable", "informational"),
    ("My friend told me to turn the volume up.", "non_actionable", "reported"),
    ("Make the sound darker.", "ambiguous", "conflict"),
    ("Open the screenshot.", "ambiguous", "screenshot_referent"),
    ("Show the screenshot.", "unsupported", "screenshot_referent"),
    ("Raise the volume 5%.", "ambiguous", "conflict"),
    ("Open the screenshot interface.", "screenshot", "screenshot_referent"),
)
M71_SCOPE_PROBES = (
    ("Don't turn on Do Not Disturb.", "non_actionable", "negated"),
    ("Open Firefox (or) Chrome.", "ambiguous", "alternatives"),
    ("Open Firefox and(screenshot).", "ambiguous", "compound"),
    ("Raise the volume down.", "ambiguous", "conflict"),
    ("Raise the volume to 5%.", "volume_set", "absolute"),
    ("Raise the volume by 5%.", "unsupported", "unsupported_related"),
    ("Set brightness to thirty-five percent。", "brightness_set", "absolute"),
    ("Make the sound quieter.", "volume_down", "relative"),
    ("Make the screen darker.", "brightness_down", "relative"),
)


def legacy_label(typed):
    kind = typed["outcome"]
    if kind == "recognized":
        return legacy_intent_label(typed["intention"])
    if kind == "rejected":
        reason = typed["reason"]
        if reason == "compound_request":
            return "ambiguous"
        if reason in ("negated", "informational_question", "quoted_or_reported"):
            return "non_actionable"
        return "unsupported"
    return kind


def historical_case(example, text=None):
    expected = example["expected"]
    reason_tag = {"negated": "negated", "informational_question": "informational",
                  "quoted_or_reported": "reported", "compound_request": "compound"}
    tag = reason_tag.get(expected.get("reason"))
    if expected.get("ambiguity", {}).get("kind") == "alternatives":
        tag = "alternatives"
    return dict(text=example["text"] if text is None else text, label=legacy_label(expected),
                tags=[tag] if tag else [], legacy_expected=expected)


def assisted_cases(report, dataset, corrected, comparer):
    """Verify saved M7.1 rows against the saved transcripts and exact binary."""
    cases, typed = [], []
    for record, example in zip(report["rows"], dataset["examples"], strict=True):
        if record["case"] != example:
            raise ValueError("frozen assisted report examples differ from the assisted dataset")
        revised = example.get("metadata", {}).get("speech", {}).get("corrected")
        source = record["corrected"] if corrected and revised is not None else record["actual"]
        case = historical_case(example, revised if corrected else None)
        frozen = source["compositional"]
        native = comparer.run(case["text"])["compositional"]
        if case["text"] != frozen["input"] or outcome(native) != outcome(frozen):
            raise ValueError("frozen assisted outcomes differ")
        cases.append(case)
        typed.append(outcome(frozen))
    return cases, typed


def benchmark(predictor, cases, legacy=None):
    rows = [dict(case, **predictor.predict(case["text"])) for case in cases]
    if legacy is not None:
        for row, typed in zip(rows, legacy, strict=True):
            row["legacy_typed"] = typed
            row["legacy_label"] = legacy_label(typed)
    return summarize(rows, predictor.threshold)


def summarize(rows, threshold):
    result = {"classification": score([row["label"] for row in rows],
                                      [row["predicted_label"] for row in rows]),
              "candidates_raw": candidates(rows, 0.0),
              "candidates_frozen": candidates(rows, threshold),
              "predictions": rows}
    if rows and "legacy_typed" in rows[0]:
        result["legacy_projected"] = score([row["label"] for row in rows],
                                            [row["legacy_label"] for row in rows])
        result["legacy_candidates"] = candidates([
            dict(row, predicted_label=row["legacy_label"], score=1.0) for row in rows], 0.0)
        shared = [row for row in rows if "legacy_expected" in row]
        if shared:
            result["legacy_exact_typed"] = {
                "count": len(shared),
                "exact": sum(row["legacy_expected"] == row["legacy_typed"] for row in shared),
                "supported_exact": sum(row["legacy_expected"] == row["legacy_typed"]
                                       and row["label"] in SUPPORTED for row in shared),
            }
    return result


def previous_opposite_cases(report, original, regression):
    """Use only documented M8.1 failures on the preserved original test split."""
    if report["dataset_manifest_sha256"] != digest(original / "manifest.json"):
        raise ValueError("opposite-operation report does not use the original corpus")
    previous = report["benchmarks"]["fresh_synthetic_test"]["predictions"]
    opposites = {frozenset(pair) for pair in OPPOSITES}
    cases = []
    for row, old in zip(regression, previous, strict=True):
        if (row["text"], row["label"]) != (old["input"], old["label"]):
            raise ValueError("original report and test rows do not align")
        if frozenset((row["label"], old["predicted_label"])) in opposites:
            cases.append(row)
    return cases


def describe_candidates(benchmark):
    return dict(raw=candidate_quality(benchmark["candidates_raw"]),
                gated=candidate_quality(benchmark["candidates_frozen"]),
                confidence_bins=[index / 10 for index in range(11)],
                raw_supported_confidence=confidence_groups(benchmark["predictions"]))


def latency_summary(samples):
    ordered = sorted(samples)
    return dict(samples=len(samples), median_ms=median(samples),
                p95_ms=ordered[math.ceil(len(samples) * 0.95) - 1])


def cold_start(args, text):
    measurements = []
    command = [sys.executable, "-B", str(Path(__file__).with_name("predict.py")),
               "--model", str(args.model), "--threads", str(args.threads)]
    for _ in range(3):
        started = perf_counter()
        with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              text=True) as process:
            process.stdin.write(text + "\n")
            process.stdin.close()
            if not select.select([process.stdout], [], [], 60)[0]:
                process.kill()
                raise TimeoutError("cold-start prediction timed out")
            reply = process.stdout.readline()
            measurements.append((perf_counter() - started) * 1000)
            if process.wait(timeout=60) or not reply or json.loads(reply)["input"] != text:
                raise ValueError("unexpected cold-start response")
    return dict(latency_summary(measurements), trials_ms=measurements)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=LOCAL / "checkpoint-lr3e4")
    parser.add_argument("--data", type=Path, default=LOCAL / "data")
    parser.add_argument("--gate-data", type=Path, help="corpus used to freeze this model's gate")
    parser.add_argument("--regression-data", type=Path, help="original M8.1 corpus for paired evaluation")
    parser.add_argument("--previous-eval", type=Path, default=LOCAL / "evaluation.json",
                        help="preserved original M8.1 evaluation used to locate opposite errors")
    parser.add_argument("--output", type=Path)
    parser.add_argument("--threads", type=int, default=1)
    parser.add_argument("--binary", type=Path, default=ROOT / "target/release/isle-local-nlu")
    args = parser.parse_args()
    if args.regression_data and (args.output is None or args.output.exists()):
        parser.error("paired evaluation requires a new --output file")
    args.output = args.output or LOCAL / "evaluation.json"

    gate = check_frozen_model(args.model, args.gate_data or args.data)
    if gate["smoke"]:
        parser.error("the smoke checkpoint is not eligible for held-out evaluation")
    cpu_threads(args.threads)
    predictor = Predictor(args.model, gate["threshold"])
    frozen_quality_path = ROOT / "local" / "milestone7.1-quality-final.json"
    frozen_assisted_path = ROOT / "local" / "milestone7.1-assisted-final.json"
    assisted_path = ROOT / "local" / "assisted-voice.json"
    quality = read_json(frozen_quality_path)
    assisted = read_json(frozen_assisted_path)
    binary_sha256 = digest(args.binary)
    catalog_path = ROOT / "datasets" / "grammar-applications.json"
    catalog_sha256 = digest(catalog_path)
    if (binary_sha256 != quality["input_sha256"]["target/release/isle-local-nlu"]
            or binary_sha256 != assisted["configuration"]["binary"]["sha256"]
            or catalog_sha256 != quality["input_sha256"]["datasets/grammar-applications.json"]
            or catalog_sha256 != assisted["configuration"]["catalog"]["sha256"]
            or digest(assisted_path) != assisted["dataset"]["sha256"]):
        parser.error("M7.1 binary, catalog or assisted transcripts failed the frozen checksum check")
    config = SimpleNamespace(binary=args.binary, catalog=catalog_path, engines=["compositional"])
    train, validation, test = (checked_split(args.data, split) for split in ("train", "validation", "test"))
    probes = [dict(text=text, label=label, tags=[tag]) for text, label, tag in PROBES]
    if args.regression_data:
        regression = checked_split(args.regression_data, "test")
        opposites = previous_opposite_cases(read_json(args.previous_eval), args.regression_data, regression)
    for case in validation[:10]:
        predictor.predict(case["text"])
    with ExitStack() as stack:
        comparer = Comparer(config, stack)

        def compare(cases):
            typed = [outcome(comparer.run(case["text"])["compositional"]) for case in cases]
            return benchmark(predictor, cases, typed)

        data = {"train": benchmark(predictor, train), "validation": benchmark(predictor, validation),
                "fresh_synthetic_test": compare(test), "historical": {}, "known_probes": compare(probes)}
        # App availability differs between the synthetic contract and the frozen catalog.
        data["fresh_synthetic_without_app_actions"] = summarize(
            [row for row in data["fresh_synthetic_test"]["predictions"]
             if row["label"] not in ("open_app", "close_app")], predictor.threshold)
        if args.regression_data:
            data["m8.1_test_regression"] = compare(regression)
            keys = {(case["text"], case["label"]) for case in opposites}
            data["m8.1_opposite_errors"] = summarize(
                [row for row in data["m8.1_test_regression"]["predictions"]
                 if (row["input"], row["label"]) in keys], predictor.threshold)
            scope_probes = [dict(text=text, label=label, tags=[tag])
                            for text, label, tag in M71_SCOPE_PROBES]
            data["m7.1_scope_probes"] = compare(scope_probes)
        for name in HISTORICAL:
            source = f"datasets/{name}.json"
            path = ROOT / source
            if digest(path) != quality["input_sha256"][source]:
                raise ValueError(f"{name} differs from the frozen M7.1 dataset")
            cases = [historical_case(example) for example in read_json(path)["examples"]]
            result = compare(cases)
            frozen = quality["datasets"][name]["compositional"]
            if (result["legacy_exact_typed"]["exact"] != frozen["exact_matches"]
                    or result["legacy_exact_typed"]["supported_exact"] != frozen["correctly_recognized"]):
                raise ValueError(f"{name} differs from the frozen M7.1 typed totals")
            data["historical"][name] = result
        for mode in (False, True):
            cases, typed = assisted_cases(assisted, read_json(assisted_path), mode, comparer)
            data["historical"]["assisted_corrected_or_original" if mode else "assisted_original"] = (
                benchmark(predictor, cases, typed))

    warm_rows = data["fresh_synthetic_test"]["predictions"]
    warm = [row["inference_ms"] for row in warm_rows if row["top_candidates"]]
    info = {
        "schema": 1, "checkpoint_sha256": gate["checkpoint_sha256"],
        "dataset_manifest_sha256": gate["dataset_manifest_sha256"], "validation_gate": gate,
        "baseline": dict(binary_sha256=binary_sha256, catalog_sha256=catalog_sha256,
                         frozen_quality_sha256=digest(frozen_quality_path),
                         frozen_assisted_sha256=digest(frozen_assisted_path)),
        "measurements": dict(runtime_threads=args.threads, warm_cpu_inference=latency_summary(warm),
                             cold_cli=cold_start(args, test[0]["text"]), model_load_ms=predictor.load_ms,
                             model_weights_bytes=(args.model / "model.safetensors").stat().st_size,
                             peak_evaluation_process_rss_kib=peak_rss_kib()),
        "benchmarks": data,
    }
    if args.regression_data:
        for name, group in data.items():
            if name == "historical":
                for result in group.values():
                    result["candidate_quality"] = describe_candidates(result)
            else:
                group["candidate_quality"] = describe_candidates(group)
        _, sweep = freeze_threshold(data["validation"]["predictions"])
        info["paired_inputs"] = dict(
            shared_dataset_manifest_sha256=digest(args.data / "manifest.json"),
            original_test_sha256=digest(args.regression_data / "test.json"),
            original_evaluation_sha256=digest(args.previous_eval),
            validation_sweep=sweep,
        )
    write_json(args.output, info)
    print(f"Saved evaluation to {args.output}")


if __name__ == "__main__":
    main()
