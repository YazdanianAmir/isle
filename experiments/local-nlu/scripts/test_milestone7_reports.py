# SPDX-License-Identifier: GPL-3.0-or-later
"""Regression tests for the Milestone 7 benchmark reporting helpers."""

from contextlib import redirect_stdout
from copy import deepcopy
import importlib.util
import io
import unittest

from human_common import ROOT


def script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ReportTests(unittest.TestCase):
    def test_frozen_audit_accepts_timing_changes_and_detects_policy_regression(self):
        audit = script("audit-baselines")
        result = {"outcome": "unsupported", "input": "A request",
                  "recognition_ns": 15, "decision": {"status": "unsupported"}}
        configuration = {key: {"sha256": key} for key in ("catalog", "semantic_config", "model")}
        frozen = {"dataset": {"sha256": "dataset"},
                  "configuration": {**configuration, "engines": audit.LEGACY_ENGINES},
                  "summary": {"all": dict.fromkeys(audit.LEGACY_ENGINES)},
                  "pending_rows": [],
                  "rows": [{"index": 1, "case": {"text": "A request"},
                            "actual": {engine: deepcopy(result) for engine in audit.LEGACY_ENGINES},
                            "corrected": None}]}
        current = deepcopy(frozen)
        current["configuration"]["engines"] = audit.ALL_ENGINES
        current["summary"]["all"]["compositional"] = None
        current["corrected_summary"] = deepcopy(current["summary"])
        current["rows"][0]["actual"]["compositional"] = deepcopy(result)
        report = current["rows"][0]["actual"]["grammar"]
        report["recognition_ns"] = 17
        with redirect_stdout(io.StringIO()):
            audit.check_voice(frozen, current)
        report["decision"] = {"status": "rejected"}
        with self.assertRaisesRegex(AssertionError, "decision"):
            audit.check_voice(frozen, current)
        report["decision"] = {"status": "unsupported"}
        for comparison in (frozen, current):
            with self.subTest(engines=comparison["configuration"]["engines"]):
                del comparison["rows"][0]["actual"]["hybrid-v2"]
                with self.assertRaisesRegex(AssertionError, "hybrid-v2"):
                    audit.check_voice(frozen, current)
                comparison["rows"][0]["actual"]["hybrid-v2"] = deepcopy(result)

    def test_frozen_audit_rejects_omitted_suites_and_engines(self):
        audit = script("audit-baselines")
        frozen_quality = audit.read_json(audit.QUALITY)
        current_quality = deepcopy(frozen_quality)
        current_quality["datasets"].update({"compositional-development": {},
                                            "semantic-validation": {}})
        with self.assertRaisesRegex(AssertionError, "current quality datasets.*compositional-challenge"):
            audit.check_quality(frozen_quality, current_quality)
        del frozen_quality["datasets"]["grammar-evaluation"]
        with self.assertRaisesRegex(AssertionError, "frozen quality datasets.*grammar-evaluation"):
            audit.check_quality(frozen_quality, current_quality)

        frozen_semantic = audit.read_json(audit.SEMANTIC)
        current_semantic = deepcopy(frozen_semantic)
        current_semantic["engines"].update({engine: deepcopy(current_semantic["engines"]["grammar"])
                                             for engine in ("evidence", "linear", "hybrid-v2")})
        with self.assertRaisesRegex(AssertionError, "current semantic engines.*compositional"):
            audit.check_semantic(frozen_semantic, current_semantic)
        current_semantic["engines"]["compositional"] = deepcopy(current_semantic["engines"]["grammar"])
        del current_semantic["engines"]["compositional"]["datasets"]["semantic-challenge"]
        with self.assertRaisesRegex(AssertionError, "current semantic compositional datasets.*semantic-challenge"):
            audit.check_semantic(frozen_semantic, current_semantic)

    def test_probe_uses_unit_vectors(self):
        probe = script("probe-families")
        self.assertEqual(probe.unit([3, 4]), [0.6, 0.8])
        self.assertIsNone(probe.unit([0, 0]))

    def test_quality_mismatch_uses_compositional_reason(self):
        quality = script("compare-quality")
        report = {"outcome": "unsupported", "diagnostics": {
            "route": "compositional", "stage": "resolution",
            "compositional": True, "reason": "unbound_operation",
        }}
        self.assertEqual(quality.cause(report, {"outcome": "recognized"}), "unbound_operation")
