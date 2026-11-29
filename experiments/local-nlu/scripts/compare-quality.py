#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Trace milestone 4 failures and compare milestone 5 recognition and policy."""
from collections import Counter
import json
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

from human_common import ENGINES, SEMANTIC_ENGINES, ENV, digest, family, label, outcome
DATASETS = ["grammar-evaluation", "semantic-heldout", "semantic-challenge",
            "quality-development", "quality-calibration", "quality-heldout",
            "semantic-validation", "compositional-development", "compositional-challenge"]

def cause(report, expected):
    diagnostic = report.get("diagnostics", {})
    if expected["outcome"] != "recognized":
        if diagnostic.get("digital_property") is False:
            return "property_evidence_missing"
        return "unrelated_or_ambiguous_action_accepted"
    if diagnostic.get("route") == "grammar":
        if report["outcome"] == "ambiguous":
            return "grammar_ambiguity"
        return "grammar_routing" if report["outcome"] != "recognized" else "grammar_parameters"
    if diagnostic.get("compositional"):
        return diagnostic.get("reason") or "compositional_parameter"
    if not diagnostic:
        return "grammar_pattern_or_validation"
    if diagnostic.get("stage") == "extraction":
        return "span_extraction"
    if label(expected["intention"]) != diagnostic.get("label"):
        return "classification"
    if diagnostic["stage"] != "validation":
        return diagnostic["stage"]
    if report["outcome"] == "ambiguous":
        return "shared_ambiguity"
    if report["outcome"] != "recognized":
        return "shared_validation"
    return "incorrect_parameter"


def benchmark(datasets):
    summaries = {}
    for name in datasets:
        path = Path(name) if name.endswith(".json") else Path(f"datasets/{name}.json")
        samples = json.loads(path.read_text())["examples"]
        grammar_auto = set()
        groups = summaries[name] = {}
        for engine in ENGINES:
            args = ["target/release/isle-local-nlu", "--engine", engine,
                    "--catalog", "datasets/grammar-applications.json"]
            if engine in SEMANTIC_ENGINES:
                args += ["--model-dir", "models/potion"]
            with tempfile.TemporaryDirectory() as tmp:
                stats = Path(tmp) / "rss"
                run = subprocess.check_output(
                    ["/usr/bin/time", "-f", "%M", "-o", str(stats), *args, "evaluate", str(path)],
                    env=ENV, text=True)
                evaluation = json.loads(run)
                evaluation["peak_rss_kib"] = int(stats.read_text())
            reports = subprocess.check_output([*args, "--policy", "jsonl"],
                input="".join(json.dumps(s["text"])+"\n" for s in samples), env=ENV, text=True)
            decisions = Counter()
            stages = Counter()
            classifier = Counter()
            composition = Counter()
            non_actions = Counter()
            row_audits = []
            for sample, report in zip(samples, map(json.loads, reports.splitlines()), strict=True):
                expected = sample["expected"]
                actual = outcome(report)
                decision = report["decision"]["status"]
                exact = expected == actual
                action = expected["outcome"] == "recognized"
                d = report.get("diagnostics", {})
                decisions[decision] += 1
                if decision in ("automatic_eligible", "requires_confirmation"):
                    decisions[decision + ("_correct" if exact else "_incorrect")] += 1
                    if decision == "requires_confirmation" and exact and engine != "grammar":
                        if sample["text"] in grammar_auto:
                            decisions["confirmation_on_grammar_eligible"] += 1
                if decision == "requires_clarification":
                    appropriate = expected["outcome"] in {"ambiguous", "missing_parameters"} or (
                        sample["category"] == "physical_ambiguity")
                    decisions["clarification_correct" if appropriate else "clarification_extra"] += 1
                if not action:
                    kind = expected["outcome"]
                    non_actions[kind + "_expected"] += 1
                    non_actions[kind + "_exact"] += exact
                    non_actions[kind + "_declined"] += actual["outcome"] != "recognized"
                if action and d.get("compositional"):
                    composition["supported_examples"] += 1
                    composition["correct_family"] += d["analysis"]["family"] == family(expected["intention"])
                    composition["correct_validated_intent"] += exact
                if action and d.get("label") is not None:
                    classifier["scored_actions"] += 1
                    if d["label"] == label(expected["intention"]):
                        classifier["right_label"] += 1
                        classifier["right_label_blocked_by_grounding"] += not d["grounded"]
                if not exact and (action or actual["outcome"] == "recognized"):
                    stage = cause(report, expected)
                    stages[stage] += 1
                    row_audits.append(dict(text=sample["text"], cause=stage, expected=expected,
                                           actual=actual, trace=d))
                if engine == "grammar" and decision == "automatic_eligible" and exact:
                    grammar_auto.add(sample["text"])
            fields = ["total_examples", "exact_matches", "expected_recognized",
                      "correctly_recognized", "incorrectly_accepted", "incorrectly_rejected",
                      "false_accept_non_action", "expected_unsupported", "unsupported_rejected",
                      "opposite_intent", "init_us", "latency", "peak_rss_kib"]
            groups[engine] = {k: evaluation[k] for k in fields}
            groups[engine].update(policy=dict(decisions), classifier=dict(classifier),
                                  causes=dict(stages), cases=row_audits,
                                  composition=dict(composition), non_actions=dict(non_actions))
            print(name, engine, evaluation["correctly_recognized"], evaluation["incorrectly_accepted"],
                  dict(classifier))
    return summaries


if __name__ == "__main__":
    environment = dict(os=platform.freedesktop_os_release()["PRETTY_NAME"],
                       kernel=platform.release(), rayon_threads=1, tokenizer_parallelism=False,
                       rust=subprocess.check_output(["rustc", "+1.88.0", "-V"], text=True).strip())
    names = sys.argv[2:] or DATASETS
    inputs = [Path(name) if name.endswith(".json") else Path(f"datasets/{name}.json") for name in names]
    inputs += [Path(path) for path in ("target/release/isle-local-nlu", "datasets/grammar-applications.json",
                                      "datasets/semantic-config.json", "models/potion/config.json",
                                      "models/potion/tokenizer.json", "models/potion/model.safetensors")]
    output = dict(environment=environment, input_sha256={str(path): digest(path) for path in inputs},
                  datasets=benchmark(names))
    path = Path(sys.argv[1] if len(sys.argv) > 1 else "local/milestone7-quality.json")
    with path.open("x") as stream:
        stream.write(json.dumps(output, separators=(",", ":")) + "\n")
