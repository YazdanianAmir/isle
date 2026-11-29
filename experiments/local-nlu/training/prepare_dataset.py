#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Expand independently authored split sources, audit, and freeze JSON datasets."""
import argparse
from collections import Counter
from itertools import combinations
from pathlib import Path
import random
import re
import unicodedata

from common import LABELS, LOCAL, ROOT, SEED, SPLITS, SUPPORTED, digest, read_json, write_json

CORPUS = Path(__file__).with_name("corpus")
SLOTS = {
    "app": {
        "train": ("Firefox", "Chromium", "Obsidian", "LibreOffice Writer", "VLC", "Audacity",
                  "Thunderbird", "Signal", "GNOME Text Editor", "GIMP", "Files", "Steam",
                  "Calculator", "Inkscape", "Podcasts", "Maps", "Blender", "Spotify",
                  "Kdenlive", "Document Viewer", "Weather", "Cheese", "Boxes", "Geary"),
        "validation": ("Krita", "FileZilla", "KeePassXC", "Deja Dup", "Evince", "LMMS"),
        "test": ("Wireshark", "Zotero", "Flatseal", "Darktable", "Scribus", "Pinta",
                 "Celluloid", "Foliate", "HandBrake", "Dconf Editor"),
    },
    "level": {
        "train": ("0%", "5 percent", "10%", "fifteen percent", "20 percent", "25%",
                  "thirty percent", "35%", "40 percent", "forty-five percent", "50%",
                  "55 percent", "sixty percent", "65%", "70 percent", "75 percent",
                  "80%", "eighty-five percent", "90%", "a hundred percent"),
        "validation": ("19%", "twenty-one percent", "32%", "forty-two percent",
                       "58 percent", "seventy-nine percent"),
        "test": ("eleven percent", "23%", "thirty-eight percent", "47 percent",
                 "fifty-three percent", "66%", "eighty-one percent", "97%"),
    },
    "delta": {
        "train": ("one percent", "3%", "5 percent", "seven percent", "10%", "twelve percent"),
        "validation": ("6%", "nine percent", "14 percent"),
        "test": ("two percent", "4%", "eleven percent"),
    },
}
TAGS = {
    "direct", "polite", "indirect", "conversational", "speech", "non_native", "absolute",
    "relative", "negated", "informational", "reported", "hypothetical", "observation",
    "unsupported_related", "unsupported_other", "conflict", "alternatives", "compound",
    "unknown_reference", "missing", "screenshot_referent", "long", "lexical_contrast",
}
DERIVED = (
    ("negated", "Don't {}."),
    ("negated", "Please do not {}."),
    ("negated", "Whatever you do, don't {} right now."),
    ("reported", 'The setup guide says, “{}.”'),
    ("reported", "My colleague's example was to {}."),
    ("reported", 'I heard someone say “{}.”'),
    ("informational", "How would I {} myself?"),
    ("informational", "What's the usual way to {}?"),
    ("hypothetical", "Suppose I wanted to {} tomorrow."),
    ("hypothetical", "If this were my own laptop I might {}."),
)


def normalize(text):
    return re.sub(r"[\W_]+", " ", unicodedata.normalize("NFKC", text).casefold()
                  .replace("’", "'").replace("'", "")).strip()


def skeleton(text):
    """Mask known slots and digits for a stricter cross-split exact check."""
    for values in SLOTS.values():
        phrases = {normalize(value) for variants in values.values() for value in variants}
        pattern = "|".join(sorted(phrases, key=lambda p: (-len(p), p)))
        text = re.sub(r"\b(?:" + pattern + r")\b", " slot ", text)
    return " ".join(re.sub(r"\b\d+\b", " slot ", text).split())


def parse_source(path, split, historical):
    groups = []
    rng = random.Random(f"{SEED}:{split}")
    lines = path.read_text(encoding="utf-8").splitlines()
    families = set()
    for line_number, line in enumerate(lines, 1):
        if not line or line.startswith("#"):
            continue
        if line.startswith("@"):
            name, label, *tags = line[1:].split()
            if name in families or label not in LABELS or not tags or set(tags) - TAGS:
                raise ValueError(f"{path}:{line_number}: invalid family, label or tags")
            families.add(name)
            groups.append((name, label, tags, []))
            continue
        if not groups or not line.strip():
            raise ValueError(f"{path}:{line_number}: missing family header or utterance")
        name, label, tags, rows = groups[-1]
        slots = re.findall(r"\{(\w+)\}", line)
        if len(slots) > 1 or set(slots) - SLOTS.keys():
            raise ValueError(f"{path}:{line_number}: expected at most one known slot")
        batch = 0
        if slots:
            slot = slots[0]
            size = {"app": 10, "level": 8, "delta": 6}[slot] if split == "train" else 2
            pool = list(SLOTS[slot][split])
            rng.shuffle(pool)
            for value in pool:
                expanded = line.format(**{slot: value})
                if normalize(expanded) in historical:
                    continue
                rows.append(row(expanded, name, label, tags, line_number, "slot_expansion"))
                batch += 1
                if batch == size:
                    break
            if batch != size:
                raise ValueError(f"{path}:{line_number}: not enough independent slot values")
        else:
            rows.append(row(line, name, label, tags, line_number, "authored"))
    if any(not rows for _, _, _, rows in groups):
        raise ValueError(f"{path}: empty family")
    return [record for _, _, _, rows in groups for record in rows]


