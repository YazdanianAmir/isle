# SPDX-License-Identifier: GPL-3.0-or-later
"""Synthetic fixtures only. No microphone, personal samples or installed speech model."""
from contextlib import ExitStack, redirect_stderr, redirect_stdout
from copy import deepcopy
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

from human_common import JsonProcess, ROOT, read_json
from human_voice import Recorder, hear


class EvaluationToolTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.dataset = self.directory / "synthetic.json"
        self.catalog = ROOT / "datasets/grammar-applications.json"
        self.env = os.environ.copy()
        binary = os.environ.get("ISLE_NLU_TEST_BINARY", ROOT / "target/release/isle-local-nlu")
        self.command = [sys.executable, ROOT / "scripts/human-eval.py", "--binary", binary,
                        "--catalog", self.catalog]

    def cli(self, command, *args, inputs="", status=0):
        result = subprocess.run([*self.command, command, *args], input=inputs, text=True,
                                capture_output=True, env=self.env, timeout=20, check=False)
        self.assertEqual(result.returncode, status, result.stdout + result.stderr)
        return result

    def mock(self, name, body):
        path = self.directory / name
        path.write_text(f"#!{sys.executable}\n{body}")
        path.chmod(0o700)
        return path

    def voice_fixtures(self):
        model = self.directory / "isle/models/ggml-small-q8_0.bin"
        model.parent.mkdir(parents=True)
        model.touch()
        self.env["XDG_DATA_HOME"] = str(self.directory)
        self.env["PATH"] = str(self.directory) + os.pathsep + self.env["PATH"]
        self.mock("pw-record", """
import sys
if '--help' in sys.argv:
    print('--raw --sample-count')
else:
    assert '--raw' in sys.argv and '16000' in sys.argv and 's16' in sys.argv
    sys.stdout.buffer.write(bytes(32000))
""")
        return self.mock("isle-whisper", """
from pathlib import Path
import json, sys
print('{"ready":true,"device":"mock"}', flush=True)
for line in sys.stdin:
    audio = Path(json.loads(line)['audio'])
    assert audio.is_file() and len(audio.read_bytes()) == 32000
    print(json.dumps({"text": "Lock\\r\\nmy screen\\n "}), flush=True)
""")

    def test_collect_resume_review_compare_and_export(self):
        self.cli("collect", "--dataset", self.dataset, status=130, inputs=(
            "add\nLock my screen\nrecognized\nlock\nordinary\n\n\nfixture\nadd\nunfinished"
        ))
        saved = read_json(self.dataset)
        self.assertEqual(saved["examples"][0]["text"], "Lock my screen")
        self.assertEqual(len(saved["examples"]), 1)
        self.cli("collect", "--dataset", self.dataset, inputs=(
            "review\n1\nunsupported\nchallenging\nno\nsynthetic label edit\nno\n-\nquit\n"
        ))
        edited = read_json(self.dataset)["examples"][0]
        self.assertEqual(edited["text"], "Lock my screen")
        self.assertEqual(edited["expected"], {"outcome": "unsupported"})
        self.assertIs(edited["metadata"]["supported"], False)
        report = self.directory / "report.json"
        self.cli("compare", "--engines", "grammar", "--dataset", self.dataset, "--output", report)
        data = read_json(report)
        counts = data["summary"]["style/challenging"]["grammar"]["counts"]
        self.assertEqual(counts["requires_confirmation_incorrect"], 1)
        self.assertEqual(counts["unsupported_capabilities_declined"], 0)
        self.assertEqual(data["rows"][0]["actual"]["grammar"]["decision"]["question"], "Lock the screen?")
        self.assertEqual(data["configuration"]["engines"], ["grammar"])
        self.assertIn("Lock the screen?", self.cli("inspect", report, "1").stdout)
        exported = self.directory / "regression.json"
        self.cli("export", report, "1", "--output", exported)
        self.assertEqual(read_json(exported)["provenance"]["kind"], "development_regression")
        self.assertEqual(read_json(self.dataset)["provenance"]["kind"], "independent_human")

    def test_compositional_only_scores_corrections_with_original_fallback(self):
        cases = [
            {"text": "Volume at potato percent", "category": "fixture",
             "metadata": {"modality": "spoken", "difficulty": "challenging",
                          "supported": True, "clarification_expected": False,
                          "speech": {"pending": False, "corrected": "Put volume at 40%",
                                     "recording_ns": 100, "whisper_ns": 100}},
             "expected": {"outcome": "recognized", "intention": {
                 "intent": "volume", "adjustment": {"kind": "set", "level": 40}}}},
            {"text": "Open an application.", "category": "fixture",
             "expected": {"outcome": "missing_parameters", "parameter": "application"}},
        ]
        self.dataset.write_text(json.dumps({"version": 1, "examples": cases}))
        report = self.directory / "compositional.json"
        self.cli("compare", "--engines", "compositional", "--dataset", self.dataset, "--output", report)
        result = read_json(report)
        self.assertEqual(result["transcript_corrections"], 1)
        raw = result["summary"]["all"]["compositional"]["counts"]
        corrected = result["corrected_summary"]["all"]["compositional"]["counts"]
        self.assertEqual(raw["correct_intents_and_parameters"], 0)
        self.assertEqual(corrected["correct_intents_and_parameters"], 1)
        self.assertEqual(corrected["total"], 2)
        self.assertEqual(corrected["missing_parameters_clarified"], 1)
        self.assertEqual(result["rows"][0]["actual"]["compositional"]["input"], cases[0]["text"])
        self.assertIsNone(result["rows"][1]["corrected"])
        self.assertNotIn("model", result["configuration"])
        self.assertIn("src/compositional/syntax/scope.rs", result["configuration"]["source_sha256"])

    def test_dataset_validation_checks_application_identity(self):
        expected = {"outcome": "recognized", "intention": {
            "intent": "open_app", "application": {"desktop_id": "org.mozilla.firefox.desktop",
                                                  "display_name": "Incorrect display name"},
        }}
        data = {"version": 1, "examples": [{"text": "Open Firefox", "category": "fixture",
                                            "expected": expected}]}
        self.dataset.write_text(json.dumps(data))
        result = self.cli("validate", "--dataset", self.dataset, status=1)
        self.assertIn("does not match", result.stderr)
        expected["intention"]["application"]["display_name"] = "Firefox"
        self.dataset.write_text(json.dumps(data))
        self.cli("validate", "--dataset", self.dataset)

    def test_spoken_label_survives_cancel_and_comparison_uses_raw_transcript(self):
        helper = self.voice_fixtures()
        voice = ("--whisper", helper, "--seconds", "1", "--engines", "grammar", "--dataset", self.dataset)
        self.cli("voice", *voice, status=130, inputs=(
            "add\nLock my screen\nrecognized\nlock\nordinary\n\n\nfixture\n"
        ))
        pending = read_json(self.dataset)["examples"][0]
        self.assertEqual(pending["expected"]["intention"]["intent"], "lock_screen")
        self.assertTrue(pending["metadata"]["speech"]["pending"])
        self.assertEqual(pending["text"], "")
        result = self.cli("voice", *voice, inputs="resume\n1\n\n2\nLock my screen\nquit\n")
        self.assertIn("Whisper transcript:", result.stdout)
        self.assertNotIn("automatic_eligible", result.stdout)
        completed = read_json(self.dataset)["examples"][0]
        transcript = "Lock\r\nmy screen\n "
        self.assertEqual(completed["text"], transcript)
        self.assertFalse(completed["metadata"]["speech"]["pending"])
        report = self.directory / "voice-report.json"
        self.cli("compare", "--engines", "grammar", "--dataset", self.dataset, "--output", report)
        row = read_json(report)["rows"][0]
        self.assertEqual(row["actual"]["grammar"]["input"], transcript)
        self.assertEqual(row["corrected"]["grammar"]["input"], "Lock my screen")
        self.assertIn("whisper_ns", completed["metadata"]["speech"])
        standalone = self.cli("voice", "--whisper", helper, "--seconds", "1", "--engines", "grammar",
                              inputs="\nquit\n")
        self.assertIn("Lock the screen?", standalone.stdout)
        self.assertIn("Transcript saving is off", standalone.stdout)

    def test_subprocess_responses_and_interrupt_cleanup(self):
        for raw, message in [("not JSON", "malformed JSON"), ("[]", "expected a JSON object")]:
            with self.subTest(raw=raw), ExitStack() as stack:
                worker = stack.enter_context(JsonProcess([sys.executable, "-c", f"print({raw!r})"], 1))
                with self.assertRaisesRegex(RuntimeError, message):
                    worker.read()
        with JsonProcess([sys.executable, "-c", "import time; time.sleep(10)"], 0.05) as worker:
            with self.assertRaisesRegex(RuntimeError, "timed out"):
                worker.read()
        self.assertIsNotNone(worker.process.returncode)

        class InterruptedRecorder:
            seconds = 1
            audio = None

            def capture(self, path):
                self.audio = path
                path.write_bytes(b"\0\0")
                raise KeyboardInterrupt

        recorder = InterruptedRecorder()
        with self.assertRaises(KeyboardInterrupt):
            hear(recorder, None)
        self.assertFalse(recorder.audio.parent.exists())

    def test_recording_failure_and_missing_model(self):
        broken = self.mock("broken-pw-record", """
import sys
if '--help' in sys.argv:
    print('--raw --sample-count')
else:
    raise SystemExit(2)
""")
        with self.assertRaisesRegex(RuntimeError, "recording failed"):
            Recorder(1, broken).capture(self.directory / "fixture.pcm")
        helper = self.voice_fixtures()
        (self.directory / "isle/models/ggml-small-q8_0.bin").unlink()
        result = self.cli("voice", "--whisper", helper, "--engines", "grammar", status=1)
        self.assertIn("Installed Whisper model not found", result.stderr)


