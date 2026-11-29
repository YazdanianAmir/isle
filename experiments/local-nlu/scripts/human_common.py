# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared CLI transport and scoring for local human evaluation."""
from collections import Counter
from contextlib import ExitStack
import hashlib
import json
import math
import os
from pathlib import Path
import select
from statistics import median
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / "local"
SEMANTIC_ENGINES = ("model2vec", "hybrid", "evidence", "linear", "hybrid-v2")
ENGINES = ("grammar", *SEMANTIC_ENGINES, "compositional")
ENV = dict(os.environ, LC_ALL="C", RAYON_NUM_THREADS="1", TOKENIZERS_PARALLELISM="false")
POTION_REVISION = "389b9f64be5aa4ae7a6bc6fe95ef20ce485ae5da"

LABELS = {
    "open_app": ("open_app",), "close_app": ("close_app",),
    "volume_set": ("volume", "set"), "volume_up": ("volume", "increase"),
    "volume_down": ("volume", "decrease"),
    "brightness_set": ("brightness", "set"), "brightness_up": ("brightness", "increase"),
    "brightness_down": ("brightness", "decrease"),
    "dark_on": ("dark_mode", "enable"), "dark_off": ("dark_mode", "disable"),
    "dnd_on": ("dnd", "enable"), "dnd_off": ("dnd", "disable"),
    "screenshot": ("open_screenshot_interface",), "lock": ("lock_screen",),
}
OPPOSITES = (
    {"open_app", "close_app"}, {"volume_up", "volume_down"},
    {"brightness_up", "brightness_down"}, {"dark_on", "dark_off"}, {"dnd_on", "dnd_off"},
)


def read_json(path):
    return json.loads(path.read_text())