def row(text, family, label, tags, source_line, origin):
    return dict(text=text, label=label, family=family, tags=tags,
                origin=origin, source_line=source_line, provenance="ai_authored_m8.1")


def derived_non_actions(rows, historical):
    rng = random.Random(SEED)
    derived = []
    occupied = {normalize(item["text"]) for item in rows} | historical
    for label in SUPPORTED:
        eligible = [item for item in rows if item["label"] == label
                    and "direct" in item["tags"]]
        rng.shuffle(eligible)
        for index, command in enumerate(eligible[:20]):
            tag, frame = DERIVED[index % len(DERIVED)]
            text = command["text"].rstrip(".!?")
            text = frame.format(text[0].lower() + text[1:])
            key = normalize(text)
            if key not in occupied:
                occupied.add(key)
                derived.append(row(text, command["family"], "non_actionable",
                                   [tag, "lexical_contrast"], command["source_line"],
                                   "train_speech_act_contrast"))
    return derived


def historical_texts():
    """Exclude existing wording without taking paraphrase seeds from old examples."""
    texts = set()
    sources = list(sorted((ROOT / "datasets").glob("*.json")))
    assisted = ROOT / "local" / "assisted-voice.json"
    if assisted.exists():
        sources.append(assisted)
    for source in sources:
        data = read_json(source)
        for example in data.get("examples", []) if isinstance(data, dict) else []:
            if isinstance(example.get("text"), str):
                texts.add(normalize(example["text"]))
            speech = example.get("metadata", {}).get("speech", {})
            for key in ("corrected", "intended_words"):
                if isinstance(speech.get(key), str):
                    texts.add(normalize(speech[key]))
    return texts, {str(path.relative_to(ROOT)): digest(path) for path in sources}


def audit(partitions, historical=()):
    seen, family_split, signatures = {}, {}, {}
    for split, rows in partitions.items():
        for item in rows:
            text = normalize(item["text"])
            family = item["family"]
            if not text or item["label"] not in LABELS or not item["tags"]:
                raise ValueError(f"invalid row in {split}: {item}")
            if text in seen:
                previous = seen[text]
                problem = "contradictory labels" if previous["label"] != item["label"] else "duplicate"
                raise ValueError(f"{problem}: {item['text']} ({previous['family']}, {family})")
            if text in historical:
                raise ValueError(f"historical overlap: {item['text']}")
            if family_split.setdefault(family, split) != split:
                raise ValueError(f"family leakage: {family}")
            signature = skeleton(text)
            if signatures.setdefault(signature, split) != split:
                raise ValueError(f"cross-split masked template: {item['text']}")
            seen[text] = item
    # Report advisory lexical similarity after masking. Shared vocabulary alone is
    # expected, so review these pairs alongside the author-declared family split.
    samples = {split: {skeleton(normalize(item["text"])): item for item in rows}
               for split, rows in partitions.items()}
    wells = []
    for left, right in combinations(partitions, 2):
        left_words = {text: set(text.split()) for text in samples[left]}
        for other, item in samples[right].items():
            words = set(other.split())
            for source, source_words in left_words.items():
                size = len(words & source_words)
                if size >= 4 and size / len(words | source_words) >= 0.8:
                    wells.append([left, right, samples[left][source]["text"], item["text"]])
    return wells


def prepare(output):
    historical, history_hashes = historical_texts()
    partitions = {split: parse_source(CORPUS / f"{split}.txt", split, historical)
                  for split in SPLITS}
    partitions["train"].extend(derived_non_actions(partitions["train"], historical))
    similar = audit(partitions, historical)
    manifest = {
        "schema": 1, "provenance": "AI-authored English; human validation has not been performed",
        "seed": SEED, "split": "separately authored families and disjoint app/level pools",
        "historical_exclusion_sha256": history_hashes,
        "sources": {split: digest(CORPUS / f"{split}.txt") for split in SPLITS},
        "prepare_sha256": digest(Path(__file__)),
        "near_overlap_advisories": similar, "splits": {},
    }
    for split, rows in partitions.items():
        counts = Counter(item["label"] for item in rows)
        if set(counts) != set(LABELS):
            raise ValueError(f"{split} lacks labels: {set(LABELS) - counts.keys()}")
        path = output / f"{split}.json"
        write_json(path, rows)
        manifest["splits"][split] = dict(
            count=len(rows), labels=dict(sorted(counts.items())), sha256=digest(path),
            families=len({item["family"] for item in rows}),
            origins=dict(Counter(item["origin"] for item in rows)),
            source_lines=len({item["source_line"] for item in rows}),
            tags=dict(sorted(Counter(tag for item in rows for tag in item["tags"]).items())),
        )
    write_json(output / "manifest.json", manifest)
    for split, info in manifest["splits"].items():
        print(split, info["count"], info["families"], info["sha256"])
    print("Lexical similarity advisories:", len(similar))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=LOCAL / "data")
    args = parser.parse_args()
    prepare(args.output)


if __name__ == "__main__":
    main()
