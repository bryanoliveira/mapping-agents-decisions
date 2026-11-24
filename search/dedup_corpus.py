#!/usr/bin/env python3
"""Stage 5 — whole-corpus deduplication over the screened population.

Each retrieval channel was deduplicated against itself, and
`build_broad_manifest.py` asserts the channels share no OpenAlex work id. That
assertion is true and insufficient: two different work ids for the same paper
pass it without complaint.

This clusters the whole screened population at once on four identity keys —
OpenAlex work id, normalized DOI, normalized title, abstract prefix — under the
same union-find and the same variant preference as `merge_corpus.py`: published
over preprint, then most cited. It runs after screening and before taxonomy
induction, because the taxonomy is the first stage where a double-counted work
distorts a number.

    python3 search/dedup_corpus.py            # report only
    python3 search/dedup_corpus.py --write    # write survivors + the cluster list

Writes `$SURVEY_STORE/dedup5/survivors.json` (the id list the taxonomy reads)
and `$SURVEY_STORE/dedup5/clusters.json` (every multi-record cluster, with the
kept id and the dropped ids, so any drop can be inspected).

Supersedes `$SURVEY_STORE/duplicate-groups.json`, which was built over the
4,151-record first-pass corpus and is not a measurement of this population.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
from collections import Counter, defaultdict

STORE = pathlib.Path(os.environ.get("SURVEY_STORE",
                                    pathlib.Path.home() / ".survey-store"))
SCREENING = os.environ.get("DEDUP_SCREENING", "screening5")
OUT = STORE / os.environ.get("DEDUP_OUT", "dedup5")

# Long enough that two abstracts sharing it are the same text, short enough to
# survive the trailing boilerplate publishers append.
ABSTRACT_PREFIX = 300


def norm_title(t: str | None) -> str:
    """Unicode-aware: stripping non-ASCII collapsed every CJK/Cyrillic title to
    the empty string and clustered them into one false group."""
    return re.sub(r"[^\w]+", "", (t or "").lower(), flags=re.UNICODE).replace("_", "")


def norm_doi(d: str | None) -> str | None:
    if not d:
        return None
    return re.sub(r"^https?://(dx\.)?doi\.org/", "", d.strip().lower())


def norm_abstract(a: str | None) -> str | None:
    if not a:
        return None
    text = re.sub(r"[^\w]+", " ", a.lower(), flags=re.UNICODE).strip()
    if len(text) < ABSTRACT_PREFIX:
        return None          # too short to be evidence of identity
    return text[:ABSTRACT_PREFIX]


def cluster(records: list[dict]) -> list[list[dict]]:
    parent: dict[str, str] = {}

    def find(x):
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[ra] = rb

    for w in records:
        wid = w["id"]
        find(wid)
        for key in filter(None, [
            f"doi:{norm_doi(w.get('doi'))}" if w.get("doi") else None,
            f"title:{norm_title(w.get('title'))}" if norm_title(w.get("title")) else None,
            f"abs:{norm_abstract(w.get('abstract'))}" if norm_abstract(w.get("abstract")) else None,
        ]):
            union(wid, key)

    groups = defaultdict(list)
    for w in records:
        groups[find(w["id"])].append(w)
    return list(groups.values())


def pick_canonical(variants: list[dict]) -> dict:
    """Published over preprint, then most cited, then the OpenAlex id — the last
    only so the choice is deterministic across runs."""
    return max(variants, key=lambda w: (bool(w.get("peer_reviewed")),
                                        w.get("cited_by_count") or 0,
                                        w["id"]))


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()

    meta = {}
    for line in open(STORE / "broad-manifest.jsonl"):
        r = json.loads(line)
        meta[r["id"]] = r

    kept, rejected = [], 0
    for line in open(STORE / SCREENING / "rows.jsonl"):
        row = json.loads(line)
        if not row["keep"]:
            rejected += 1
            continue
        m = meta.get(row["id"])
        if m is None:
            raise SystemExit(f"screened id {row['id']} is not in broad-manifest.jsonl")
        kept.append(m)

    print(f"screening   : {SCREENING}")
    print(f"kept rows   : {len(kept):,}   (rejected {rejected:,})")

    groups = cluster(kept)
    dupes = [g for g in groups if len(g) > 1]
    redundant = sum(len(g) - 1 for g in dupes)

    print(f"clusters    : {len(groups):,}")
    print(f"multi-record: {len(dupes):,} clusters holding {redundant:,} redundant records")
    print(f"DISTINCT    : {len(groups):,}   <- the count reported downstream")
    print()

    # Which key did the work? A cluster can be joined by more than one.
    by_key = Counter()
    cross = 0
    for g in dupes:
        dois = {norm_doi(w.get("doi")) for w in g if w.get("doi")}
        titles = {norm_title(w.get("title")) for w in g if norm_title(w.get("title"))}
        abstracts = {norm_abstract(w.get("abstract")) for w in g if norm_abstract(w.get("abstract"))}
        if len(dois) == 1 and len(g) > 1 and dois != {None}:
            by_key["shared DOI"] += 1
        if len(titles) == 1:
            by_key["shared normalized title"] += 1
        if len(abstracts) == 1 and abstracts != {None}:
            by_key["shared abstract prefix"] += 1
        if len({w.get("source") for w in g}) > 1:
            cross += 1
    print("cluster joined by (a cluster can be joined by more than one key):")
    for k, v in by_key.most_common():
        print(f"  {k:26} {v:4}")
    print(f"  {'spanning both channels':26} {cross:4}")
    print()

    print("largest clusters:")
    for g in sorted(dupes, key=len, reverse=True)[:8]:
        c = pick_canonical(g)
        print(f"  {len(g)}x  keep {c['id']}  {(c.get('title') or '')[:70]}")
        for w in g:
            if w["id"] != c["id"]:
                print(f"        drop {w['id']}  [{w.get('source')}] "
                      f"{(w.get('title') or '')[:60]}")

    if not args.write:
        print("\n(report only — pass --write to record survivors and clusters)")
        return

    OUT.mkdir(parents=True, exist_ok=True)
    survivors, cluster_records = [], []
    for g in groups:
        c = pick_canonical(g)
        survivors.append(c["id"])
        if len(g) > 1:
            cluster_records.append({
                "kept": c["id"],
                "kept_title": c.get("title"),
                "dropped": [{"id": w["id"], "title": w.get("title"),
                             "source": w.get("source"), "doi": w.get("doi")}
                            for w in g if w["id"] != c["id"]],
            })
    survivors.sort()
    (OUT / "survivors.json").write_text(json.dumps(survivors, indent=1))
    (OUT / "clusters.json").write_text(json.dumps(cluster_records, indent=1))
    print(f"\nwrote {OUT}/survivors.json  ({len(survivors):,} ids)")
    print(f"wrote {OUT}/clusters.json    ({len(cluster_records):,} clusters)")


if __name__ == "__main__":
    main()
