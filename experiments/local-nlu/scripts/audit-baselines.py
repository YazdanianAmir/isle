#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Check comparable Milestone 6 behavior independently of measured latency/RSS."""

from pathlib import Path
import sys

from human_common import ROOT, corrected_or_original, digest, outcome, read_json

QUALITY = ROOT / "benchmarks/quality-comparison.json"
SEMANTIC = ROOT / "benchmarks/semantic-comparison.json"
VOICE = ROOT / "local/milestone6-frozen-baseline.json"

# Keep the comparison manifest independent of the generators' defaults.
LEGACY_ENGINES = ("grammar", "model2vec", "hybrid", "evidence", "linear", "hybrid-v2")
ALL_ENGINES = (*LEGACY_ENGINES, "compositional")
SEMANTIC_SUITES = ("grammar-evaluation", "semantic-heldout", "semantic-challenge")
QUALITY_SUITES = (*SEMANTIC_SUITES, "quality-development", "quality-calibration", "quality-heldout")
ALL_QUALITY_SUITES = (*QUALITY_SUITES, "semantic-validation", "compositional-development",
                      "compositional-challenge")


def require(condition, location):
    if not condition:
        raise AssertionError(location)


def require_keys(actual, expected, location):
    missing = sorted(set(expected) - set(actual))
    extra = sorted(set(actual) - set(expected))
    require(not missing and not extra and len(actual) == len(expected),
            f"{location}: missing {missing}, unexpected {extra}, entries {len(actual)}")


def compare_record(old, new, resources, location):
    for key, expected in old.items():
        if key not in resources:
            require(key in new and new[key] == expected, (*location, key))


def check_voice(before, after):
    require(before["dataset"]["sha256"] == after["dataset"]["sha256"], "assisted dataset hash")
    for key in ("catalog", "semantic_config", "model"):
        require(before["configuration"][key]["sha256"] == after["configuration"][key]["sha256"],
                f"assisted {key} hash")
    require(before["pending_rows"] == after["pending_rows"], "assisted pending rows")
    require(before["rows"] and len(before["rows"]) == len(after["rows"]), "assisted row count")
    for report, engines, version in ((before, LEGACY_ENGINES, "frozen"), (after, ALL_ENGINES, "current")):
        require_keys(report["configuration"]["engines"], engines, f"assisted {version} configuration")
        require_keys(report["summary"]["all"], engines, f"assisted {version} summary")
        if version == "current":
            require_keys(report["corrected_summary"]["all"], engines, "assisted corrected summary")
        for row in report["rows"]:
            require_keys(row["actual"], engines, f"assisted {version} row {row['index']}")
            corrected_text = row["case"].get("metadata", {}).get("speech", {}).get("corrected")
            require((row["corrected"] is None) == (corrected_text is None),
                    f"assisted {version} row {row['index']} correction presence")
            if row["corrected"] is not None:
                require_keys(row["corrected"], engines, f"assisted {version} corrected row {row['index']}")
    for version, pair in (
        ("original", (before["rows"], after["rows"])),
        ("corrected_or_original", (corrected_or_original(before["rows"]), corrected_or_original(after["rows"]))),
    ):
        for left, right in zip(*pair, strict=True):
            require(left["index"] == right["index"] and left["case"] == right["case"],
                    (version, left["index"], "case identity"))
            for engine in LEGACY_ENGINES:
                old = left["actual"][engine]
                new = right["actual"][engine]
                for key in ("input", "decision"):
                    require(old[key] == new[key], (version, left["index"], engine, key))
                require(old.get("diagnostics") == new.get("diagnostics"),
                        (version, left["index"], engine, "diagnostics"))
                require(outcome(old) == outcome(new), (version, left["index"], engine, "outcome"))
        print(f"Assisted {version}: all six legacy engines match every frozen outcome, decision and diagnostic.")


def check_quality(before, after):
    resources = {"init_us", "latency", "peak_rss_kib"}
    require_keys(before["datasets"], QUALITY_SUITES, "frozen quality datasets")
    require_keys(after["datasets"], ALL_QUALITY_SUITES, "current quality datasets")
    for name in ALL_QUALITY_SUITES:
        path = f"datasets/{name}.json"
        require(after["input_sha256"][path] == digest(ROOT / path), (name, "dataset hash"))
        require_keys(after["datasets"][name], ALL_ENGINES, f"current quality {name} engines")
        total = len(read_json(ROOT / path)["examples"])
        for engine in ALL_ENGINES:
            require(after["datasets"][name][engine]["total_examples"] == total,
                    (name, engine, "example count"))
    for name in QUALITY_SUITES:
        require_keys(before["datasets"][name], LEGACY_ENGINES, f"frozen quality {name} engines")
        for engine in LEGACY_ENGINES:
            compare_record(before["datasets"][name][engine], after["datasets"][name][engine],
                           resources, (name, engine))
    print("Quality: all nine suites and seven engines present. All six legacy engines match the six frozen suites.")


def check_semantic(before, after):
    resources = {"init_us", "latency", "process"}
    frozen_engines = ("grammar", "model2vec", "hybrid")
    require_keys(before["engines"], frozen_engines, "frozen semantic engines")
    require_keys(after["engines"], ALL_ENGINES, "current semantic engines")
    totals = {name: len(read_json(ROOT / f"datasets/{name}.json")["examples"]) for name in SEMANTIC_SUITES}
    for engine in ALL_ENGINES:
        results = after["engines"][engine]["datasets"]
        require_keys(results, SEMANTIC_SUITES, f"current semantic {engine} datasets")
        for name, total in totals.items():
            require(results[name]["total_examples"] == total, (name, engine, "example count"))
    for engine in frozen_engines:
        require_keys(before["engines"][engine]["datasets"], SEMANTIC_SUITES,
                     f"frozen semantic {engine} datasets")
        for name in SEMANTIC_SUITES:
            compare_record(before["engines"][engine]["datasets"][name], after["engines"][engine]["datasets"][name],
                           resources, (name, engine))
    print("Semantic: all three suites and seven engines present. All three original engines match the frozen suites.")


if __name__ == "__main__":
    voice, quality, semantic = map(Path, sys.argv[1:])
    check_voice(read_json(VOICE), read_json(voice))
    check_quality(read_json(QUALITY), read_json(quality))
    check_semantic(read_json(SEMANTIC), read_json(semantic))
