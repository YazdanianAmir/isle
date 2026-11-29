#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Collect local labels before running the experiment's dry-run recognizers."""
import argparse
from collections import Counter
from contextlib import ExitStack, contextmanager
from datetime import datetime, timezone
import fcntl
import json
import os
import re
from pathlib import Path
import signal
import subprocess
import sys
import tempfile

from human_common import (Comparer, ENGINES, LABELS, LOCAL, ROOT, catalog_ref,
                          corrected_or_original, evaluate_case, fingerprint, label, outcome, read_json, save_json, show_case, summarize,
                          validate_native)
from human_voice import Recorder, Whisper, hear, helper_path

DATASET = LOCAL / "human.json"
REJECTIONS = ("negated", "informational_question", "quoted_or_reported", "compound_request",
              "unknown_application", "application_not_running", "invalid_level", "level_out_of_range")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def choose(prompt, choices, default=None):
    while True:
        for index, name in enumerate(choices, 1):
            print(f"  {index}. {name}")
        reply = input(prompt + (f" [{default}]" if default else "") + ": ").strip() or default
        if reply in choices:
            return reply
        if reply and reply.isascii() and reply.isdecimal() and 1 <= int(reply) <= len(choices):
            return list(choices)[int(reply) - 1]
        print("Choose a listed number or name.")


def app_target(apps, running=False):
    available = [app for app in apps if not running or app.get("running")]
    if not available:
        raise ValueError("No matching catalog entries. For close, mark a test app as running in a local catalog.")
    while True:
        key = input("Desktop ID or display name (? to list): ").strip()
        matches = [app for app in available if key.casefold() == app["desktop_id"].casefold()]
        if not matches:
            matches = [app for app in available if key.casefold() == app["display_name"].casefold()]
        if len(matches) == 1:
            return {field: matches[0][field] for field in ("desktop_id", "display_name")}
        for app in matches or [app for app in available if key == "?" or
                               key.casefold() in app["display_name"].casefold()]:
            print(f"  {app['desktop_id']}  {app['display_name']}")
        if not matches and key != "?":
            print("Enter the exact name or desktop ID.")


def expected_outcome(apps):
    kind = choose("Expected outcome", ("recognized", "unsupported", "rejected", "ambiguous", "missing_parameters"))
    expected = {"outcome": kind}
    if kind == "recognized":
        name = choose("Expected action label", LABELS)
        family, *operation = LABELS[name]
        intention = expected["intention"] = {"intent": family}
        if family in ("open_app", "close_app"):
            intention["application"] = app_target(apps, running=family == "close_app")
        elif family in ("volume", "brightness"):
            adjustment = intention["adjustment"] = {"kind": operation[0]}
            if operation[0] == "set":
                while True:
                    try:
                        level = float(input("Absolute level (0–100): "))
                        if 0 <= level <= 100:
                            adjustment["level"] = level
                            break
                    except ValueError:
                        pass
                    print("Enter a number from 0 through 100.")
        elif operation:
            intention["state"] = operation[0]
    elif kind == "rejected":
        expected["reason"] = choose("Expected rejection", REJECTIONS)
    elif kind == "missing_parameters":
        expected["parameter"] = choose("Missing parameter", ("application", "level", "state"))
    elif kind == "ambiguous":
        ambiguity = expected["ambiguity"] = {
            "kind": choose("Ambiguity kind", ("alternatives", "intent", "applications"))
        }
        if ambiguity["kind"] == "applications":
            if len(apps) < 2:
                raise ValueError("Application ambiguity needs at least two catalog entries.")
            candidates = []
            while len(candidates) < 2 or choose("More candidate apps?", ("yes", "no"), "no") == "yes":
                target = app_target(apps)
                if target not in candidates:
                    candidates.append(target)
                else:
                    print("That app is already listed.")
            ambiguity["candidates"] = sorted(candidates, key=lambda app: app["desktop_id"])
    return expected


