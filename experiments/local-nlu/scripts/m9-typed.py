#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Import M9.1 browser responses, annotate blind, and freeze native/classifier gold data."""
import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import fcntl
import importlib.util
import json
from pathlib import Path
import re
import shutil
import sys
import tempfile
from types import SimpleNamespace

from human_common import ROOT, LABELS, digest, label, read_json, save_json, validate_native

PROTOCOL = "isle-m9.1-typed-v1"
COLLECTOR = ROOT / "evaluation/m9/participant.html"
COHORTS = ("independent", "project_familiar", "unsure")
CLASS_LABELS = (*LABELS, "unsupported", "non_actionable", "ambiguous", "missing_parameters")
OUTCOMES = ("recognized", "unsupported", "rejected", "ambiguous", "missing_parameters")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha_bytes(data):
    return hashlib.sha256(data).hexdigest()


def scenarios():
    source = COLLECTOR.read_text(encoding="utf-8")
    match = re.search(r'<script type="application/json" id="protocol">\s*(.*?)\s*</script>', source, re.S)
    if not match:
        raise ValueError("Missing embedded collection protocol")
    rows = json.loads(match[1])
    ids = [row[0] for row in rows]
    if len(ids) != 34 or len(set(ids)) != 34:
        raise ValueError("Collection protocol must contain 34 unique scenarios")
    return set(ids)


def no_duplicate_keys(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"Duplicate JSON key: {key}")
        result[key] = value
    return result


def session_from_bytes(raw, known, allow_partial=False):
    if len(raw) > 1_000_000:
        raise ValueError("Response file exceeds size limit")
    session = json.loads(raw, object_pairs_hook=no_duplicate_keys)
    required = {"version", "protocol", "participant_id", "cohort", "consent", "order", "responses"}
    if not isinstance(session, dict) or session.keys() != required:
        raise ValueError("Invalid response file fields")
    pid = session["participant_id"]
    if (type(session["version"]) is not int or session["version"] != 1 or session["protocol"] != PROTOCOL
            or session["consent"] is not True or session["cohort"] not in COHORTS
            or not isinstance(pid, str) or not re.fullmatch(r"[a-f0-9]{32}", pid)):
        raise ValueError("Invalid collection protocol, consent, cohort or participant ID")
    order, rows = session["order"], session["responses"]
    if (not isinstance(order, list) or not all(isinstance(item, str) for item in order)
            or len(order) != len(known) or set(order) != known):
        raise ValueError("Invalid scenario order")
    if not isinstance(rows, list) or len(rows) > len(order):
        raise ValueError("Invalid response sequence")
    if len(rows) != len(order) and not allow_partial:
        raise ValueError("Incomplete session; use --allow-partial only for intentional partial submissions")
    for index, row in enumerate(rows):
        if (not isinstance(row, dict) or row.keys() != {"scenario_id", "status", "text"}
                or row["scenario_id"] != order[index]):
            raise ValueError("Invalid scenario response order or fields")
        text = row["text"]
        if row["status"] == "skipped" and text is None:
            continue
        if (row["status"] != "answered" or not isinstance(text, str) or not text.strip()
                or len(text) > 2000 or any(c in text for c in "\r\n\x00")):
            raise ValueError("Invalid answer; expected one nonempty line or a recorded skip")
    return session


def run_dir(name):
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}", name):
        raise ValueError("Use a simple run name (letters, digits, hyphens, underscores)")
    return ROOT / "local/m9" / name


def private_bytes(path, data):
    with path.open("xb") as stream:
        path.chmod(0o600)
        stream.write(data)


def blind_rows(sessions):
    result = []
    for s in sessions:
        for row in s["responses"]:
            if row["status"] != "answered":
                continue
            key = sha_bytes((s["participant_id"] + ":" + row["scenario_id"]).encode())
            result.append({"case_id": key, "text": row["text"], "participant": s["participant_id"],
                           "cohort": s["cohort"], "scenario_id": row["scenario_id"]})
    return sorted(result, key=lambda row: row["case_id"])