class TranscriptCorrectionTests(unittest.TestCase):
    """Test the actual collection loop without a microphone or Rust binary."""

    @classmethod
    def setUpClass(cls):
        spec = importlib.util.spec_from_file_location("human_eval_cli", ROOT / "scripts/human-eval.py")
        cls.cli = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(cls.cli)

    def collect(self, intended, transcript, replies, expected_correction=None):
        speech = {"pending": True}
        if intended is not None:
            speech["intended_words"] = intended
        expected = {"outcome": "recognized", "intention": {"intent": "lock_screen"}}
        case = {"text": "", "expected": deepcopy(expected), "metadata": {"speech": speech}}
        collection = Mock()
        collection.add.return_value = case
        saves = []
        collection.save.side_effect = lambda: saves.append(deepcopy(case))
        args = Mock(seconds=5)
        timing = {"recording_ns": 1, "whisper_ns": 2}
        with (patch.object(self.cli, "Recorder"),
              patch.object(self.cli, "Whisper"),
              patch.object(self.cli, "hear", return_value=(transcript, timing, 0)),
              patch.object(self.cli, "Comparer") as comparer,
              patch("builtins.input", side_effect=["add", "", *replies, "quit"]),
              redirect_stdout(io.StringIO()) as stdout):
            self.cli.voice_loop(args, collection)
        comparer.assert_not_called()
        self.assertEqual(len(saves), 2 if expected_correction is not None else 1)
        self.assertNotIn("corrected", saves[0]["metadata"]["speech"])
        for saved in saves:
            self.assertEqual(saved["text"], transcript)
            self.assertEqual(saved["expected"], expected)
            self.assertFalse(saved["metadata"]["speech"]["pending"])
        self.assertEqual(speech.get("corrected"), expected_correction)
        if expected_correction is None:
            self.assertNotIn("corrected", speech)
        return stdout.getvalue()

    def test_use_intended_explicitly(self):
        self.collect("Lock my screen", "Look at my screen", ["1"], "Lock my screen")

    def test_use_intended_as_default_for_mismatch(self):
        self.collect("Lock my screen", "Look at my screen", [""], "Lock my screen")

    def test_keep_as_default_for_case_whitespace_and_punctuation(self):
        self.collect("Lock my screen?", "LOCK my\r\nscreen. ", [""])

    def test_manual_correction_when_spoken_words_differ(self):
        self.collect("Lock my screen", "Look the screen", ["2", "Lock the screen please"],
                     "Lock the screen please")

    def test_keep_mismatched_transcript_explicitly(self):
        self.collect("Lock my screen", "Look at my screen", ["3"])

    def test_empty_whisper_transcript_can_be_corrected(self):
        self.collect("Lock my screen", "", ["1"], "Lock my screen")

    def test_no_intended_words_keeps_original_prompt(self):
        output = self.collect(None, "Look at my screen", ["Lock my screen"], "Lock my screen")
        self.assertNotIn("Use intended utterance", output)
        self.collect(None, "Lock my screen", [""])

    def test_manual_correction_can_be_skipped(self):
        self.collect("Lock my screen", "Look at my screen", ["2", ""])


