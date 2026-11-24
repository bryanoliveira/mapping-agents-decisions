#!/usr/bin/env python3
"""Build the second-screening store manifest, outside the repo.

Reads the FROZEN first-screening outputs and the cached OpenAlex results, and
writes one manifest row per included work to the store. Nothing in the repo is
modified.

    python3 search/build_store_manifest.py

Store layout (all outside the repo, under $SURVEY_STORE):

    manifest.jsonl      one row per included work, the work list for this pass
    batches/            batch input files handed to subagents
    extractions/        one JSONL per batch, written by the subagents
    fulltext/           retrieved full text, for later consulting

The confidence marker is peer-review status plus citation count. Neither is ever
a selection gate: the authors' decision on 2026-08-29 was that peer-review status
marks confidence in extracted evidence and does not decide what gets read.
"""

from __future__ import annotations

import glob
import json
import os
import re
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STORE = Path(os.environ.get("SURVEY_STORE", Path.home() / ".survey-store"))

# Venues whose deposits are not peer reviewed regardless of the record's type.
PREPRINT_VENUES = {
    "arxiv", "zenodo", "preprints.org", "biorxiv/medrxiv", "biorxiv",
    "medrxiv", "ssrn", "researchsquare", "research square", "osf",
    "techrxiv", "hal", "none", "",
}

# The nine categories of the 2026-08-27 first-pass screening brief, copied
# verbatim from the retired search/category_counts.py (removed 2026-09-05;
# readable at `git show c08fb72:search/category_counts.py`), which was the
# authoritative mapping behind the counts of that era. Do not redefine
# them here: an independent mapping silently disagrees with the published numbers
# (an earlier draft of this file merged planning into tool surface and produced
# 1,494 against the manuscript's 1,740).
CATEGORIES = {
    "A1": ("Authorization, identity and isolation",
           ["DP-15", "DP-16", "DP-09", "DP-18", "DP-41", "DP-40"]),
    "A2": ("Adversarial input and supply chain",
           ["DP-12", "DP-17"]),
    "B":  ("Durable execution and recovery",
           ["DP-19", "DP-20", "DP-10", "DP-39"]),
    "C":  ("Multi-agent coordination",
           ["DP-23", "DP-24", "DP-25", "DP-22"]),
    "D":  ("Evaluation, and what a result supports",
           ["DP-30", "DP-31", "DP-32", "DP-13", "DP-14"]),
    "E":  ("Operations, observability and governance",
           ["DP-37", "DP-21", "DP-38", "DP-29", "DP-34"]),
    "F":  ("Memory, retrieval and context",
           ["DP-07", "DP-08", "DP-11", "DP-33"]),
    "G":  ("Tool surface and planning structure",
           ["DP-03", "DP-04", "DP-01", "DP-02", "DP-05", "DP-06"]),
    "H":  ("Humans around the agent",
           ["DP-35", "DP-36", "DP-26", "DP-27", "DP-28"]),
}

# The four categories read in full text in the first pass. The other five were
# never read beyond the abstract, which is what this second pass exists to fix.
READ_IN_FULL = {"C", "D", "F", "G"}

DP_TO_CATEGORY: dict[str, list[str]] = {}
for _key, (_name, _dps) in CATEGORIES.items():
    for _dp in _dps:
        DP_TO_CATEGORY.setdefault(_dp, []).append(_key)


def load_decisions() -> dict[str, dict]:
    """Included works only, from the frozen first-screening decisions."""
    out: dict[str, dict] = {}
    pattern = str(REPO / "search/screening/shard-*.decisions.jsonl")
    for path in sorted(glob.glob(pattern)):
        if "PRESERVED" in path:
            continue  # a preserved earlier run, not the accepted decisions
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if str(rec.get("decision", "")).lower() == "include":
                    out[rec["id"]] = rec
    return out


def load_records() -> dict[str, dict]:
    """Title, venue, type, year and abstract for every screened work."""
    out: dict[str, dict] = {}
    pattern = str(REPO / "search/screening/shard-[0-9][0-9].json")
    for path in sorted(glob.glob(pattern)):
        with open(path, encoding="utf-8") as handle:
            data = json.load(handle)
        items = data if isinstance(data, list) else (
            data.get("works") or data.get("records") or []
        )
        for rec in items:
            wid = re.sub(r".*/", "", str(rec.get("id", "")))
            if wid:
                out[wid] = rec
    return out


def load_citations() -> dict[str, int]:
    """Citation counts from the cached OpenAlex result files."""
    out: dict[str, int] = {}
    for path in glob.glob(str(REPO / "search/results/*.json")):
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (json.JSONDecodeError, OSError):
            continue
        items = data if isinstance(data, list) else (
            data.get("results") or data.get("works") or []
        )
        if not isinstance(items, list):
            continue
        for rec in items:
            if not isinstance(rec, dict):
                continue
            wid = re.sub(r".*/", "", str(rec.get("id", "")))
            if wid.startswith("W") and "cited_by_count" in rec:
                out[wid] = rec["cited_by_count"] or 0
    return out


def is_peer_reviewed(record: dict) -> bool:
    venue = str(record.get("venue") or "").strip().lower()
    rec_type = str(record.get("type") or "").strip().lower()
    if venue in PREPRINT_VENUES:
        return False
    return rec_type in {"article", "conference-paper", "book-chapter", "review"}


def categories_for(decision: dict) -> list[str]:
    seen: list[str] = []
    for dp in decision.get("decision_points") or []:
        for cat in DP_TO_CATEGORY.get(dp, []):
            if cat not in seen:
                seen.append(cat)
    return seen


def main() -> int:
    decisions = load_decisions()
    records = load_records()
    citations = load_citations()

    STORE.mkdir(parents=True, exist_ok=True)
    for sub in ("batches", "extractions", "fulltext"):
        (STORE / sub).mkdir(exist_ok=True)

    rows, missing_record, missing_citation, uncategorised = [], 0, 0, 0
    for wid, decision in sorted(decisions.items()):
        record = records.get(wid)
        if record is None:
            missing_record += 1
            continue
        if wid not in citations:
            missing_citation += 1
        cats = categories_for(decision)
        if not cats:
            uncategorised += 1
        rows.append({
            "id": wid,
            "title": record.get("title"),
            "venue": record.get("venue"),
            "type": record.get("type"),
            "year": record.get("year"),
            "abstract": record.get("abstract"),
            "cited_by": citations.get(wid, 0),
            "peer_reviewed": is_peer_reviewed(record),
            "first_route": decision.get("route"),
            "first_signal": decision.get("signal"),
            "decision_points": decision.get("decision_points") or [],
            "evidence_role": decision.get("evidence_role"),
            "categories": cats,
        })

    manifest = STORE / "manifest.jsonl"
    with open(manifest, "w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    print(f"included works:        {len(decisions)}")
    print(f"manifest rows written: {len(rows)}  -> {manifest}")
    if missing_record:
        print(f"  WITHOUT a shard record: {missing_record}")
    if missing_citation:
        print(f"  without a citation count: {missing_citation}")
    print(f"  without any category:     {uncategorised}")

    peer = sum(1 for r in rows if r["peer_reviewed"])
    print(f"peer reviewed: {peer}  not peer reviewed: {len(rows) - peer}")

    print("\nper category (a work may hold more than one):")
    for key, (name, _dps) in CATEGORIES.items():
        n = sum(1 for r in rows if key in r["categories"])
        depth = "full-text read" if key in READ_IN_FULL else "ABSTRACT DEPTH ONLY"
        print(f"  {key:<3} {name:<38} {n:>5}   ({depth})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
