#!/usr/bin/env python3
"""Build the broad-search screening manifest: the whole stage-2 population.

The target pipeline's stage 1 is one general LLM-agents query and stage 2 is
"distinct works that carry an abstract". Two retrievals together make up that
population, and they are disjoint by construction:

  * the 42 facet rows      -> search/results/_corpus-2026-08-27.json.gz, 6,524
  * the anchor clause gap  -> $SURVEY_STORE/anchor-gap/manifest.jsonl, 8,192

`fetch_anchor_gap.py` fetched every anchor record that no facet row matched, so
the union is the anchor population under the stage-1 filters, deduplicated and
filtered by the same mechanical rules. Overlap is asserted to be zero here
rather than assumed: if the two ever intersect, the union is not a clean funnel
and this exits instead of writing a manifest that double-counts.

Output records carry the keys the screener reads (id, title, abstract) plus the
metadata later stages need, and a `source` field recording which retrieval found
each work, so the funnel stays decomposable after pooling.

    python3 search/build_broad_manifest.py
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STORE = Path(os.environ.get("SURVEY_STORE", Path.home() / ".survey-store"))

FACET = ROOT / "search" / "results" / "_corpus-2026-08-27.json.gz"
ANCHOR = STORE / "anchor-gap" / "manifest.jsonl"
OUT = STORE / "broad-manifest.jsonl"


def short(work_id: str) -> str:
    return (work_id or "").rstrip("/").split("/")[-1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args()

    if not FACET.exists():
        sys.exit(f"no facet corpus at {FACET}")
    if not ANCHOR.exists():
        sys.exit(f"no anchor-gap manifest at {ANCHOR}")

    facet = json.load(gzip.open(FACET, "rt", encoding="utf-8"))
    anchor = [json.loads(l) for l in open(ANCHOR, encoding="utf-8") if l.strip()]

    out: dict[str, dict] = {}
    for w in facet:
        wid = short(w["id"])
        out[wid] = {
            "id": wid,
            "title": w.get("title") or "",
            "abstract": w.get("abstract") or "",
            "doi": w.get("doi"),
            "publication_date": w.get("publication_date"),
            "cited_by_count": w.get("cited_by_count"),
            "peer_reviewed": w.get("peer_reviewed"),
            "source": "facet",
        }

    collisions = []
    for r in anchor:
        wid = short(r.get("openalex_id") or r.get("id"))
        if wid in out:
            collisions.append(wid)
            continue
        out[wid] = {
            "id": wid,
            "title": r.get("title") or "",
            "abstract": r.get("abstract") or "",
            "doi": r.get("doi"),
            "publication_date": r.get("publication_date"),
            "cited_by_count": r.get("cited_by_count"),
            "best_oa_location": r.get("best_oa_location"),
            "source": "anchor-gap",
        }

    if collisions:
        sys.exit(f"facet and anchor-gap overlap on {len(collisions)} ids "
                 f"(e.g. {collisions[:5]}); the union would double-count")

    # Stage 2 requires an abstract. One facet record (W7125128830) carries an
    # empty abstract string and was never screened in the earlier pass either,
    # so it is dropped here by the same rule rather than sent to the model with
    # nothing to read. Dropped by counted route, never silently.
    dropped_no_abstract = [w["id"] for w in out.values() if not w["abstract"].strip()]
    for wid in dropped_no_abstract:
        del out[wid]

    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as fh:
        for w in out.values():
            fh.write(json.dumps(w, ensure_ascii=False) + "\n")

    print(f"facet corpus      {len(facet)}")
    print(f"anchor-gap        {len(anchor)}")
    print(f"overlap           0 (asserted)")
    print(f"dropped, no abstract  {len(dropped_no_abstract)} {dropped_no_abstract}")
    print(f"broad manifest    {len(out)}  -> {OUT}")


if __name__ == "__main__":
    main()
