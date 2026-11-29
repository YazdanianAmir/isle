# SPDX-License-Identifier: GPL-3.0-or-later
"""Push-to-record using the locally installed Isle Whisper helper."""
from contextlib import ExitStack
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from human_common import JsonProcess, catalog_ref


def data_dir():
    directory = Path(os.environ.get("XDG_DATA_HOME", ""))
    return directory if directory.is_absolute() else Path.home() / ".local/share"


def helper_path():
    user_helper = Path.home() / ".local/bin/isle-whisper"
    return user_helper if user_helper.is_file() else shutil.which("isle-whisper") or user_helper


class Whisper:
    def __init__(self, args, stack: ExitStack):
        binary = Path(args.whisper)
        if not binary.is_file() or not os.access(binary, os.X_OK):
            raise ValueError(f"Whisper helper is missing or not executable: {binary}")
        model = data_dir() / f"isle/models/ggml-{args.whisper_model}-q8_0.bin"
        if not model.is_file():
            raise ValueError(f"Installed Whisper model not found: {model}")
        command = [str(binary.resolve()), "--model", args.whisper_model,
                   "--language", args.language, "--cpu"]
        started = time.perf_counter_ns()
        self.worker = stack.enter_context(JsonProcess(command, 120))
        ready = self.worker.read()
        if ready.get("ready") is not True:
            raise RuntimeError(f"Whisper startup: {ready.get('error', 'invalid readiness response')}")
        self.startup_ns = time.perf_counter_ns() - started
        self.device = ready.get("device")
        files = [model, model.with_name("ggml-silero-v5.1.2.bin")]
        self.config = {"language": args.language, "device": self.device,
                       "helper": catalog_ref(binary), "startup_ns": self.startup_ns,
                       "threads_override": os.environ.get("ISLE_WHISPER_THREADS"),
                       "models": [catalog_ref(path) for path in files if path.is_file()]}

    def transcribe(self, audio):
        started = time.perf_counter_ns()
        result = self.worker.request({"audio": str(audio)})
        elapsed = time.perf_counter_ns() - started
        if "error" in result:
            raise RuntimeError(f"Whisper: {result['error']}")
        if not isinstance(result.get("text"), str):
            raise RuntimeError("Whisper: missing text in transcription response")
        return result["text"], elapsed


class Recorder:
    def __init__(self, seconds, command="pw-record"):
        if sys.byteorder != "little":
            raise ValueError("Raw microphone capture requires a little-endian host.")
        self.seconds = seconds
        self.command = command
        help_text = subprocess.run([command, "--help"], capture_output=True, text=True, check=False)
        options = help_text.stdout + help_text.stderr
        if not all(option in options for option in ("--raw", "--sample-count")):
            raise ValueError("pw-record needs --raw and --sample-count for this experiment")

    def capture(self, audio):
        samples = self.seconds * 16000
        expected_size = samples * 2  # Mono signed 16-bit PCM.
        with audio.open("wb") as output:
            try:
                result = subprocess.run(
                    [self.command, "--raw", "--rate", "16000", "--channels", "1", "--format",
                     "s16", "--sample-count", str(samples), "-"],
                    stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.PIPE,
                    check=False, timeout=self.seconds + 5,
                )
            except subprocess.TimeoutExpired as error:
                size = audio.stat().st_size
                detail = (error.stderr or b"").decode("utf-8", errors="replace").strip()
                raise RuntimeError(
                    f"Recording timed out ({size}/{expected_size} bytes). "
                    f"Check the PipeWire microphone and permissions. stderr: {detail or '(empty)'}"
                ) from error
        size = audio.stat().st_size
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        # Some pw-record invocations return 1 at the requested sample count.
        # Accept only a complete capture with no stderr in this compatibility case.
        if size == expected_size and result.returncode == 1 and not detail:
            print("Warning: pw-record exited with status 1 after a complete capture; "
                  "continuing with transcription.", file=sys.stderr, flush=True)
            return
        if result.returncode != 0 or size != expected_size:
            raise RuntimeError(
                f"PipeWire recording failed (exit code {result.returncode}; "
                f"{size}/{expected_size} bytes, actual/expected). "
                f"stderr: {detail or '(empty)'}"
            )


def hear(recorder, whisper):
    with tempfile.TemporaryDirectory(prefix="isle-nlu-audio-") as tmp:
        audio = Path(tmp) / "sample.pcm"
        print(f"Recording for {recorder.seconds} seconds…", flush=True)
        started = time.perf_counter_ns()
        recorder.capture(audio)
        recording_ns = time.perf_counter_ns() - started
        print("Transcribing locally…", flush=True)
        transcript, whisper_ns = whisper.transcribe(audio)
    return transcript, {"recording_ns": recording_ns, "whisper_ns": whisper_ns}, started
