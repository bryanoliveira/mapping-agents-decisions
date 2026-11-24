#!/usr/bin/env python3
"""Confirm every retained facet row holds its complete result set.

A row cached from an earlier run carries no hit count, so its completeness is
inherited rather than measured. This asks the live index for each row's count
(per-page=1, meta.count only, no records) and compares it against the records on
disk, so truncation is detected instead of assumed.

    OPENALEX_KEY='op://<vault>/<item>/credential' op run --no-masking -- \
        python3 search/verify_complete.py
"""
import json
import sys

from run_facets import OUT, RUN_DATE, count_hits, parse_facets, require_key


def main():
    key = require_key()
    rows = parse_facets()
    summary = {s["row"]: s for s in
               json.loads((OUT / f"_summary-{RUN_DATE}.json").read_text())}

    verified, short, missing = [], [], []
    for i, row in enumerate(rows, 1):
        path = OUT / f"{row['id']}-{RUN_DATE}.json"
        if not path.exists():
            missing.append(row["id"])
            print(f"[{i:2}/{len(rows)}] {row['id']:9} NO FILE", flush=True)
            continue
        have = len(json.loads(path.read_text()))
        hits = count_hits(row, key)
        ok = have >= hits
        (verified if ok else short).append(row["id"])
        flag = "" if ok else f"  SHORT by {hits - have}"
        print(f"[{i:2}/{len(rows)}] {row['id']:9} {hits:5,} hits, "
              f"{have:5,} on disk{flag}", flush=True)
        summary[row["id"]] = {"row": row["id"], "hits": hits, "fetched": have,
                              "complete": ok, "expected": row["expected"]}

    (OUT / f"_summary-{RUN_DATE}.json").write_text(
        json.dumps(sorted(summary.values(), key=lambda s: s["row"]), indent=1))

    total_hits = sum(s["hits"] for s in summary.values())
    total_have = sum(s["fetched"] for s in summary.values())
    print(f"\n{len(verified)}/{len(rows)} rows verified complete")
    print(f"live hits {total_hits:,}   records on disk {total_have:,}")
    if short:
        print(f"SHORT rows: {short}")
    if missing:
        print(f"MISSING files: {missing}")
    if short or missing:
        sys.exit(1)


if __name__ == "__main__":
    main()
