#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Linux release comparison. Run from the crate root with installed model."""
import json
import os
import platform
import subprocess
import tempfile
import time
import sys
from pathlib import Path

from human_common import ENGINES, SEMANTIC_ENGINES

env = dict(os.environ, RAYON_NUM_THREADS="1", TOKENIZERS_PARALLELISM="false")
binary = "target/release/isle-local-nlu"

def measure(args):
    with tempfile.TemporaryDirectory() as directory:
        stats = Path(directory) / "resources"
        start = time.perf_counter_ns()
        output = subprocess.check_output(
            ["/usr/bin/time", "-f", "%M %U %S", "-o", str(stats), *args], env=env)
        wall = time.perf_counter_ns() - start
        rss, user, system = stats.read_text().split()
        return json.loads(output), dict(wall_ns=wall, peak_rss_kib=int(rss),
                                       cpu_user_s=float(user), cpu_system_s=float(system))

base = dict(kernel=platform.release(), arch=platform.machine(),
            os=platform.freedesktop_os_release()["PRETTY_NAME"],
            cpu=next(line.split(":")[1].strip() for line in Path("/proc/cpuinfo").read_text().splitlines()
                     if line.startswith("model name")),
            memory=[s for s in Path("/proc/meminfo").read_text().splitlines()
                    if s.startswith(("MemTotal:", "MemAvailable:"))],
            build="Rust 1.88.0 release, semantic feature", rayon_threads=1, tokenizer_parallelism=False)
records = dict(environment=base, engines={})
for engine in ENGINES:
    args = [binary, "--catalog", "datasets/grammar-applications.json", "--engine", engine]
    if engine in SEMANTIC_ENGINES:
        args += ["--model-dir", "models/potion", "--semantic-config", "datasets/semantic-config.json"]
    _, cold = measure(args + ["recognize", "Please boost speaker volume"])
    run = records["engines"][engine] = dict(cold_process=cold, datasets={})
    for name in ["grammar-evaluation", "semantic-heldout", "semantic-challenge"]:
        result, resources = measure(args + ["evaluate", f"datasets/{name}.json"])
        result["process"] = resources
        run["datasets"][name] = result
        print(engine, name, *(result[k] for k in ["exact_matches","correctly_recognized",
              "incorrectly_accepted","incorrectly_rejected","false_accept_non_action","opposite_intent"]))
with Path(sys.argv[1] if len(sys.argv) > 1 else "local/milestone7-semantic.json").open("x") as stream:
    json.dump(records, stream, indent=2)
    stream.write("\n")