def prepare(args):
    directory = run_dir(args.run)
    if directory.exists():
        raise ValueError("Run already exists; choose a new run name")
    known = scenarios()
    sources, sessions = {}, []
    for path in args.inputs:
        raw = path.read_bytes()
        session = session_from_bytes(raw, known, args.allow_partial)
        pid = session["participant_id"]
        if pid in sources:
            raise ValueError("Duplicate participant/session ID; choose exactly one submission per person")
        sources[pid] = raw
        sessions.append(session)
    if not sessions or not blind_rows(sessions):
        raise ValueError("No answered requests")
    catalog = args.catalog.read_bytes()
    if not isinstance(json.loads(catalog), list):
        raise ValueError("Catalog must be a JSON array")
    directory.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=".prepare-", dir=directory.parent))
    try:
        (temporary / "raw").mkdir(mode=0o700)
        for pid, raw in sources.items():
            private_bytes(temporary / "raw" / f"{pid}.json", raw)
        private_bytes(temporary / "catalog.json", catalog)
        save_json(temporary / "sources.json", {
            "protocol": PROTOCOL, "created_utc": now(), "collector_sha256": digest(COLLECTOR),
            "catalog_sha256": sha_bytes(catalog), "allow_partial": args.allow_partial,
            "raw_sha256": {pid: sha_bytes(raw) for pid, raw in sorted(sources.items())},
        })
        save_json(temporary / "blind.json", {"protocol": PROTOCOL, "rows": [
            {"case_id": row["case_id"], "text": row["text"], "reference": None}
            for row in blind_rows(sessions)]})
        temporary.rename(directory)
    finally:
        if temporary.exists():
            shutil.rmtree(temporary)
    print(f"Prepared {len(blind_rows(sessions))} answered requests from {len(sessions)} sessions in {directory}")
    print("Do not inspect raw files or run recognition until references are frozen.")


def load_run(directory):
    source = read_json(directory / "sources.json")
    if (source["protocol"] != PROTOCOL or source["collector_sha256"] != digest(COLLECTOR)
            or source["catalog_sha256"] != digest(directory / "catalog.json")):
        raise ValueError("Collector protocol or catalog changed since preparation")
    sessions = []
    known = scenarios()
    for pid, checksum in source["raw_sha256"].items():
        if not re.fullmatch(r"[a-f0-9]{32}", pid):
            raise ValueError("Invalid saved session ID")
        raw = (directory / "raw" / f"{pid}.json").read_bytes()
        if sha_bytes(raw) != checksum:
            raise ValueError("Raw submission changed")
        session = session_from_bytes(raw, known, source["allow_partial"])
        if session["participant_id"] != pid:
            raise ValueError("Saved participant ID mismatch")
        sessions.append(session)
    rows = blind_rows(sessions)
    queue = read_json(directory / "blind.json")
    if (queue["protocol"] != PROTOCOL or len(queue["rows"]) != len(rows)
            or any((r["case_id"], r["text"]) != (q["case_id"], q["text"])
                   for r, q in zip(rows, queue["rows"], strict=True))):
        raise ValueError("Blind queue text, IDs or order changed")
    return source, sessions, rows, queue


def projected_label(expected):
    kind = expected["outcome"]
    if kind == "recognized":
        return label(expected["intention"])
    if kind == "rejected":
        reason = expected["reason"]
        if reason == "compound_request":
            return "ambiguous"
        if reason in ("negated", "informational_question", "quoted_or_reported"):
            return "non_actionable"
        return "unsupported"
    return kind