def annotate(case, apps):
    expected = expected_outcome(apps)
    metadata = case["metadata"]
    metadata["difficulty"] = choose("Request style", ("ordinary", "challenging"),
                                    metadata.get("difficulty", "ordinary"))
    availability = "yes" if expected["outcome"] == "recognized" else choose(
        "Is the requested capability available?", ("yes", "no", "not_applicable"), "not_applicable")
    metadata["supported"] = {"yes": True, "no": False, "not_applicable": None}[availability]
    metadata["capability_note"] = input("Intended operation or unavailable parameters (optional): ").strip()
    default_clarification = expected["outcome"] in ("ambiguous", "missing_parameters")
    metadata["clarification_expected"] = choose(
        "Should the tool ask for clarification?", ("yes", "no"),
        "yes" if default_clarification else "no",
    ) == "yes"
    case["category"] = input(f"Category [{case['category'] or 'optional'}] (use - to clear): ").strip() or case["category"]
    if case["category"] == "-":
        case["category"] = ""
    case["expected"] = expected


def checked_dataset(args, path):
    validate_native(args, path)
    data = read_json(path)
    provenance = data.get("provenance") or {}
    ref = provenance.get("catalog", {})
    if not isinstance(ref, dict):
        raise ValueError("Invalid catalog provenance")
    if "sha256" in ref and catalog_ref(args.catalog)["sha256"] != ref["sha256"]:
        raise ValueError("Catalog hash differs from the collection catalog. Use the original snapshot.")
    for index, case in enumerate(data["examples"], 1):
        if "metadata" not in case:
            continue
        meta = case["metadata"]
        if (not isinstance(meta, dict) or meta.get("modality") not in ("typed", "spoken") or
                meta.get("difficulty") not in ("ordinary", "challenging") or
                type(meta.get("supported")) not in (type(None), bool) or
                (meta.get("supported") is False and case["expected"]["outcome"] == "recognized") or
                not isinstance(meta.get("clarification_expected"), bool)):
            raise ValueError(f"Row {index}: invalid evaluation metadata")
        speech = meta.get("speech")
        if meta["modality"] == "typed":
            if not case["text"].strip() or speech is not None:
                raise ValueError(f"Row {index}: invalid typed request")
        elif (not isinstance(speech, dict) or not isinstance(speech.get("pending"), bool) or
              any(not isinstance(speech[key], str) for key in ("intended_words", "corrected") if key in speech) or
              (speech["pending"] and case["text"]) or
              (not speech["pending"] and any(type(speech.get(key)) is not int or speech[key] < 0
                                             for key in ("recording_ns", "whisper_ns")))):
            raise ValueError(f"Row {index}: invalid speech metadata")
    return data


@contextmanager
def dataset_lock(path):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path.with_name(path.name + ".lock"), os.O_CREAT | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("This dataset is already open for collection.") from error
        yield


class Collection:
    def __init__(self, args):
        self.args = args
        self.path = args.dataset
        self.data = (checked_dataset(args, self.path) if self.path.exists() else
                     {"version": 1, "provenance": {"kind": "independent_human", "created_utc": now(),
                                                   "catalog": catalog_ref(args.catalog)},
                      "examples": []})
        if (self.data.get("provenance") or {}).get("kind") != "independent_human":
            raise ValueError("Use a separate dataset created by the collector.")
        if not self.path.exists():
            self.save()
        self.apps = read_json(args.catalog)
        print(f"Saving labeled data locally to {self.path}")

    @property
    def examples(self):
        return self.data["examples"]

    def save(self):
        save_json(self.path, self.data, lambda path: checked_dataset(self.args, path))

    def add(self, modality):
        text = input("Your request: ") if modality == "typed" else ""
        if modality == "typed" and not text.strip():
            return None
        case = {"text": text, "category": "", "metadata": {"modality": modality, "labeled_utc": now()}}
        if modality == "spoken":
            words = input("What do you intend to say? (optional): ")
            speech = case["metadata"]["speech"] = {"pending": True}
            if words:
                speech["intended_words"] = words
        annotate(case, self.apps)
        self.examples.append(case)
        self.save()
        return case

    def select(self, pending=False):
        indexes = []
        for index, case in enumerate(self.examples, 1):
            speech = case["metadata"].get("speech", {})
            if pending and not speech.get("pending"):
                continue
            text = speech.get("intended_words", "(pending recording)") if speech.get("pending") else case["text"]
            print(f"  {index}. {text!r} → {case['expected']}")
            indexes.append(index)
        if not indexes:
            print("No matching rows.")
            return None
        reply = input("Row number (Enter to go back): ").strip()
        if not reply:
            return None
        if reply not in {str(index) for index in indexes}:
            print("Unknown row.")
            return None
        return self.examples[int(reply) - 1]

    def edit(self):
        case = self.select()
        if case is None:
            return
        annotate(case, self.apps)
        speech = case["metadata"].get("speech")
        if speech is not None and not speech["pending"]:
            corrected = input("Corrected transcript (Enter keeps the current value, - clears): ")
            if corrected == "-":
                speech.pop("corrected", None)
            elif corrected:
                speech["corrected"] = corrected
        case["metadata"]["edited_utc"] = now()
        self.save()

    def typed_loop(self):
        while True:
            action = choose(f"{len(self.examples)} saved rows", ("add", "review", "quit"), "add")
            if action == "quit":
                return
            if action == "review":
                self.edit()
            else:
                self.add("typed")


