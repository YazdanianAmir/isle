# SPDX-License-Identifier: GPL-3.0-or-later
"""M9.1 scoring adapter tests using synthetic fixtures, never human evidence."""
import json
from pathlib import Path
import tempfile
import unittest

from common import digest
from evaluate_human import evaluate, verify_inputs


class StubPredictor:
    def predict(self, text):
        return {"input": text, "predicted_label": "open_app", "score": 0.9, "abstained": False}


class ScoringTests(unittest.TestCase):
    def setUp(self):
        self.unknown_app = {"outcome": "rejected", "reason": "unknown_application"}
        self.case = {"text": "Open a named but absent app", "label": "open_app", "tags": [],
                     "legacy_expected": self.unknown_app, "case_id": "case-1", "participant": "p1", "cohort": "independent"}

    def test_catalog_rejection_is_correct_typed_not_correct_supported_action(self):
        result = evaluate(StubPredictor(), [self.case], [self.unknown_app], 0.85)["all"]
        self.assertEqual(result["classification"]["accuracy"], 1)
        self.assertEqual(result["frozen_candidates"]["correct"], 1)
        self.assertEqual(result["native_typed"]["exact"], 1)
        self.assertEqual(result["native_typed"]["supported"], 0)
        self.assertEqual(result["native_typed"]["correct_supported"], 0)
        self.assertEqual(result["native_label_projection"]["accuracy"], 0)

    def test_wrong_gated_candidate_and_participant_separation(self):
        other = dict(self.case, text="A non-action", label="non_actionable", participant="p2", case_id="case-2",
                     legacy_expected={"outcome": "rejected", "reason": "negated"})
        result = evaluate(StubPredictor(), [self.case, other], [self.unknown_app, other["legacy_expected"]], 0.85)
        self.assertEqual(result["all"]["frozen_candidates"]["false_supported_non_action"], 1)
        self.assertEqual(set(result["by_participant"]), {"p1", "p2"})
        self.assertEqual(result["by_participant"]["p2"]["frozen_candidates"]["correct"], 0)

    def test_verify_native_report_and_reject_mismatch(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            def write(name, value):
                (root / name).write_text(json.dumps(value))
            typed = {"text": self.case["text"], "category": "m9_typed", "expected": self.unknown_app,
                     "metadata": {"case_id": self.case["case_id"]}}
            write("independent-typed.json", {"examples": [typed]})
            write("independent-classification.json", [self.case])
            write("catalog.json", [])
            files = {name: digest(root / name) for name in ("independent-typed.json", "independent-classification.json", "catalog.json")}
            write("manifest.json", {"protocol": "isle-m9.1-typed-v1", "files": files, "native_validation_binary_sha256": "binary"})
            report = {"dataset": {"sha256": files["independent-typed.json"]}, "configuration": {"catalog": {"sha256": files["catalog.json"]}, "binary": {"sha256": "binary"}},
                      "pending_rows": [], "rows": [{"index": 1, "case": typed, "actual": {"compositional": dict(self.unknown_app, input=self.case["text"], engine="compositional")}}]}
            write("native.json", report)
            cases, native, _ = verify_inputs(root, "independent", root / "native.json")
            self.assertEqual(cases, [self.case])
            self.assertEqual(native, [self.unknown_app])
            report["rows"][0]["index"] = 2
            write("native.json", report)
            with self.assertRaises(ValueError):
                verify_inputs(root, "independent", root / "native.json")
            write("catalog.json", [{"changed": True}])
            with self.assertRaises(ValueError):
                verify_inputs(root, "independent", root / "native.json")


if __name__ == "__main__":
    unittest.main()
