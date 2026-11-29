#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Compare an offline family-centroid probe against recorded lexical diagnostics."""

from collections import Counter, defaultdict
import json
from math import sqrt
from pathlib import Path
import subprocess
import sys
import tempfile

from human_common import ENV, LABELS, ROOT, corrected_or_original, digest, family, read_json


def unit(vector):
    norm = sqrt(sum(value * value for value in vector))
    return [value / norm for value in vector] if norm else None


def embed(texts, config):
    command = [ROOT / "target/release/isle-local-nlu", "--engine", "model2vec",
               "--model-dir", ROOT / "models/potion", "--catalog", ROOT / "datasets/grammar-applications.json",
               "--semantic-config", config, "embed"]
    if any("\n" in text or "\r" in text for text in texts):
        raise ValueError("The existing embed command requires one utterance per line.")
    output = subprocess.check_output(command, env=ENV, input="".join(text + "\n" for text in texts), text=True)
    vectors = [unit(vector) if vector else None for vector in map(json.loads, output.splitlines())]
    if len(vectors) != len(texts):
        raise ValueError("Embedding response count differs from input count.")
    return vectors


def probe(report, config, training):
    pairs = [(family({"intent": LABELS[label][0]}) if label in LABELS else "unsupported", text)
             for label, texts in training["utterances"].items() for text in texts]
    groups = defaultdict(list)
    for (name, _), vector in zip(pairs, embed([text for _, text in pairs], config), strict=True):
        if vector:
            groups[name].append(vector)
    prototypes = {name: unit([sum(axis) for axis in zip(*vectors, strict=True)])
                  for name, vectors in groups.items()}
    summaries = {}
    for version, rows in (("original", report["rows"]), ("corrected_or_original", corrected_or_original(report["rows"]))):
        reports = [row["actual"]["compositional"] for row in rows]
        totals = Counter()
        detail = []
        for row, actual, vector in zip(rows, reports, embed([r["input"] for r in reports], config), strict=True):
            expected = row["case"]["expected"]
            if expected["outcome"] != "recognized":
                continue
            target = family(expected["intention"])
            lexical = actual["diagnostics"]["analysis"]["family"]
            scores = sorted(((name, sum(x * y for x, y in zip(vector, p, strict=True)))
                             for name, p in prototypes.items()), key=lambda item: (-item[1], item[0])) if vector else []
            nearest = scores[0][0] if scores else None
            totals["supported"] += 1
            totals["semantic_available"] += nearest is not None
            totals["lexical_family_correct"] += lexical == target
            totals["semantic_family_correct"] += nearest == target
            totals["semantic_correct_when_lexical_missed"] += nearest == target and lexical != target
            totals["lexical_correct_when_semantic_missed"] += lexical == target and nearest != target
            detail.append(dict(index=row["index"], expected_family=target, lexical_family=lexical, scores=scores))
        summaries[version] = dict(counts=dict(totals), rows=detail)
    return summaries


if __name__ == "__main__":
    report_path, output_path = map(Path, sys.argv[1:])
    training_path = ROOT / "datasets/semantic-training.json"
    with tempfile.TemporaryDirectory() as temporary:
        config = Path(temporary) / "unmasked.json"
        config.write_text(json.dumps({**read_json(ROOT / "datasets/semantic-config.json"), "mask": False}))
        output = dict(report_sha256=digest(report_path), training_sha256=digest(training_path),
                      score_kind="cosine", runtime_routing=False, min_score=None, min_margin=None,
                      results=probe(read_json(report_path), config, read_json(training_path)))
    with output_path.open("x") as stream:
        json.dump(output, stream, indent=2)
        stream.write("\n")