def check_reference(ref):
    if not isinstance(ref, dict) or ref.keys() != {"expected", "classifier_label", "clarification_expected", "difficulty", "note"}:
        raise ValueError("Reference is incomplete or malformed")
    expected = ref["expected"]
    if (not isinstance(expected, dict) or expected.get("outcome") not in OUTCOMES
            or ref["classifier_label"] not in CLASS_LABELS or type(ref["clarification_expected"]) is not bool
            or ref["difficulty"] not in ("ordinary", "challenging") or not isinstance(ref["note"], str)):
        raise ValueError("Invalid annotation fields")
    projection = projected_label(expected)
    if expected["outcome"] == "recognized" and projection != ref["classifier_label"]:
        raise ValueError("Recognized typed intent and classifier reference disagree")
    if projection != ref["classifier_label"] and not ref["note"].strip():
        raise ValueError("Explain any difference between typed and classifier references")


def legacy_annotator():
    spec = importlib.util.spec_from_file_location("m9_legacy_annotator", ROOT / "scripts/human-eval.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@contextmanager
def run_lock(directory):
    # Match the existing collector lock naming; both annotation and freeze use it.
    import os
    fd = os.open(directory / "blind.json.lock", os.O_CREAT | os.O_WRONLY, 0o600)
    with os.fdopen(fd, "w") as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise ValueError("This run is already open for annotation or freeze") from error
        yield


def annotate(args):
    directory = run_dir(args.run)
    if (directory / "frozen").exists():
        raise ValueError("References are frozen; do not relabel after scoring")
    module = legacy_annotator()
    apps = read_json(directory / "catalog.json")
    print("Annotate the actual words, not the likely scenario. No recognizers are run here.")
    print("Classifier: a clear named-app request can be supported even if the app is absent/not running in the catalog.")
    print("Typed outcome: use the frozen catalog and existing execution contract. Ctrl-C resumes after the last saved row.")
    with run_lock(directory):
        if (directory / "frozen").exists():
            raise ValueError("References are frozen; do not relabel after scoring")
        _, _, _, queue = load_run(directory)
        for index, row in enumerate(queue["rows"], 1):
            if row["reference"] is not None:
                check_reference(row["reference"])
                continue
            print(f"\n{index}/{len(queue['rows'])}  Request: {row['text']!r}")
            expected = module.expected_outcome(apps)
            default = projected_label(expected)
            classifier = module.choose("Classifier reference (text only, before catalog availability)", CLASS_LABELS, default)
            clarify = module.choose("Would clarification be appropriate?", ("yes", "no"),
                                    "yes" if expected["outcome"] in ("ambiguous", "missing_parameters") else "no") == "yes"
            difficulty = module.choose("Wording difficulty", ("ordinary", "challenging"), "ordinary")
            note = input("Reference rationale (required if classifier differs from typed projection): ").strip()
            ref = {"expected": expected, "classifier_label": classifier, "clarification_expected": clarify,
                   "difficulty": difficulty, "note": note}
            check_reference(ref)
            row["reference"] = ref
            save_json(directory / "blind.json", queue)
    print("Annotation complete. Review blind.json for reference quality before freezing; never inspect model predictions first.")


def freeze(args):
    directory = run_dir(args.run)
    with run_lock(directory):
        freeze_locked(args, directory)


def freeze_locked(args, directory):
    target = directory / "frozen"
    if target.exists():
        raise ValueError("Frozen dataset already exists; never overwrite it")
    if not args.reviewed or not args.annotation_note.strip():
        raise ValueError("Review references blind and provide --reviewed and an honest --annotation-note")
    source, sessions, rows, queue = load_run(directory)
    for q in queue["rows"]:
        check_reference(q["reference"])
    staging = Path(tempfile.mkdtemp(prefix=".freeze-", dir=directory))
    try:
        private_bytes(staging / "catalog.json", (directory / "catalog.json").read_bytes())
        files = {"catalog.json": digest(staging / "catalog.json")}
        summaries = {}
        for cohort in COHORTS:
            group = [(r, q["reference"]) for r, q in zip(rows, queue["rows"], strict=True) if r["cohort"] == cohort]
            members = [s for s in sessions if s["cohort"] == cohort]
            summaries[cohort] = {"sessions": len(members), "answered": len(group),
                "skipped": sum(r["status"] == "skipped" for s in members for r in s["responses"]),
                "unpresented": sum(len(s["order"]) - len(s["responses"]) for s in members),
                "labels": dict(Counter(ref["classifier_label"] for _, ref in group))}
            if not group:
                continue
            examples, classification = [], []
            for row, ref in group:
                expected = ref["expected"]
                gold = ref["classifier_label"]
                capability = True if gold in LABELS else False if gold == "unsupported" else None
                metadata = {"modality": "typed", "difficulty": ref["difficulty"], "supported": capability,
                            "clarification_expected": ref["clarification_expected"], "capability_note": ref["note"],
                            "case_id": row["case_id"], "participant": row["participant"],
                            "scenario_id": row["scenario_id"], "cohort": cohort}
                examples.append({"text": row["text"], "category": "m9_typed", "expected": expected, "metadata": metadata})
                tag = {"negated": "negated", "informational_question": "informational", "quoted_or_reported": "reported",
                       "compound_request": "compound"}.get(expected.get("reason"))
                if expected.get("ambiguity", {}).get("kind") == "alternatives":
                    tag = "alternatives"
                classification.append({"text": row["text"], "label": gold, "tags": [tag] if tag else [],
                    "legacy_expected": expected, "case_id": row["case_id"], "participant": row["participant"],
                    "scenario_id": row["scenario_id"], "cohort": cohort})
            native = staging / f"{cohort}-typed.json"
            data = {"version": 1, "provenance": {"kind": "independent_human" if cohort == "independent" else "human_project_familiar_or_uncertain",
                     "protocol": PROTOCOL, "cohort": cohort, "annotation_note": args.annotation_note,
                     "catalog": {"path": str((target / "catalog.json").resolve()), "sha256": files["catalog.json"]}}, "examples": examples}
            save_json(native, data, lambda path: validate_native(SimpleNamespace(binary=args.binary.resolve(), catalog=staging / "catalog.json"), path))
            labels_path = staging / f"{cohort}-classification.json"
            save_json(labels_path, classification)
            files[native.name], files[labels_path.name] = digest(native), digest(labels_path)
        save_json(staging / "manifest.json", {"protocol": PROTOCOL, "frozen_utc": now(),
            "annotation_note": args.annotation_note, "collector_sha256": source["collector_sha256"],
            "sources_sha256": digest(directory / "sources.json"), "blind_sha256": digest(directory / "blind.json"),
            "raw_sha256": source["raw_sha256"], "native_validation_binary_sha256": digest(args.binary),
            "files": files, "cohorts": summaries})
        staging.rename(target)
    finally:
        if staging.exists():
            shutil.rmtree(staging)
    print(f"Frozen references: {target}")
    for cohort, counts in summaries.items():
        print(f"  {cohort}: {counts['sessions']} sessions, {counts['answered']} answered, {counts['skipped']} skipped, {counts['unpresented']} unpresented")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("prepare"); p.add_argument("run"); p.add_argument("inputs", nargs="+", type=Path)
    p.add_argument("--catalog", type=Path, default=ROOT / "datasets/grammar-applications.json")
    p.add_argument("--allow-partial", action="store_true")
    p = sub.add_parser("annotate"); p.add_argument("run")
    p = sub.add_parser("freeze"); p.add_argument("run"); p.add_argument("--reviewed", action="store_true")
    p.add_argument("--annotation-note", required=True)
    p.add_argument("--binary", type=Path, default=ROOT / "target/release/isle-local-nlu")
    args = parser.parse_args()
    try:
        {"prepare": prepare, "annotate": annotate, "freeze": freeze}[args.command](args)
    except (KeyboardInterrupt, EOFError):
        print("\nStopped. Completed reference saves remain available.")
        return 130
    except (ValueError, KeyError, TypeError, OSError, RuntimeError, StopIteration) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