class RecorderTests(unittest.TestCase):
    """Exercise bounded capture without a microphone or Rust binary."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.directory = Path(temporary.name)
        self.audio = self.directory / "capture.pcm"

    def recorder(self, status, size, stderr=""):
        command = self.directory / "mock-pw-record"
        command.write_text(
            f"#!{sys.executable}\n"
            "import sys\n"
            "if '--help' in sys.argv:\n"
            "    print('--raw --sample-count')\n"
            "else:\n"
            "    assert sys.argv[sys.argv.index('--sample-count') + 1] == '80000'\n"
            f"    sys.stdout.buffer.write(bytes({size}))\n"
            f"    sys.stderr.write({stderr!r})\n"
            f"    raise SystemExit({status})\n"
        )
        command.chmod(0o700)
        return Recorder(5, command)

    def test_complete_capture(self):
        with redirect_stderr(io.StringIO()) as stderr:
            self.recorder(0, 160000).capture(self.audio)
        self.assertEqual(self.audio.stat().st_size, 160000)
        self.assertEqual(stderr.getvalue(), "")

    def test_complete_capture_with_exit_one(self):
        with redirect_stderr(io.StringIO()) as stderr:
            self.recorder(1, 160000).capture(self.audio)
        self.assertEqual(self.audio.stat().st_size, 160000)
        self.assertIn("status 1", stderr.getvalue())

    def test_incomplete_or_oversized_capture(self):
        for status in (0, 1):
            for size in (0, 159998, 159999, 160002):
                with self.subTest(status=status, size=size):
                    with self.assertRaisesRegex(RuntimeError, f"{size}/160000 bytes"):
                        self.recorder(status, size).capture(self.audio)

    def test_other_nonzero_exit_with_complete_capture(self):
        with self.assertRaisesRegex(RuntimeError, "exit code 2"):
            self.recorder(2, 160000).capture(self.audio)

    def test_exit_one_with_error_diagnostic(self):
        with self.assertRaisesRegex(RuntimeError, "device disconnected"):
            self.recorder(1, 160000, "device disconnected\n").capture(self.audio)

    def test_timeout_remains_failure(self):
        recorder = self.recorder(0, 160000)

        def timeout(command, **kwargs):
            kwargs["stdout"].write(bytes(160000))
            kwargs["stdout"].flush()
            raise subprocess.TimeoutExpired(command, kwargs["timeout"], stderr=b"stalled")

        with patch("human_voice.subprocess.run", side_effect=timeout):
            with self.assertRaisesRegex(RuntimeError, "timed out.*160000/160000.*stalled"):
                recorder.capture(self.audio)


if __name__ == "__main__":
    unittest.main()
