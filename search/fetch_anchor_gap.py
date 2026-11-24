#!/usr/bin/env python3
"""Fetch the anchor population OpenAlex hits that no facet row retrieved.

The v3 plan measured the anchor population at 28,887 on 2026-08-27 but never
fetched it: only the 42 facet rows were retrieved. So the often-written funnel
"28,887 -> 6,524" was never a filter that ran. This script closes that gap by
fetching the anchor population itself and subtracting the ids already on disk.

The window, the stage-1 filters, the anchor clause, the search field and the
select list are imported from run_facets.py rather than restated, so the new
records are retrieved under exactly the contract the facet rows were. If that
file changes, this one changes with it.

    OPENALEX_KEY='op://<vault>/<item>/credential' op run --no-masking -- \
        python3 search/fetch_anchor_gap.py count
    OPENALEX_KEY='op://<vault>/<item>/credential' op run --no-masking -- \
        python3 search/fetch_anchor_gap.py fetch

Resumable: pages are written to the store as they land, and a rerun resumes from
the last saved cursor.
"""
from __future__ import annotations

import json
import os
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_facets import (  # noqa: E402  — the retrieval contract, single source
    ANCHOR,
    SELECT,
    STAGE1,
    WINDOW,
    abstract_of,
    get,
    require_key,
)

REPO = Path(__file__).resolve().parent.parent
RESULTS = REPO / "search" / "results"
STORE = Path(os.environ.get("SURVEY_STORE", Path.home() / ".survey-store"))
OUT = STORE / "anchor-gap"
PAGES = OUT / "pages"
STATE = OUT / "fetch-state.json"
RUN_DATE = "2026-09-01"

FILTER = f"title_and_abstract.search:{urllib.parse.quote(ANCHOR)},{WINDOW},{STAGE1}"


def facet_ids() -> set[str]:
    """Every OpenAlex id already retrieved by a facet row."""
    ids = set()
    files = sorted(RESULTS.glob("T1-*.json"))
    if not files:
        sys.exit(f"no facet result files under {RESULTS}")
    for path in files:
        for work in json.loads(path.read_text(encoding="utf-8")):
            wid = work.get("id", "")
            if wid:
                ids.add(wid.rsplit("/", 1)[-1])
    print(f"{len(files)} facet files -> {len(ids):,} distinct ids already fetched")
    return ids


def anchor_count(key: str) -> int:
    url = f"https://api.openalex.org/works?filter={FILTER}&per-page=1&select=id"
    return get(url, key)["meta"]["count"]


def cmd_count() -> None:
    key = require_key()
    total = anchor_count(key)
    known = facet_ids()
    print(f"\nanchor population, measured {RUN_DATE}: {total:,}")
    print(f"already fetched by facet rows:        {len(known):,}")
    print(f"upper bound on the gap to fetch:      {total - len(known):,}")
    print(f"\npages at 200/page: ~{-(-total // 200)}")


def cmd_fetch() -> None:
    key = require_key()
    PAGES.mkdir(parents=True, exist_ok=True)
    known = facet_ids()

    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    cursor = state.get("cursor", "*")
    page_no = state.get("page", 0)
    total = state.get("total")
    seen = state.get("seen", 0)

    if cursor is None:
        print("fetch already complete; delete fetch-state.json to refetch")
        return

    t0 = time.time()
    while cursor:
        url = (f"https://api.openalex.org/works?filter={FILTER}&per-page=200"
               f"&cursor={urllib.parse.quote(cursor)}&select={SELECT}"
               f"&sort=cited_by_count:desc")
        data = get(url, key)
        if total is None:
            total = data["meta"]["count"]
            print(f"anchor population: {total:,}\n", flush=True)
        batch = data.get("results", [])
        if not batch:
            break

        page_no += 1
        seen += len(batch)
        # Keep only what no facet row already retrieved. The abstract is
        # reconstructed here so the stored record matches the facet records.
        gap = []
        for w in batch:
            short = w.get("id", "").rsplit("/", 1)[-1]
            if short in known:
                continue
            w["abstract"] = abstract_of(w)
            w.pop("abstract_inverted_index", None)
            w["_source"] = "anchor-gap"
            gap.append(w)

        if gap:
            (PAGES / f"page-{page_no:04d}.json").write_text(
                json.dumps(gap, indent=1), encoding="utf-8")

        cursor = data["meta"].get("next_cursor")
        STATE.write_text(json.dumps(
            {"cursor": cursor, "page": page_no, "total": total, "seen": seen,
             "run_date": RUN_DATE}, indent=1), encoding="utf-8")

        rate = seen / max(time.time() - t0, 1e-9)
        print(f"page {page_no:3} | seen {seen:6,}/{total:,} | "
              f"kept this page {len(gap):3} | {rate:.0f} rec/s", flush=True)
        time.sleep(0.3)

    kept = sum(len(json.loads(p.read_text())) for p in PAGES.glob("page-*.json"))
    print(f"\ndone: {seen:,} anchor records paged, {kept:,} not matched by any "
          f"facet row, written to {PAGES}")


def main() -> None:
    if len(sys.argv) < 2 or sys.argv[1] not in {"count", "fetch"}:
        sys.exit(__doc__)
    {"count": cmd_count, "fetch": cmd_fetch}[sys.argv[1]]()


if __name__ == "__main__":
    main()