def transcript_correction(transcript, intended):
    """Ask the speaker before using planned words as the spoken reference."""
    if not intended or not intended.strip():
        return input("Corrected transcript (optional, Enter skips): ")

    use_intended = "Use intended utterance as correction"
    manual = "Enter a manual correction"
    keep = "Keep transcript without correction"
    # Ignore casing, whitespace and terminal sentence punctuation only when
    # choosing the menu default. Never normalize the stored transcript.
    def comparison_key(text):
        return " ".join(text.casefold().split()).rstrip(".!?")

    default = keep if comparison_key(transcript) == comparison_key(intended) else use_intended
    print("Intended utterance:", repr(intended))
    print("Use the intended utterance only if it matches what you actually said.")
    action = choose("Correction", (use_intended, manual, keep), default)
    if action == use_intended:
        return intended
    if action == manual:
        return input("Corrected transcript (optional, Enter skips): ")
    return ""


def voice_loop(args, collection):
    print("Spoken collection saves transcripts locally." if collection else
          "Voice dry run. Transcript saving is off.")
    with ExitStack() as stack:
        recorder = Recorder(args.seconds)
        print("Loading the local Whisper model…", flush=True)
        whisper = Whisper(args, stack)
        comparer = Comparer(args, stack) if collection is None else None
        print(f"Whisper ready on {whisper.device}. Ctrl-C exits.")
        while True:
            if collection:
                action = choose("Spoken collection", ("add", "resume", "review", "quit"), "add")
                if action == "quit":
                    return
                if action == "review":
                    collection.edit()
                    continue
                case = collection.add("spoken") if action == "add" else collection.select(pending=True)
                if case is None:
                    continue
            else:
                case = {"text": ""}
            if input("Press Enter to record, or type anything to skip: "):
                if collection:
                    continue
                return
            try:
                transcript, timing, started = hear(recorder, whisper)
            except (OSError, RuntimeError) as error:
                raise RuntimeError(f"{error}. Restart voice to retry the recording.") from error
            print("Whisper transcript:", repr(transcript))
            if not transcript.strip():
                print("Whisper returned no words.")
            case["text"] = transcript
            if collection:
                speech = case["metadata"]["speech"]
                speech.update(timing, pending=False, whisper=whisper.config)
                collection.save()
                corrected = transcript_correction(transcript, speech.get("intended_words"))
                if corrected:
                    speech["corrected"] = corrected
                    collection.save()
                print("Saved for comparison after collection.")
            else:
                print(f"Recording {timing['recording_ns'] / 1e6:.0f} ms, "
                      f"Whisper {timing['whisper_ns'] / 1e6:.0f} ms")
                show_case({"case": case, "actual": comparer.run(transcript, started), "corrected": None})


