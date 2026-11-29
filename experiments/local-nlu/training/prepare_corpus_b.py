#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Prepare the M8.1b corpus from reviewed utterances and aligned semantic contrasts."""
import argparse
from collections import Counter
from pathlib import Path
import re

from common import LABELS, LOCAL, ROOT, SPLITS, checked_split, digest, write_json
from evaluate import PROBES
from prepare_dataset import SLOTS, TAGS, audit, historical_texts, normalize, skeleton

RUN = LOCAL / "milestone8.1b"
CORPUS = Path(__file__).with_name("corpus8.1b")
ALTERNATIVES = re.compile(r"\{([^{}]+)\}")
# Explicitly reserve these applications for the new evaluation partitions.
NEW_APPS = {
    "validation": ("Sioyek", "Meld", "Geany Preview", "Mousai", "Okular", "Tilix",
                   "Rhythmbox", "TeXstudio", "Xournal++", "Clapper", "Shortwave", "CubicSDR"),
    "test": ("Joplin", "Nautilus Preview", "Ghostwriter", "FreeCAD", "Audacious",
             "Amberol", "NewsFlash", "Remmina", "Zettlr", "Ungoogled Chromium",
             "Guvcview", "Tiled", "Ferdium", "Tauon Music Box", "Seahorse", "Geary Beta"),
}
MASK_APPS = ("Screenshot", *NEW_APPS["validation"], *NEW_APPS["test"],
             *(app for names in SLOTS["app"].values() for app in names))
APP_PATTERN = re.compile(r"\b(?:" + "|".join(
    sorted({re.escape(normalize(app)) for app in MASK_APPS}, key=lambda x: (-len(x), x))) + r")\b")


def mask(text):
    return skeleton(APP_PATTERN.sub(" slot ", normalize(text)))


def parse(path, split):
    rows = []
    family = None
    for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line or line.startswith("#"):
            continue
        if line.startswith("@"):
            name, declared, *tags = line[1:].split()
            labels = declared.split(",")
            if any(label not in LABELS for label in labels) or not tags or set(tags) - TAGS:
                raise ValueError(f"{path}:{line_number}: invalid label or tags")
            family = f"8.1b/{name}"
            continue
        if family is None:
            raise ValueError(f"{path}:{line_number}: missing family header")
        alternatives = [match.group(1).split("|") for match in ALTERNATIVES.finditer(line)]
        if any(len(values) != len(labels) or len(set(values)) < 2 for values in alternatives):
            raise ValueError(f"{path}:{line_number}: expected aligned alternatives")
        if bool(alternatives) != (len(labels) > 1):
            raise ValueError(f"{path}:{line_number}: expected one text per output label")
        for index, label in enumerate(labels):
            utterance = ALTERNATIVES.sub(lambda match: match.group(1).split("|")[index], line)
            if "{" in utterance or "}" in utterance or not normalize(utterance):
                raise ValueError(f"{path}:{line_number}: invalid utterance")
            rows.append(dict(text=utterance, label=label, family=family, tags=tags,
                             source_line=line_number, split=split, source=path.name,
                             origin="authored_contrast" if alternatives else "authored",
                             provenance="ai_authored_m8.1b"))
    return rows


def new_audit(partitions, historical):
    advisories = audit(partitions, historical)
    signatures = {}
    stats = {}
    for split, rows in partitions.items():
        seen = Counter()
        for item in rows:
            key = mask(item["text"])
            if signatures.setdefault(key, split) != split:
                raise ValueError(f"cross-split app/level template: {item['text']}")
            seen[key] += 1
            for forbidden, names in NEW_APPS.items():
                if forbidden == split:
                    continue
                if any(re.search(r"\b" + re.escape(normalize(name)) + r"\b",
                                 normalize(item["text"])) for name in names):
                    raise ValueError(f"reserved {forbidden} app in {split}: {item['text']}")
        stats[split] = dict(distinct_masked_templates=len(seen), largest_masked_group=max(seen.values()),
                            repeated_masked_rows=sum(count - 1 for count in seen.values()),
                            repeated_masked_templates={key: count for key, count in seen.items() if count > 2})
    return stats, advisories


def prepare(output, original):
    if (output / "manifest.json").exists():
        raise ValueError("output already contains a frozen corpus")
    historical, hashes = historical_texts()
    historical.update(normalize(text) for text, *_ in PROBES)
    for split in SPLITS:
        path = original / f"{split}.json"
        previous = checked_split(original, split)
        hashes[str(path.relative_to(ROOT))] = digest(path)
        if split == "train":
            reusable = previous
        else:
            historical.update(normalize(item["text"]) for item in previous)
    partitions = {split: parse(CORPUS / f"{split}.txt", split) for split in SPLITS}
    old_training_texts = {normalize(item["text"]) for item in reusable}
    for split in ("validation", "test"):
        if any(normalize(item["text"]) in old_training_texts for item in partitions[split]):
            raise ValueError(f"{split} reuses an original M8.1 training utterance")
    occupied = {normalize(item["text"]) for rows in partitions.values() for item in rows}
    historical_masks = {mask(text): text for text in sorted(historical)}
    previous_rows = []
    for item in reusable:
        if item["origin"] != "authored" or mask(item["text"]) in historical_masks:
            continue
        if normalize(item["text"]) in occupied or normalize(item["text"]) in historical:
            continue
        previous_rows.append(dict(item, family=f"8.1/{item['family']}", source="m8.1-train",
                                  origin="reused_literal", split="train"))
    partitions["train"].extend(previous_rows)
    stats, near = new_audit(partitions, historical)
    historical_echoes = {split: [
        dict(text=item["text"], normalized_reference=historical_masks[mask(item["text"])])
        for item in rows if mask(item["text"]) in historical_masks
    ] for split, rows in partitions.items()}
    manifest = dict(
        schema=1, version="8.1b-v1", provenance="AI-authored; no independent human validation",
        split="separately authored grouped contrasts; reserved validation and test application names",
        historical_exclusion_sha256=hashes, prepare_sha256=digest(Path(__file__)),
        sources={split: digest(CORPUS / f"{split}.txt") for split in SPLITS},
        near_overlap_advisories=near, historical_masked_echoes=historical_echoes, splits={},
    )
    for split, rows in partitions.items():
        counts = Counter(item["label"] for item in rows)
        if set(counts) != set(LABELS):
            raise ValueError(f"{split} lacks labels: {set(LABELS) - counts.keys()}")
        path = output / f"{split}.json"
        write_json(path, rows)
        manifest["splits"][split] = dict(
            count=len(rows), sha256=digest(path), labels=dict(sorted(counts.items())),
            families=len({item["family"] for item in rows}),
            source_lines=len({(item["source"], item["source_line"]) for item in rows}),
            origins=dict(Counter(item["origin"] for item in rows)),
            tags=dict(sorted(Counter(tag for item in rows for tag in item["tags"]).items())),
            **stats[split],
        )
    write_json(output / "manifest.json", manifest)
    for split, info in manifest["splits"].items():
        print(split, info["count"], info["families"], info["sha256"])
    print("cross-split lexical advisories", len(near))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=RUN / "data-v1")
    parser.add_argument("--original", type=Path, default=LOCAL / "data")
    options = parser.parse_args()
    prepare(options.output, options.original)
