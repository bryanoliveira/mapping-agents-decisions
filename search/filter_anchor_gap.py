#!/usr/bin/env python3
"""Apply the facet pass's mechanical filters to the anchor-gap records.

The gap records fetched by fetch_anchor_gap.py get exactly the treatment the
19,913 facet records got, so the two sets can be pooled without an asymmetry
argument: cluster on the same identity keys (work id, DOI, normalized title,
arXiv id) using merge_corpus.py's own functions, then drop anything that is
already in the screened corpus, already a known duplicate, or a white paper by
the title rule.

No judgement is applied here. A record is dropped for being the same paper
twice, for having no abstract to screen, or for already being screened — never
for being uninteresting.

    python3 search/filter_anchor_gap.py

Writes $SURVEY_STORE/anchor-gap/manifest.jsonl (the records to screen) and
funnel.json (one count per drop route).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from merge_corpus import arxiv_of, cluster, norm_doi, norm_title  # noqa: E402
# M-2 from abstract_screening.py: non-research records excluded by the title
# rule, imported so the two cannot drift.
from abstract_screening import is_white_paper_title  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
STORE = Path(os.environ.get("SURVEY_STORE", Path.home() / ".survey-store"))
GAP = STORE / "anchor-gap"
PAGES = GAP / "pages"
OUT = GAP / "manifest.jsonl"
FUNNEL = GAP / "funnel.json"

MIN_ABSTRACT_CHARS = 100          # matches the facet pass's usable-abstract floor


def short(wid: str) -> str:
    return (wid or "").rsplit("/", 1)[-1]


def screened_identity() -> tuple[set[str], set[str], set[str]]:
    """Identity keys of everything already in the screened corpus."""
    ids, dois, titles = set(), set(), set()
    manifest = STORE / "manifest.jsonl"
    if not manifest.exists():
        sys.exit(f"no manifest at {manifest}")
    for line in open(manifest, encoding="utf-8"):
        if not line.strip():
            continue
        rec = json.loads(line)
        ids.add(short(rec.get("id", "")))
        if rec.get("doi"):
            dois.add(norm_doi(rec["doi"]))
        t = norm_title(rec.get("title") or rec.get("display_name"))
        if t:
            titles.add(t)
    return ids, dois, titles


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args()

    pages = sorted(PAGES.glob("page-*.json"))
    if not pages:
        sys.exit(f"no fetched pages under {PAGES}; run fetch_anchor_gap.py first")

    records = []
    for p in pages:
        records.extend(json.loads(p.read_text(encoding="utf-8")))
    fetched = len(records)

    known_ids, known_dois, known_titles = screened_identity()
    dup_groups = json.load(open(STORE / "duplicate-groups.json", encoding="utf-8"))
    known_dupes = {d for g in dup_groups for d in g.get("duplicates", [])}

    drops = Counter()
    kept = []
    for w in records:
        wid = short(w.get("id", ""))
        if is_white_paper_title(w.get("title") or w.get("display_name")):
            drops["M-2 white paper"] += 1
            continue
        if wid in known_dupes:
            drops["M-1 known duplicate"] += 1
            continue
        if wid in known_ids:
            drops["already screened (id)"] += 1
            continue
        if w.get("doi") and norm_doi(w["doi"]) in known_dois:
            drops["already screened (doi)"] += 1
            continue
        if norm_title(w.get("title") or w.get("display_name")) in known_titles:
            drops["already screened (title)"] += 1
            continue
        abstract = (w.get("abstract") or "").strip()
        if len(abstract) < MIN_ABSTRACT_CHARS:
            drops["no usable abstract"] += 1
            continue
        kept.append(w)

    # Deduplicate what remains against itself, on the same identity keys.
    before_selfdedup = len(kept)
    groups = cluster(kept)
    deduped = []
    for variants in groups:
        # Prefer a published variant, then the most cited, as merge_corpus does.
        variants.sort(key=lambda w: (
            0 if (w.get("type") and w["type"] != "preprint") else 1,
            -(w.get("cited_by_count") or 0),
        ))
        deduped.append(variants[0])
    drops["self duplicate"] = before_selfdedup - len(deduped)

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        for w in deduped:
            fh.write(json.dumps({
                "id": short(w["id"]),
                "openalex_id": w["id"],
                "doi": w.get("doi"),
                "arxiv": arxiv_of(w),
                "title": w.get("title") or w.get("display_name"),
                "abstract": w.get("abstract"),
                "publication_date": w.get("publication_date"),
                "publication_year": w.get("publication_year"),
                "type": w.get("type"),
                "cited_by_count": w.get("cited_by_count"),
                "open_access": w.get("open_access"),
                "primary_location": w.get("primary_location"),
                "best_oa_location": w.get("best_oa_location"),
                "language": w.get("language"),
                "topics": w.get("topics"),
                "source": "anchor-gap",
            }, ensure_ascii=False) + "\n")

    funnel = {
        "fetched_gap_records": fetched,
        "drops": dict(drops),
        "total_dropped": sum(drops.values()),
        "to_screen": len(deduped),
    }
    FUNNEL.write_text(json.dumps(funnel, indent=1), encoding="utf-8")

    print(f"fetched gap records      {fetched:,}")
    for route, n in drops.most_common():
        print(f"  -{n:6,}  {route}")
    print(f"{'-' * 34}\nto screen                {len(deduped):,}")
    print(f"\nwrote {OUT}\nwrote {FUNNEL}")


if __name__ == "__main__":
    main()