def compare(args):
    if args.text is not None:
        if args.output:
            raise ValueError("Single-request comparison writes to stdout. Use --json for machine-readable output.")
        with ExitStack() as stack:
            reports = Comparer(args, stack).run(args.text)
        row = {"case": {"text": args.text}, "actual": reports, "corrected": None}
        if args.json:
            print(json.dumps(row, ensure_ascii=False))
        else:
            show_case(row)
        return
    dataset = checked_dataset(args, args.dataset)
    run = {"version": 1, "run_utc": now(), "configuration": fingerprint(args),
           "dataset": {**catalog_ref(args.dataset), "provenance": dataset.get("provenance")},
           "pending_rows": [], "rows": []}
    output = args.output or LOCAL / ("comparison-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f") + ".json")
    if output.exists():
        raise ValueError("Choose a new output path to preserve the existing comparison.")
    with ExitStack() as stack:
        comparer = Comparer(args, stack)
        for index, case in enumerate(dataset["examples"], 1):
            if case.get("metadata", {}).get("speech", {}).get("pending"):
                run["pending_rows"].append(index)
                continue
            run["rows"].append({"index": index, **evaluate_case(comparer, case)})
    rows = run["rows"]
    groups = {"all": rows}
    for row in rows:
        metadata = row["case"].get("metadata", {})
        if metadata:
            difficulty = metadata["difficulty"]
            modality = metadata["modality"]
            for name in (f"style/{difficulty}", f"input/{modality}", f"{modality}/{difficulty}"):
                groups.setdefault(name, []).append(row)
    run["summary"] = {name: {engine: summarize(group, engine) for engine in args.engines}
                      for name, group in groups.items()}
    run["corrected_summary"] = {}
    for name, group in groups.items():
        corrected = corrected_or_original(group)
        run["corrected_summary"][name] = {engine: summarize(corrected, engine) for engine in args.engines}
    run["transcript_corrections"] = sum(row["corrected"] is not None for row in rows)
    run["expected_labels"] = {}
    for name, group in groups.items():
        counts = Counter(dict.fromkeys(LABELS, 0))
        counts.update(label(row["case"]["expected"]["intention"]) for row in group
                      if row["case"]["expected"]["outcome"] == "recognized")
        run["expected_labels"][name] = dict(counts)
    save_json(output, run)
    for group, results in run["summary"].items():
        if group != "all" and not group.startswith("style/"):
            continue
        print(f"\n{group:20} exact    action    auto ok/bad   confirm ok/bad   clarify ok/extra")
        for engine, result in results.items():
            c = result["counts"]
            print(f"{engine:19} {c['exact']:>3}/{c['total']:<3}  "
                  f"{c['correct_intents_and_parameters']:>3}/{c['supported_actions']:<3}  "
                  f"{c['automatic_eligible_correct']:>5}/{c['automatic_eligible_incorrect']:<8}"
                  f"{c['requires_confirmation_correct']:>5}/{c['requires_confirmation_incorrect']:<11}"
                  f"{c['clarification_appropriate']:>5}/{c['clarification_unnecessary']}")
    print(f"\nReport saved to {output}. Pending spoken rows skipped: {len(run['pending_rows'])}.")


def inspect_row(args):
    run = read_json(args.report)
    row = next((row for row in run["rows"] if row["index"] == args.row), None)
    if row is None:
        raise ValueError(f"No completed row {args.row} in this report.")
    print("Expected:", json.dumps(row["case"]["expected"], ensure_ascii=False))
    show_case(row)
    for engine, signals in row["signals"].items():
        if signals:
            print(f"  {engine:10} {', '.join(signals)}")


def export_failures(args):
    source = read_json(args.report)
    indexes = set(args.rows)
    examples = []
    for row in source["rows"]:
        if row["index"] not in indexes:
            continue
        case = row["case"]
        if all(outcome(report) == case["expected"] and
               report["decision"]["status"] != "requires_clarification" for report in row["actual"].values()):
            print(f"Row {row['index']} matches all selected engines; exporting for policy or transcript review.")
        examples.append(case)
        indexes.remove(row["index"])
    if indexes:
        raise ValueError(f"Missing report rows: {sorted(indexes)}")
    if args.output.exists():
        raise ValueError("Choose a new development output path.")
    save_json(args.output, {"version": 1, "provenance": {
        "kind": "development_regression", "source_report": catalog_ref(args.report),
        "source_rows": args.rows, "catalog": source["configuration"]["catalog"],
    }, "examples": examples})
    print(f"Exported {len(examples)} rows to {args.output}. The source dataset stays unchanged.")


