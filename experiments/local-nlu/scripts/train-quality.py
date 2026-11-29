#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Fit an offline multinomial linear head and calibrate it via the Rust CLI."""
import itertools
import json
import math
from pathlib import Path
import subprocess

BASE = ["target/release/isle-local-nlu", "--engine", "model2vec",
        "--model-dir", "models/potion"]
CATALOG = "datasets/grammar-applications.json"
WEIGHTS = Path("datasets/quality-linear.json")


def request(args, lines):
    data = subprocess.check_output(args, input="".join(text + "\n" for text in lines), text=True)
    return list(map(json.loads, data.splitlines()))


def train():
    samples = json.loads(Path("datasets/semantic-training.json").read_text())
    extra = json.loads(Path("datasets/quality-training.json").read_text())
    catalog = [{"display_name": name, "desktop_id": f"training-{i}.desktop"}
               for i, name in enumerate(samples["example_apps"])]
    # Temporary catalog carries precisely the same training aliases used by M4.
    import tempfile
    with tempfile.NamedTemporaryFile(mode="w") as file:
        json.dump(catalog, file)
        file.flush()
        labels = sorted(extra)
        observations = [(i, text) for i, label in enumerate(labels)
                        for text in samples["utterances"][label] + extra[label]]
        vectors = request(BASE + ["--catalog", file.name, "embed"],
                          [text for _, text in observations])
    inputs = [v + [1.] for v in vectors]
    targets = [i for i, _ in observations]
    width = len(inputs[0])
    weights = [[0.] * width for _ in labels]
    for _ in range(180):
        grad = [[.004 * w for w in row[:-1]] + [0.] for row in weights]
        for x, target in zip(inputs, targets, strict=True):
            logits = [sum(a*b for a, b in zip(x, row)) for row in weights]
            exps = [math.exp(n - max(logits)) for n in logits]
            denom = sum(exps)
            for i, (g, exp) in enumerate(zip(grad, exps)):
                residual = (exp / denom - (i == target)) / len(inputs)
                for j, value in enumerate(x):
                    g[j] += residual * value
        for row, g in zip(weights, grad):
            for j in range(width):
                row[j] -= 2.5 * g[j]
    WEIGHTS.write_text(json.dumps(dict(weights=dict(zip(labels, weights)),
                                      min_score=-10, min_margin=0), separators=(",", ":"))+"\n")


def calibrate():
    examples = json.loads(Path("datasets/quality-calibration.json").read_text())["examples"]
    reports = request([*BASE[:2], "linear", *BASE[3:], "--catalog", CATALOG, "interactive"],
                      [e["text"] for e in examples])
    trials = []
    for floor, margin in itertools.product([-10., 0., .5, 1., 1.5, 2.], [0., .05, .2, .5, 1.]):
        correct = incorrect = 0
        for e, r in zip(examples, reports, strict=True):
            d = r["diagnostics"]
            if (r["outcome"] == "recognized"
                    and d["score"] >= floor and d["margin"] >= margin):
                good = e["expected"].get("intention") == r["intention"]
                correct += good
                incorrect += not good
        trials.append(dict(min_score=floor, min_margin=margin, correct=correct, incorrect=incorrect))
    best = max(trials, key=lambda t: (-t["incorrect"], t["correct"], t["min_margin"], t["min_score"]))
    weights = json.loads(WEIGHTS.read_text())
    weights.update(min_score=best["min_score"], min_margin=best["min_margin"])
    WEIGHTS.write_text(json.dumps(weights, separators=(",", ":"))+"\n")
    Path("benchmarks/quality-calibration.json").write_text(json.dumps(trials, indent=2)+"\n")
    print(best)


if __name__ == "__main__":
    import sys
    {"fit": train, "calibrate": calibrate}[sys.argv[1]]()
