#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Sweep the validation split only. Run from the crate directory."""
import itertools
import json
import os
import subprocess
import tempfile
from pathlib import Path

examples = json.loads(Path("datasets/semantic-validation.json").read_text())["examples"]
binary = "target/release/isle-local-nlu"
rows = []
for pool, mask in itertools.product(["nearest", "centroid"], [True, False]):
    config = dict(pool=pool, mask=mask, min_score=0, min_margin=0)
    with tempfile.NamedTemporaryFile(mode="w") as file:
        json.dump(config, file)
        file.flush()
        command = [binary, "--catalog", "datasets/grammar-applications.json",
                   "--engine", "model2vec", "--model-dir", "models/potion",
                   "--semantic-config", file.name, "interactive"]
        lines = subprocess.check_output(command, text=True,
            env=dict(os.environ, RAYON_NUM_THREADS="1", TOKENIZERS_PARALLELISM="false"),
            input="".join(e["text"]+"\n" for e in examples)).splitlines()
    results = list(map(json.loads, lines))
    for score, margin in itertools.product([0, .35, .5, .65, .8, .9], [0, .02, .05, .1, .2]):
        correct = wrong = 0
        for e, r in zip(examples, results, strict=True):
            d = r["diagnostics"]
            if r["outcome"] == "recognized" and d["score"] >= score and d["margin"] >= margin:
                if r["intention"] == e["expected"].get("intention"):
                    correct += 1
                else:
                    wrong += 1
        rows.append(dict(pool=pool, mask=mask, min_score=score, min_margin=margin,
                         correct=correct, incorrect_acceptances=wrong))
# Ties favor more separation and a higher score floor, then masked nearest.
def rank(r):
    return (-r["incorrect_acceptances"], r["correct"], r["min_margin"], r["min_score"],
            r["mask"], r["pool"] == "nearest")

best = max(rows, key=rank)
for path, data in [("benchmarks/semantic-calibration.json", rows),
                   ("datasets/semantic-config.json", {k:best[k] for k in config})]:
    Path(path).write_text(json.dumps(data, indent=2)+"\n")
print(best)