def installed_catalog(args):
    # GIO applies desktop-entry visibility and XDG precedence, as used by GNOME.
    script = """
        const Gio = imports.gi.Gio;
        print(JSON.stringify(Gio.AppInfo.get_all().filter(app => app.should_show())
            .map(app => ({display_name: app.get_display_name(), desktop_id: app.get_id()}))));
    """
    process = subprocess.run(["gjs", "-c", script], capture_output=True, text=True, check=False)
    if process.returncode:
        raise ValueError(f"Could not list desktop entries using GIO: {process.stderr.strip()}")
    entries = json.loads(process.stdout)
    apps = sorted((app for app in entries if app["display_name"] and app["display_name"].strip()
                   and re.fullmatch(r"[a-zA-Z0-9_.-]+\.desktop", app["desktop_id"] or "")),
                  key=lambda app: app["desktop_id"])
    if len(apps) != len(entries):
        print(f"Skipped {len(entries) - len(apps)} entries incompatible with the experimental catalog.")
    wanted = set(args.running)
    missing = wanted - {app["desktop_id"] for app in apps}
    if missing:
        raise ValueError(f"Unknown visible desktop IDs: {', '.join(sorted(missing))}")
    for app in apps:
        app["running"] = app["desktop_id"] in wanted
    if args.output.exists():
        raise ValueError("Choose a new catalog snapshot path.")
    with tempfile.TemporaryDirectory() as tmp:
        empty = Path(tmp) / "empty.json"
        save_json(empty, {"version": 1, "examples": []})
        def validate_catalog(path):
            args.catalog = path
            validate_native(args, empty)
        save_json(args.output, apps, validate_catalog)
    print(f"Saved {len(apps)} desktop application identities to {args.output}")


def parser():
    app = argparse.ArgumentParser(description=__doc__)
    app.add_argument("--binary", type=Path, default=ROOT / "target/release/isle-local-nlu")
    app.add_argument("--catalog", type=Path, default=ROOT / "datasets/grammar-applications.json")
    app.add_argument("--model-dir", type=Path, default=ROOT / "models/potion")
    app.add_argument("--semantic-config", type=Path)
    app.set_defaults(engines=list(ENGINES))
    commands = app.add_subparsers(dest="command", required=True)
    for command in ("collect", "validate", "compare", "voice"):
        sub = commands.add_parser(command)
        sub.add_argument("--dataset", type=Path, default=None if command == "voice" else DATASET)
        if command in ("voice", "compare"):
            sub.add_argument("--engines", nargs="+", choices=ENGINES, default=argparse.SUPPRESS)
        if command == "compare":
            sub.add_argument("--text")
            sub.add_argument("--output", type=Path)
            sub.add_argument("--json", action="store_true", help="emit JSON for --text")
        if command == "voice":
            sub.add_argument("--seconds", type=int, choices=range(1, 16), default=5)
            sub.add_argument("--whisper", default=helper_path())
            sub.add_argument("--whisper-model", choices=("tiny", "base", "small", "medium"), default="small")
            sub.add_argument("--language", default="en", help="Whisper language codes, or empty for detection")
    catalog = commands.add_parser("catalog")
    catalog.add_argument("--output", type=Path, default=LOCAL / "applications.json")
    catalog.add_argument("--running", action="append", default=[], metavar="DESKTOP_ID",
                         help="mark an app as running for this dry-run snapshot; repeat as needed")
    inspect = commands.add_parser("inspect")
    inspect.add_argument("report", type=Path)
    inspect.add_argument("row", type=int)
    export = commands.add_parser("export")
    export.add_argument("report", type=Path)
    export.add_argument("rows", nargs="+", type=int)
    export.add_argument("--output", type=Path, default=LOCAL / "development-regressions.json")
    return app


def stop(_signal, _frame):
    raise KeyboardInterrupt


def main():
    args = parser().parse_args()
    args.engines = list(dict.fromkeys(args.engines))
    args.binary = args.binary.resolve()
    signal.signal(signal.SIGTERM, stop)
    try:
        if args.command == "compare":
            compare(args)
        elif args.command == "validate":
            data = checked_dataset(args, args.dataset)
            print(f"Validated {len(data['examples'])} rows against {args.catalog}")
        elif args.command == "inspect":
            inspect_row(args)
        elif args.command == "export":
            export_failures(args)
        elif args.command == "catalog":
            installed_catalog(args)
        elif args.dataset is None:
            voice_loop(args, None)
        else:
            with dataset_lock(args.dataset):
                collection = Collection(args)
                if args.command == "collect":
                    collection.typed_loop()
                else:
                    voice_loop(args, collection)
    except (KeyboardInterrupt, EOFError):
        print("\nSession ended. Completed saves remain available.")
        return 130
    except (ValueError, RuntimeError, OSError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
