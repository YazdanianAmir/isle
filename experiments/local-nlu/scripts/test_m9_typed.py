# SPDX-License-Identifier: GPL-3.0-or-later
"""M9.1 collection protocol and frozen-reference integrity tests (no models needed)."""
import importlib.util
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

SPEC = importlib.util.spec_from_file_location("m9_typed", Path(__file__).with_name("m9-typed.py"))
m9 = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(m9)


def response(pid="a" * 32, cohort="independent", partial=False):
    order = sorted(m9.scenarios())
    rows = [{"scenario_id": sid, "status": "skipped", "text": None} for sid in order]
    rows[0] = {"scenario_id": order[0], "status": "answered", "text": "  A test request — preserve spacing.  "}
    return {"version": 1, "protocol": m9.PROTOCOL, "participant_id": pid, "cohort": cohort,
            "consent": True, "order": order, "responses": rows[:1] if partial else rows}


def encode(value):
    return json.dumps(value, ensure_ascii=False).encode()


class ProtocolTests(unittest.TestCase):
    def test_roundtrip_exact_text_and_skip(self):
        data = response()
        self.assertEqual(m9.session_from_bytes(encode(data), m9.scenarios()), data)
        self.assertEqual(len(m9.blind_rows([data])), 1)
        self.assertEqual(m9.blind_rows([data])[0]["text"], data["responses"][0]["text"])

    def test_partial_opt_in(self):
        data = response(partial=True)
        with self.assertRaises(ValueError):
            m9.session_from_bytes(encode(data), m9.scenarios())
        self.assertEqual(m9.session_from_bytes(encode(data), m9.scenarios(), True), data)

    def test_invalid_consent_order_cohort_status_and_text(self):
        for mutate in (
            lambda s: s.update(consent=False), lambda s: s.update(cohort="unknown"),
            lambda s: s["order"].__setitem__(1, s["order"][0]),
            lambda s: s["responses"][0].update(scenario_id=s["order"][1]),
            lambda s: s["responses"][0].update(text=""),
            lambda s: s["responses"][0].update(text="two\nlines"),
            lambda s: s["responses"][0].update(status="skipped"),
            lambda s: s.update(participant_id="../../other"),
        ):
            data = response()
            mutate(data)
            with self.subTest(data=data), self.assertRaises(ValueError):
                m9.session_from_bytes(encode(data), m9.scenarios())

    def test_duplicate_json_keys(self):
        with self.assertRaises(ValueError):
            m9.session_from_bytes(b'{"version":1,"version":1}', m9.scenarios())

    def test_same_text_different_participants_retained(self):
        rows = m9.blind_rows([response(), response("b" * 32, "project_familiar")])
        self.assertEqual(len(rows), 2)
        self.assertNotEqual(rows[0]["case_id"], rows[1]["case_id"])
        self.assertEqual(rows[0]["text"], rows[1]["text"])

    def test_classifier_and_typed_reference_can_differ_with_reason(self):
        ref = {"expected": {"outcome": "rejected", "reason": "unknown_application"},
               "classifier_label": "open_app", "clarification_expected": False,
               "difficulty": "ordinary", "note": "Named app absent from catalog"}
        m9.check_reference(ref)
        ref["note"] = ""
        with self.assertRaises(ValueError):
            m9.check_reference(ref)
        ref.update(expected={"outcome": "recognized", "intention": {"intent": "volume", "adjustment": {"kind": "decrease"}}},
                   classifier_label="volume_up", note="Wrong operation")
        with self.assertRaises(ValueError):
            m9.check_reference(ref)


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.patcher = patch.object(m9, "ROOT", self.root)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.catalog = self.root / "catalog.json"
        self.catalog.write_text("[]\n")
        self.binary = self.root / "fake-binary"
        self.binary.write_text("unit-test placeholder; native validation mocked\n")
        self.inputs = []
        for pid, role in (("a" * 32, "independent"), ("b" * 32, "project_familiar"), ("c" * 32, "unsure")):
            path = self.root / f"{pid}.json"
            path.write_bytes(encode(response(pid, role)))
            self.inputs.append(path)
        self.args = SimpleNamespace(run="pilot", inputs=self.inputs, catalog=self.catalog, allow_partial=False)
        self.freeze_args = SimpleNamespace(run="pilot", reviewed=True, annotation_note="single test reviewer", binary=self.binary)
        self.run = self.root / "local/m9/pilot"

    def prepare(self):
        m9.prepare(self.args)
        return m9.read_json(self.run / "blind.json")

    def annotate(self):
        queue = self.prepare()
        for row in queue["rows"]:
            row["reference"] = {"expected": {"outcome": "unsupported"}, "classifier_label": "unsupported",
                                "difficulty": "ordinary", "clarification_expected": False, "note": "test only"}
        m9.save_json(self.run / "blind.json", queue)
        return queue

    def test_prepare_hides_metadata_and_rejects_reuse(self):
        queue = self.prepare()
        self.assertEqual(len(queue["rows"]), 3)
        for row in queue["rows"]:
            self.assertEqual(set(row), {"case_id", "text", "reference"})
            self.assertIsNone(row["reference"])
        with self.assertRaises(ValueError):
            m9.prepare(self.args)

    def test_duplicate_submission_rejected(self):
        self.args.inputs += [self.inputs[0]]
        with self.assertRaises(ValueError):
            m9.prepare(self.args)
        self.assertFalse(self.run.exists())

    def test_tampered_queue_and_raw_file_rejected(self):
        queue = self.prepare()
        queue["rows"][0]["text"] = "Edited"
        m9.save_json(self.run / "blind.json", queue)
        with self.assertRaises(ValueError):
            m9.load_run(self.run)
        (self.run / "raw" / ("a" * 32 + ".json")).write_text("{}")
        with self.assertRaises(ValueError):
            m9.load_run(self.run)

    def test_freeze_incomplete_rejected(self):
        self.prepare()
        with self.assertRaises(ValueError):
            m9.freeze(self.freeze_args)
        self.assertFalse((self.run / "frozen").exists())

    def test_freeze_separates_cohorts_and_validates_every_dataset(self):
        self.annotate()
        with patch.object(m9, "validate_native") as native:
            m9.freeze(self.freeze_args)
            self.assertEqual(native.call_count, 3)
        frozen = self.run / "frozen"
        manifest = m9.read_json(frozen / "manifest.json")
        for cohort in m9.COHORTS:
            native_name, cls_name = f"{cohort}-typed.json", f"{cohort}-classification.json"
            data = m9.read_json(frozen / native_name)
            self.assertEqual(data["provenance"]["cohort"], cohort)
            self.assertEqual(len(data["examples"]), 1)
            self.assertEqual(data["examples"][0]["metadata"]["cohort"], cohort)
            self.assertEqual(len(m9.read_json(frozen / cls_name)), 1)
            self.assertEqual(manifest["files"][native_name], m9.digest(frozen / native_name))
            self.assertEqual(manifest["cohorts"][cohort]["skipped"], 33)
        with self.assertRaises(ValueError):
            m9.freeze(self.freeze_args)

    def test_native_validation_failure_leaves_no_frozen_directory(self):
        self.annotate()
        with patch.object(m9, "validate_native", side_effect=ValueError("native validation failed")):
            with self.assertRaises(ValueError):
                m9.freeze(self.freeze_args)
        self.assertFalse((self.run / "frozen").exists())


if __name__ == "__main__":
    unittest.main()
