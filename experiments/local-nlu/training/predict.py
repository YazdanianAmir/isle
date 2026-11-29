#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Read one plain-text utterance per line and emit one JSON prediction per line."""
import argparse
import json
from pathlib import Path
import sys

from common import LOCAL, digest, read_json
from model import Predictor, cpu_threads


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", type=Path, default=LOCAL / "checkpoint-lr3e4")
    parser.add_argument("--threads", type=int, default=1)
    args = parser.parse_args()
    cpu_threads(args.threads)
    gate = read_json(args.model / "gate.json")
    if gate["checkpoint_sha256"] != digest(args.model / "model.safetensors"):
        parser.error("checkpoint weights differ from the validation gate")
    predictor = Predictor(args.model, gate["threshold"])
    for line in sys.stdin:
        print(json.dumps(predictor.predict(line.removesuffix("\n")), ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
