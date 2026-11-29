# SPDX-License-Identifier: GPL-3.0-or-later
"""Keep aligned contrasts, reserved names and paired evaluation integrity testable."""
from pathlib import Path
import tempfile
import unittest

from compare_reports import compare_group
from metrics import candidate_quality, candidates, confidence_groups
from prepare_corpus_b import new_audit, parse


def example(text, family):
    return dict(text=text, family=family, label="open_app", tags=["direct"])


class CorpusTests(unittest.TestCase):
    def test_aligned_alternatives_share_family_and_line(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / "train.txt"
            source.write_text("@toggle dnd_on,dnd_off lexical_contrast\n"
                              "{Block|Allow} system banners {now|again}.\n", encoding="utf-8")
            rows = parse(source, "train")
            self.assertEqual([(r["label"], r["text"]) for r in rows],
                             [("dnd_on", "Block system banners now."),
                              ("dnd_off", "Allow system banners again.")])
            self.assertEqual({(r["family"], r["source_line"]) for r in rows}, {("8.1b/toggle", 2)})
            self.assertEqual({r["origin"] for r in rows}, {"authored_contrast"})
            source.write_text("@toggle dnd_on,dnd_off lexical_contrast\n"
                              "{Block|Allow|Ignore} system banners.\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "aligned alternatives"):
                parse(source, "train")

    def test_reserved_application_and_cross_split_mask(self):
        with self.assertRaisesRegex(ValueError, "reserved test app"):
            new_audit({"train": [example("Run Joplin.", "train")],
                       "test": [example("Start Ghostwriter.", "test")]}, set())
        with self.assertRaisesRegex(ValueError, "cross-split app/level template"):
            new_audit({"train": [example("Run Telegram.", "train")],
                       "test": [example("Run Joplin.", "test")],
                       "validation": [example("Run Okular.", "val")]}, set())


class PairedEvaluationTests(unittest.TestCase):
    def test_confidence_keeps_operation_errors_separate(self):
        rows = [
            dict(label="lock", predicted_label="lock", score=1.0, tags=[]),
            dict(label="volume_up", predicted_label="volume_down", score=0.8, tags=[]),
            dict(label="unsupported", predicted_label="open_app", score=0.9, tags=[]),
            dict(label="lock", predicted_label="non_actionable", score=0.95, tags=[]),
        ]
        groups = confidence_groups(rows)
        self.assertEqual(groups["correct_supported"]["bins"][-1], 1)
        self.assertEqual(groups["wrong_supported_action"]["bins"][8], 1)
        self.assertEqual(groups["supported_on_non_action"]["count"], 1)
        self.assertEqual(candidate_quality(candidates(rows, 0)), dict(precision=1/3, recall=1/3, incorrect=2))
        self.assertEqual(candidate_quality(candidates(rows, 1.000001))["precision"], None)

    def test_rejects_unpaired_labels_or_changed_baseline(self):
        a = dict(input="Start Firefox", label="open_app", legacy_typed={"outcome": "unsupported"})
        for b in (dict(a, label="close_app"), dict(a, legacy_typed={"outcome": "recognized"})):
            with self.subTest(b=b), self.assertRaisesRegex(ValueError, "rows, labels or legacy"):
                compare_group({"predictions": [a]}, {"predictions": [b]})


if __name__ == "__main__":
    unittest.main()