def save_json(path, data, check=None):
    """Validate a private temporary file before atomically replacing the last valid save."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                     prefix=".save-", delete=False) as stream:
        temporary = Path(stream.name)
        try:
            json.dump(data, stream, ensure_ascii=False, allow_nan=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
            if check:
                check(temporary)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def catalog_ref(path):
    return {"path": str(path.resolve()), "sha256": digest(path)}


def validate_native(args, path):
    process = subprocess.run([str(args.binary), "--catalog", str(args.catalog),
                              "validate", str(path)], text=True, capture_output=True, check=False)
    if process.returncode:
        raise ValueError(process.stderr.strip())


def fingerprint(args):
    paths = sorted((ROOT / "src").rglob("*.rs"))
    paths += [ROOT / name for name in ("Cargo.lock", "Cargo.toml",
                                       "datasets/semantic-config.json", "datasets/semantic-training.json",
                                       "datasets/quality-linear.json")]
    source = subprocess.check_output(["git", "-C", ROOT, "rev-parse", "HEAD"], text=True).strip()
    info = {
        "git_head": source, "source_sha256": {str(p.relative_to(ROOT)): digest(p) for p in paths},
        "catalog": catalog_ref(args.catalog), "binary": catalog_ref(args.binary),
        "engines": args.engines, "runtime": {key: ENV[key] for key in
                                            ("LC_ALL", "RAYON_NUM_THREADS", "TOKENIZERS_PARALLELISM")},
    }
    if any(engine in SEMANTIC_ENGINES for engine in args.engines):
        config = args.semantic_config or ROOT / "datasets/semantic-config.json"
        info["semantic_config"] = {**catalog_ref(config), "embedded_default": args.semantic_config is None}
        payload = {name: digest(args.model_dir / name) for name in
                   ("config.json", "tokenizer.json", "model.safetensors")}
        info["model"] = {"pinned_revision": POTION_REVISION, "path": str(args.model_dir.resolve()),
                         "sha256": payload}
    return info


class JsonProcess:
    """One local worker with newline-framed JSON, bounded response time, and cleanup."""
    def __init__(self, command, timeout):
        self.name = Path(command[0]).name
        self.timeout = timeout
        self.process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        env=ENV)
        self.buffer = b""

    def __enter__(self):
        return self

    def __exit__(self, *_):
        process = self.process
        try:
            try:
                process.stdin.close()
            except BrokenPipeError:
                pass
            try:
                process.wait(timeout=0.5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        finally:
            process.stdout.close()

    def read(self):
        deadline = time.monotonic() + self.timeout
        while b"\n" not in self.buffer:
            remaining = max(0, deadline - time.monotonic())
            if not select.select([self.process.stdout], [], [], remaining)[0]:
                raise RuntimeError(f"{self.name}: timed out waiting for a response")
            chunk = os.read(self.process.stdout.fileno(), 65536)
            if not chunk:
                raise RuntimeError(f"{self.name}: closed its output unexpectedly")
            self.buffer += chunk
            if len(self.buffer) > 8 * 1024 * 1024:
                raise RuntimeError(f"{self.name}: oversized response")
        line, self.buffer = self.buffer.split(b"\n", 1)
        try:
            result = json.loads(line)
        except (ValueError, UnicodeError) as error:
            raise RuntimeError(f"{self.name}: malformed JSON response") from error
        if not isinstance(result, dict):
            raise RuntimeError(f"{self.name}: expected a JSON object")
        return result

    def request(self, payload):
        try:
            self.process.stdin.write((json.dumps(payload) + "\n").encode())
            self.process.stdin.flush()
        except BrokenPipeError as error:
            raise RuntimeError(f"{self.name}: input closed unexpectedly") from error
        return self.read()


class Comparer:
    def __init__(self, args, stack: ExitStack):
        self.workers = {}
        for engine in args.engines:
            command = [str(args.binary), "--engine", engine, "--catalog", str(args.catalog)]
            if engine in SEMANTIC_ENGINES:
                command += ["--model-dir", str(args.model_dir)]
                if args.semantic_config:
                    command += ["--semantic-config", str(args.semantic_config)]
            self.workers[engine] = stack.enter_context(JsonProcess(command + ["--policy", "jsonl"], 30))

    def run(self, text, capture_started=None):
        results = {}
        for engine, worker in self.workers.items():
            started = time.perf_counter_ns()
            report = worker.request(text)
            end = time.perf_counter_ns()
            if report.get("input") != text or report.get("engine") != engine or "decision" not in report:
                raise RuntimeError(f"{engine}: unexpected recognition response")
            report["nlu_round_trip_ns"] = end - started
            if capture_started is not None:
                report["live_end_to_end_ns"] = end - capture_started
            results[engine] = report
        return results


def label(intention):
    family = intention["intent"]
    adjustment = intention.get("adjustment", {}).get("kind", intention.get("state"))
    signature = (family, adjustment) if adjustment else (family,)
    return next(name for name, fields in LABELS.items() if fields == signature)


def family(intention):
    intent = intention["intent"]
    return {"open_app": "application", "close_app": "application",
            "open_screenshot_interface": "screenshot", "lock_screen": "screen_lock"}.get(intent, intent)


def outcome(report):
    return {key: report[key] for key in ("outcome", "intention", "reason", "ambiguity", "parameter")
            if key in report}


def tags(case, engine, reports):
    """Track observable failures and routing comparisons as independent signals."""
    expected = case["expected"]
    report = reports[engine]
    actual = outcome(report)
    diag = report.get("diagnostics", {})
    metadata = case.get("metadata", {})
    signals = []
    if metadata.get("supported") is False:
        signals.append("unsupported_capability")
    if expected["outcome"] == "recognized":
        compositional = diag.get("analysis")
        if compositional:
            correct_family = compositional["family"] == family(expected["intention"])
            signals.append("compositional_family_" + ("correct" if correct_family else "missed"))
        target = label(expected["intention"])
        predicted = diag.get("label")
        if predicted == target:
            signals.append("correct_classifier_label")
            stage = diag.get("semantic_stage", diag.get("stage"))
            if stage in {"application_span", "level_span", "directive", "property"}:
                signals.append("correct_label_blocked_by_grounding")
        elif predicted:
            signals.append("classifier_label_error")
            if LABELS.get(predicted, ("unsupported",))[0] == LABELS[target][0]:
                signals.append("correct_family_wrong_operation")
                if target.startswith(("volume_", "brightness_")) and (
                    target.endswith("_set") != predicted.endswith("_set")
                ):
                    signals.append("absolute_relative_confusion")
            if {target, predicted} in OPPOSITES:
                signals.append("opposite_classifier_label")
        if actual.get("intention") and {target, label(actual["intention"])} in OPPOSITES:
            signals.append("opposite_validated_intent")
        if actual != expected:
            if diag.get("stage") == "application_span" or actual.get("reason") == "unknown_application":
                signals.append("entity_resolution_or_extraction")
            if diag.get("stage") == "level_span" or actual.get("reason") in {"invalid_level", "level_out_of_range"}:
                signals.append("parameter_extraction_or_validation")
            if actual.get("intention") and label(actual["intention"]) == target:
                slot = "entity" if "application" in expected["intention"] else "parameter"
                signals.append("incorrect_validated_" + slot)
        peer = {"hybrid": "model2vec", "hybrid-v2": "evidence"}.get(engine)
        if peer in reports and diag.get("route") == "grammar":
            semantic = reports[peer]
            if actual == expected and semantic.get("diagnostics", {}).get("label") not in (None, target):
                signals.append("grammar_compensated_for_classification")
            if actual != expected and outcome(semantic) == expected:
                signals.append("grammar_route_blocked_correct_semantic_peer")
    if diag.get("semantic_stage", diag.get("stage")) == "directive":
        signals.append("directive_grounding_rejection")
    if actual["outcome"] == "ambiguous":
        signals.append("ambiguity")
    if actual != expected:
        if diag.get("stage"):
            signals.append("mismatch_stage_" + diag["stage"])
        if "reason" in actual:
            signals.append("mismatch_reason_" + actual["reason"])
    return signals


def latency(values):
    if not values:
        return None
    values = sorted(values)
    return {"samples": len(values), "median_ns": median(values),
            "p95_ns": values[math.ceil(0.95 * len(values)) - 1]}


def summarize(rows, engine):
    counts = Counter(dict.fromkeys((
        "total", "exact", "supported_actions", "correct_intents_and_parameters", "recognized",
        "incorrect_action_proposals", "automatic_eligible", "automatic_eligible_correct",
        "automatic_eligible_incorrect", "requires_confirmation", "requires_confirmation_correct",
        "requires_confirmation_incorrect", "requires_clarification", "clarification_appropriate",
        "clarification_unnecessary", "unsupported_requests", "unsupported_declined",
        "unsupported_capabilities", "unsupported_capabilities_declined",
        "expected_rejections", "exact_rejections", "expected_ambiguities", "exact_ambiguities",
        "expected_missing_parameters", "exact_missing_parameters", "missing_parameters_clarified",
        "expected_non_action", "non_actions_declined",
    ), 0))
    failures = Counter()
    timings = {}
    for row in rows:
        case = row["case"]
        report = row["actual"][engine]
        expected = case["expected"]
        actual = outcome(report)
        metadata = case.get("metadata", {})
        exact = actual == expected
        recognized = actual["outcome"] == "recognized"
        supported_action = expected["outcome"] == "recognized"
        unavailable = metadata.get("supported") is False
        status = report["decision"]["status"]
        counts.update(["total", status])
        counts["exact"] += exact
        counts["recognized"] += recognized
        counts["supported_actions"] += supported_action
        counts["correct_intents_and_parameters"] += exact and supported_action
        counts["incorrect_action_proposals"] += recognized and not exact
        counts["expected_non_action"] += not supported_action
        counts["non_actions_declined"] += not supported_action and not recognized
        for kind, name in (("rejected", "rejections"), ("ambiguous", "ambiguities"),
                           ("missing_parameters", "missing_parameters")):
            if expected["outcome"] == kind:
                counts["expected_" + name] += 1
                counts["exact_" + name] += exact
        counts["missing_parameters_clarified"] += (
            expected["outcome"] == "missing_parameters" and exact and status == "requires_clarification"
        )
        counts["unsupported_requests"] += expected["outcome"] == "unsupported"
        counts["unsupported_declined"] += expected["outcome"] == "unsupported" and not recognized
        counts["unsupported_capabilities"] += unavailable
        counts["unsupported_capabilities_declined"] += unavailable and not recognized
        if status in ("automatic_eligible", "requires_confirmation"):
            counts[status + ("_correct" if exact else "_incorrect")] += 1
        if status == "requires_clarification":
            appropriate = metadata.get("clarification_expected", expected["outcome"] in
                                       {"ambiguous", "missing_parameters"} or
                                       case.get("category") == "physical_ambiguity")
            counts["clarification_appropriate" if appropriate else "clarification_unnecessary"] += 1
        failures.update(row["signals"][engine])
        for key in ("recognition_ns", "nlu_round_trip_ns", "live_end_to_end_ns"):
            if key in report:
                timings.setdefault(key, []).append(report[key])
        speech = metadata.get("speech", {})
        for key in ("recording_ns", "whisper_ns"):
            if key in speech:
                timings.setdefault(key, []).append(speech[key])
        if {"recording_ns", "whisper_ns"} <= speech.keys():
            timings.setdefault("component_sum_ns", []).append(
                speech["recording_ns"] + speech["whisper_ns"] + report["nlu_round_trip_ns"])
    coverage = {name: counts[name] / counts["total"] if counts["total"] else None
                for name in ("recognized", "automatic_eligible", "requires_confirmation")}
    return {"counts": dict(counts), "signals": dict(failures), "coverage": coverage,
            "latency": {name: latency(values) for name, values in timings.items()}}



def corrected_or_original(rows):
    """Use only explicit human-supplied corrections, keeping original rows intact."""
    return [
        {**row, "actual": row["corrected"],
         "signals": {engine: tags(row["case"], engine, row["corrected"])
                     for engine in row["corrected"]}}
        if row.get("corrected") is not None else row
        for row in rows
    ]


def evaluate_case(comparer, case, capture_started=None):
    actual = comparer.run(case["text"], capture_started)
    speech = case.get("metadata", {}).get("speech", {})
    corrected_text = speech.get("corrected")
    corrected = comparer.run(corrected_text) if corrected_text is not None else None
    signals = {engine: tags(case, engine, actual) for engine in actual}
    if corrected is not None:
        for engine, report in actual.items():
            raw, revised = outcome(report), outcome(corrected[engine])
            if raw != revised:
                signals[engine].append("transcript_changed_recognition")
                if raw != case["expected"] and revised == case["expected"]:
                    signals[engine].append("corrected_transcript_recovered_expected_outcome")
            elif report["decision"]["status"] != corrected[engine]["decision"]["status"]:
                signals[engine].append("transcript_changed_policy")
    return {"case": case, "actual": actual, "corrected": corrected, "signals": signals}


def show_case(row):
    print("Input:", repr(row["case"]["text"]))
    for name, report in row["actual"].items():
        eye = report.get("diagnostics", {})
        fields = {**outcome(report), **report["decision"]}
        if eye:
            fields["trace"] = {key: eye[key] for key in ("route", "stage", "reason", "label",
                               "score", "score_kind", "runner_up", "app_span", "level_span")
                               if key in eye}
        fields["recognition_us"] = round(report["recognition_ns"] / 1000, 1)
        if "live_end_to_end_ns" in report:
            fields["end_to_end_ms"] = round(report["live_end_to_end_ns"] / 1e6, 1)
        print(f"  {name:10} {json.dumps(fields, ensure_ascii=False)}")
    if row["corrected"] is not None:
        print("Corrected transcript:")
        show_case({"case": {"text": row["case"]["metadata"]["speech"]["corrected"]},
                   "actual": row["corrected"], "corrected": None})
