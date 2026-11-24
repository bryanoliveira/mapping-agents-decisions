#!/usr/bin/env python3
"""Run the tier-1 facet rows of search-plan-v3 against OpenAlex and retain every record.

Reads the facet table from search/search-plan-v3.md so the plan stays the single
source of truth: no query is duplicated here.

One JSON file per row under search/results/, written as soon as the row finishes,
so an interrupted run keeps everything already fetched. A row whose file exists
is skipped, which makes the script resumable.

Requires OPENALEX_KEY in the environment. Run under `op run` so the key never
reaches a command line or a file:

    OPENALEX_KEY='op://<vault>/<item>/credential' op run --no-masking -- \
        python3 search/run_facets.py
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
PLAN = REPO / "search" / "search-plan-v3.md"
OUT = REPO / "search" / "results"
RUN_DATE = "2026-08-27"

WINDOW = "from_publication_date:2017-01-01,to_publication_date:2026-08-01"
STAGE1 = "type:article|preprint|conference-paper|book-chapter|review,is_paratext:false,has_abstract:true"

ANCHOR = (
    '(("LLM agent" OR "large language model agent" OR "language model agent" OR '
    '"LLM-based agent" OR "LLM-powered agent" OR "multi-agent LLM" OR '
    '"LLM-based multi-agent") OR (("agentic AI" OR "agentic workflow" OR '
    '"tool-using agent" OR "AI agent" OR "autonomous agent") AND '
    '(LLM OR "large language model" OR GPT)))'
)

# Every location, so the download phase has alternatives when one route fails.
SELECT = ",".join([
    "id", "doi", "ids", "title", "display_name", "publication_date",
    "publication_year", "type", "cited_by_count", "primary_location",
    "locations", "best_oa_location", "open_access", "authorships",
    "abstract_inverted_index", "keywords", "topics", "referenced_works",
    "language", "is_paratext",
])

# No per-row cap: every row is fetched to exhaustion. A capped row is a silent
# recall loss that no later stage can recover, and the metered budget is not the
# binding constraint — the full 42 rows are ~99 pages, ~990 of 10,000 daily
# credits. See plan section 8.


def parse_facets():
    """Live facet rows have 12 columns; the discarded-forms table has 6."""
    rows = []
    for line in PLAN.read_text(encoding="utf-8").splitlines():
        if not line.startswith("| T1-"):
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) != 12:
            continue
        facet = cells[3].strip()
        if facet.startswith("`") and facet.endswith("`"):
            facet = facet[1:-1]
        rows.append({
            "id": cells[0],
            "dps": cells[1],
            "facet": facet,
            "expected": int(cells[5].replace(",", "")),
        })
    return rows


def get(url, key, tries=4):
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {key}"})
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < tries - 1:
                wait = 20 * (attempt + 1)
                print(f"      429, waiting {wait}s", flush=True)
                time.sleep(wait)
                continue
            raise
        except Exception:
            if attempt < tries - 1:
                time.sleep(5 * (attempt + 1))
                continue
            raise


def abstract_of(work):
    idx = work.get("abstract_inverted_index")
    if not idx:
        return ""
    pos = {}
    for term, places in idx.items():
        for p in places:
            pos[p] = term
    return " ".join(pos[k] for k in sorted(pos))


def fetch_row(row, key):
    query = f"{ANCHOR} AND {row['facet']}"
    filt = f"title_and_abstract.search:{urllib.parse.quote(query)},{WINDOW},{STAGE1}"
    records, cursor, total = [], "*", None
    while cursor:
        url = (f"https://api.openalex.org/works?filter={filt}&per-page=200"
               f"&cursor={cursor}&select={SELECT}&sort=cited_by_count:desc")
        data = get(url, key)
        if total is None:
            total = data["meta"]["count"]
        batch = data.get("results", [])
        if not batch:
            break
        records.extend(batch)
        cursor = data["meta"].get("next_cursor")
        time.sleep(0.3)
    for w in records:
        w["abstract"] = abstract_of(w)
        w.pop("abstract_inverted_index", None)
        w["_facet_row"] = row["id"]
        w["_decision_points"] = row["dps"]
    return records, total


def require_key():
    key = os.environ.get("OPENALEX_KEY")
    if not key:
        sys.exit("OPENALEX_KEY is not set; run under `op run`.")
    return key


def count_hits(row, key):
    """The row's hit count only: per-page=1, meta.count, no records fetched."""
    query = f"{ANCHOR} AND {row['facet']}"
    filt = f"title_and_abstract.search:{urllib.parse.quote(query)},{WINDOW},{STAGE1}"
    url = f"https://api.openalex.org/works?filter={filt}&per-page=1&select=id"
    return get(url, key)["meta"]["count"]


def main():
    key = require_key()
    OUT.mkdir(parents=True, exist_ok=True)
    rows = parse_facets()
    print(f"{len(rows)} facet rows parsed from {PLAN.name}\n", flush=True)

    summary = []
    for i, row in enumerate(rows, 1):
        path = OUT / f"{row['id']}-{RUN_DATE}.json"
        if path.exists():
            existing = json.loads(path.read_text())
            print(f"[{i:2}/{len(rows)}] {row['id']:9} cached  {len(existing):4} records",
                  flush=True)
            summary.append({"row": row["id"], "hits": None,
                            "fetched": len(existing), "cached": True})
            continue
        try:
            records, total = fetch_row(row, key)
        except Exception as e:                      # noqa: BLE001
            print(f"[{i:2}/{len(rows)}] {row['id']:9} ERROR   {e}", flush=True)
            summary.append({"row": row["id"], "error": str(e)})
            (OUT / "_errors.json").write_text(json.dumps(summary, indent=1))
            continue
        path.write_text(json.dumps(records, indent=1))
        complete = total is not None and len(records) >= total
        drift = "" if total == row["expected"] else f"  (plan says {row['expected']:,})"
        flag = "" if complete else f"  INCOMPLETE {len(records)}/{total}"
        print(f"[{i:2}/{len(rows)}] {row['id']:9} {total:5,} hits -> "
              f"{len(records):4} saved{flag}{drift}", flush=True)
        summary.append({"row": row["id"], "hits": total, "fetched": len(records),
                        "complete": complete, "expected": row["expected"]})
        (OUT / f"_summary-{RUN_DATE}.json").write_text(json.dumps(summary, indent=1))

    (OUT / f"_summary-{RUN_DATE}.json").write_text(json.dumps(summary, indent=1))
    done = [s for s in summary if s.get("fetched") is not None]
    print(f"\n{len(done)}/{len(rows)} rows on disk, "
          f"{sum(s['fetched'] for s in done):,} records total")
    partial = [s for s in summary if s.get("complete") is False]
    if partial:
        print(f"INCOMPLETE rows: {[p['row'] for p in partial]}")
    errs = [s for s in summary if "error" in s]
    if errs:
        print(f"ERRORS on {len(errs)} rows: {[e['row'] for e in errs]}")
        sys.exit(1)


if __name__ == "__main__":
    main()
