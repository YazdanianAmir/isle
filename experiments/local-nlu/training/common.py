# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared paths, dataset names and artifact helpers."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / "local" / "training"
SUPPORTED = (
    "open_app", "close_app", "volume_set", "volume_up", "volume_down",
    "brightness_set", "brightness_up", "brightness_down", "dark_on",
    "dark_off", "dnd_on", "dnd_off", "screenshot", "lock",
)
LABELS = SUPPORTED + ("unsupported", "non_actionable", "ambiguous", "missing_parameters")
SPLITS = ("train", "validation", "test")
REVISION = "30b0a37ccaaa32f332884b96992754e246e48c5f"
MODEL_SHA256 = "7fb69ad9f6866d8983183c930e33828f326470bf6ad8bbb2ad4ed957a92e9414"
SEED = 81
MAX_LENGTH = 64


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n",
                         encoding="utf-8")
    temporary.replace(path)


def checked_split(directory, split):
    manifest = read_json(directory / "manifest.json")
    path = directory / f"{split}.json"
    if digest(path) != manifest["splits"][split]["sha256"]:
        raise ValueError(f"{split} does not match the frozen manifest")
    return read_json(path)


def check_frozen_model(model_dir, data_dir):
    gate = read_json(model_dir / "gate.json")
    manifest = data_dir / "manifest.json"
    if gate["dataset_manifest_sha256"] != digest(manifest):
        raise ValueError("checkpoint and dataset manifests differ")
    if gate["checkpoint_sha256"] != digest(model_dir / "model.safetensors"):
        raise ValueError("checkpoint weights differ from the validation gate")
    return gate
