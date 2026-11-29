# SPDX-License-Identifier: GPL-3.0-or-later
"""Dataset boundaries, projected baseline labels and selective scoring."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from common import LOCAL, checked_split, digest, write_json
from evaluate import latency_summary, legacy_label
from metrics import candidates, freeze_threshold, score
from model import load_model
from prepare_dataset import audit, normalize, row
from train import MINILM_SHA256, verify_minilm_encoder


def example(text, family="family", label="volume_up"):
    return row(text, family, label, ["direct"], 2, "authored")


def prediction(gold, proposed, confidence, tags=()):
    return dict(label=gold, predicted_label=proposed, score=confidence, tags=tags)


class DatasetTests(unittest.TestCase):
    def test_normalized_duplicate_and_contradiction(self):
        same = example("Ráise speaker volume!")
        for label, message in [("volume_up", "duplicate"), ("volume_down", "contradictory")]:
            with self.subTest(label=label), self.assertRaisesRegex(ValueError, message):
                audit({"train": [same, example("RÁISE speaker volume.", label=label)]})
        self.assertEqual(normalize("DON’T play."), "dont play")

    def test_historical_exclusion_and_family_isolation(self):
        with self.assertRaisesRegex(ValueError, "historical overlap"):
            audit({"train": [example("Boost it.")]}, historical={"boost it"})
        with self.assertRaisesRegex(ValueError, "family leakage"):
            audit({"train": [example("Boost it.")], "test": [example("Turn it higher.")]})

    def test_masks_app_and_level_templates_across_splits(self):
        for left, right in [("Launch VLC please", "Launch Krita please"),
                            ("Set the audio to 50%", "Set the audio to eleven percent")]:
            with self.subTest(left=left), self.assertRaisesRegex(ValueError, "masked template"):
                audit({"train": [example(left)], "test": [example(right, "heldout")]})

    def test_manifest_rejects_changed_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            path = directory / "validation.json"
            write_json(path, [example("Increase audio.")])
            write_json(directory / "manifest.json", {"splits": {"validation": {"sha256": digest(path)}}})
            self.assertEqual(len(checked_split(directory, "validation")), 1)
            path.write_text("[]", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "frozen manifest"):
                checked_split(directory, "validation")


class PretrainedTests(unittest.TestCase):
    def test_minilm_rejects_missing_encoder_weights(self):
        info = dict(missing_keys=["classifier.bias", "classifier.weight",
                                  "bert.embeddings.word_embeddings.weight"],
                    unexpected_keys=[], mismatched_keys=[], error_msgs=[])
        with self.assertRaisesRegex(ValueError, "unexpected MiniLM loading result"):
            verify_minilm_encoder(None, info, None)

    @unittest.skipUnless((LOCAL / "milestone8.1c" / "pretrained" / "model.safetensors").exists(),
                         "download the pinned MiniLM files to exercise checkpoint loading")
    def test_minilm_loads_the_pinned_encoder_and_pooler(self):
        source = LOCAL / "milestone8.1c" / "pretrained"
        for name, sha256 in MINILM_SHA256.items():
            self.assertEqual(digest(source / name), sha256)
        model, info = load_model(source, pretrained=True, output_loading_info=True)
        audit = verify_minilm_encoder(model, info, source / "model.safetensors")
        self.assertEqual(audit["verified_bert_tensors"], 103)
        self.assertEqual(audit["source_keys_without_trainable_parameter"], ["embeddings.position_ids"])


class EvaluationTests(unittest.TestCase):
    def test_raw_confusion_includes_opposites_and_unscored(self):
        result = score(["volume_up", "volume_down", "volume_down"],
                       ["volume_down", "volume_down", None])
        self.assertEqual(result["accuracy"], 1 / 3)
        self.assertEqual(result["macro_f1"], 0.25)
        self.assertAlmostEqual(result["weighted_f1"], 1 / 3)
        self.assertEqual(result["opposite_confusions"]["volume_up/volume_down"], 1)
        self.assertEqual(result["confusion_matrix"]["volume_down"]["unscored"], 1)

    def test_threshold_keeps_only_supported_candidates(self):
        rows = [
            prediction("volume_up", "volume_up", 0.9),
            prediction("lock", "lock", 0.7),
            prediction("non_actionable", "volume_up", 0.8, ("negated",)),
            prediction("volume_up", "volume_down", 0.71),
            prediction("unsupported", "unsupported", 0.95),
            prediction("non_actionable", None, None, ("long",)),
        ]
        chosen, _ = freeze_threshold(rows)
        raw = candidates(rows, 0.0)
        self.assertEqual(chosen["threshold"], 0.9)
        self.assertEqual(chosen["accepted"], 1)
        self.assertEqual(chosen["accuracy_at_coverage"], 1.0)
        self.assertEqual(raw["false_supported_non_action"], 1)
        self.assertEqual(raw["wrong_supported_actionable"], 1)
        self.assertEqual(raw["slices"]["negated"]["false_supported_rate"], 1.0)
        self.assertEqual(raw["slices"]["long"]["false_supported"], 0)

    def test_threshold_never_breaks_a_score_tie(self):
        rows = [prediction("lock", "lock", 0.9), prediction("unsupported", "lock", 0.9)]
        chosen, _ = freeze_threshold(rows)
        self.assertEqual(chosen["accepted"], 0)
        self.assertIsNone(chosen["accuracy_at_coverage"])

    def test_projection_separates_intent_and_typed_parameters(self):
        self.assertEqual(legacy_label({"outcome": "recognized", "intention":
            {"intent": "brightness", "adjustment": {"kind": "set", "level": 45}}}), "brightness_set")
        for reason, expected in [("compound_request", "ambiguous"), ("negated", "non_actionable"),
                                 ("invalid_level", "unsupported")]:
            self.assertEqual(legacy_label({"outcome": "rejected", "reason": reason}), expected)
        self.assertEqual(latency_summary([1, 3, 2]), {"samples": 3, "median_ms": 2, "p95_ms": 3})

    @unittest.skipUnless((LOCAL / "smoke-verified" / "gate.json").exists(),
                         "run the local smoke training to exercise the real CLI")
    def test_cli_rejects_late_negation_without_truncating(self):
        script = Path(__file__).with_name("predict.py")
        inputs = ["Lock the screen.", "", ("Please " * 70) + "do not lock the screen."]
        process = subprocess.run([sys.executable, "-B", str(script), "--model",
                                  str(LOCAL / "smoke-verified")],
                                 input="\n".join(inputs) + "\n", capture_output=True,
                                 text=True, check=True, timeout=60)
        short, blank, long = map(json.loads, process.stdout.splitlines())
        self.assertEqual([short["input"], blank["input"], long["input"]], inputs)
        self.assertEqual(len(short["top_candidates"]), 3)
        self.assertEqual(blank["abstention_reason"], "blank_input")
        self.assertEqual(long["abstention_reason"], "overlength")
        self.assertGreater(long["tokens"], 64)
        self.assertEqual(long["top_candidates"], [])
        self.assertTrue(long["abstained"])


if __name__ == "__main__":
    unittest.main()
