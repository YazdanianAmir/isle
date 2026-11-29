# SPDX-License-Identifier: GPL-3.0-or-later
"""Tests for saved-prediction diagnostics."""
import unittest

from common import LABELS, SUPPORTED
from diagnose_reports import FAMILY, NO_FAMILY, UNSCORED, family_summary, score_availability


class DiagnosticTests(unittest.TestCase):
    def test_family_projection_and_operation_oracle(self):
        self.assertEqual(set(SUPPORTED), FAMILY.keys())
        pairs = [("volume_up", "volume_up"), ("volume_set", "volume_down"),
                 ("volume_up", "brightness_up"), ("lock", "unsupported"),
                 ("screenshot", None), ("ambiguous", "lock"),
                 ("missing_parameters", "unsupported"), ("non_actionable", None)]
        result = family_summary([dict(label=gold, predicted_label=guess) for gold, guess in pairs])
        self.assertEqual(result["family_accuracy"]["count"], 3)
        self.assertEqual(result["supported_family_accuracy"]["count"], 2)
        self.assertEqual(result["operation_given_family"]["rate"], 1 / 2)
        self.assertEqual(result["per_family"]["volume"]["recall"]["rate"], 2 / 3)
        self.assertEqual(result["per_family"]["screen_lock"]["precision"]["rate"], 0)
        self.assertEqual(result["confusion"][NO_FAMILY][UNSCORED], 1)
        self.assertEqual(result["false_supported_non_action"]["rate"], 1 / 3)
        self.assertEqual(result["supported_errors"], dict(
            wrong_operation_same_family=1, wrong_supported_family=1, guessed_no_supported_family=1, unscored=1))
        self.assertEqual(result["exact_label_accuracy"]["count"], 1)
        self.assertEqual(result["oracle_label_accuracy"]["count"], 2)
        self.assertEqual(result["oracle_supported_recall"]["rate"], 2 / 5)

    def test_family_sums_use_only_complete_rows(self):
        leading = {"lock": 0.34, "dnd_on": 0.26, "dnd_off": 0.20}
        top = [dict(label=label, score=value) for label, value in leading.items()]
        tail = [dict(label=label, score=0.2 / 15) for label in LABELS if label not in leading]
        result = score_availability([
            dict(label="dnd_off", predicted_label="lock", top_candidates=top + tail),
            dict(label="dnd_off", predicted_label="lock", top_candidates=top),
            dict(label="unsupported", predicted_label=None, top_candidates=[]),
        ])
        self.assertEqual(result["complete_rows"], 1)
        self.assertEqual(result["top1"]["rate"], 0)
        self.assertEqual(result["summed"]["rate"], 1)
        self.assertEqual(result["different_predictions"], 1)
        self.assertIsNone(score_availability([])["summed"]["rate"])

    def test_only_direction_reversals_count_as_opposites(self):
        pairs = [("dnd_on", "dnd_off"), ("dnd_off", "dnd_on"),
                 ("dnd_off", "dnd_on"), ("volume_up", "volume_set")]
        result = family_summary([dict(label=gold, predicted_label=guess) for gold, guess in pairs])
        self.assertEqual(result["supported_errors"]["wrong_operation_same_family"], 4)
        self.assertEqual(result["opposites"]["dnd_on/dnd_off"], dict(left_as_right=1, right_as_left=2))
        self.assertEqual(result["opposites"]["volume_up/volume_down"],
                         dict(left_as_right=0, right_as_left=0))
