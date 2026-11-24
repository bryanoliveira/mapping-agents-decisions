#!/usr/bin/env python3
"""Find near-duplicate works the exact-title merge missed.

The retrieval merge collapses records whose normalised titles match exactly. Two
kinds of duplicate survive that, and screeners found both:

1. Near-identical titles — a preprint retitled before publication, a plural
   added, a word substituted. `Persona-as-a-Service` against
   `Persona-as-a-Software`.
2. **Identical abstracts under different titles.** `LLM-Driven DAG Planning with
   Topological Execution` and `DAG and Topological sort to reduce unnecessary
   reasoning by LLMs` are one deposit of the OctaMind system under consecutive
   Zenodo DOIs. No title comparison can catch this pair; the abstracts are the
   same text.

    python3 search/find_near_duplicates.py            # report
    python3 search/find_near_duplicates.py --write    # also write the JSON list

Title comparison is blocked on the first six tokens and abstract comparison on a
token-set signature, so both passes are linear in the corpus. Pairs are reported
with both ids, both years, and their peer-review status, so the EC-5 duplicate
rule can be applied to the surviving includes with the published version kept.

This reports; it does not delete. Removing a record is a screening decision.
"""
import argparse
import difflib
import gzip
import json
import re
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CORPUS = ROOT / "results" / "_corpus-2026-08-27.json.gz"
OUT = ROOT / "results" / "near-duplicates.json"
THRESHOLD = 0.93
ABSTRACT_THRESHOLD = 0.95


def norm(title):
    t = re.sub(r"[^a-z0-9 ]+", " ", (title or "").lower())
    return re.sub(r"\s+", " ", t).strip()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    args = ap.parse_args()

    with gzip.open(CORPUS, "rt", encoding="utf-8") as fh:
        works = json.load(fh)

    blocks = defaultdict(list)
    for w in works:
        n = norm(w.get("title"))
        toks = n.split()
        if len(toks) >= 3:
            blocks[" ".join(toks[:6])].append((n, w))

    pairs = []
    seen_pairs = set()
    for group in blocks.values():
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                score = difflib.SequenceMatcher(None, a[0], b[0]).ratio()
                if score > THRESHOLD:
                    key = tuple(sorted((a[1]["id"], b[1]["id"])))
                    seen_pairs.add(key)
                    pairs.append((score, a[1], b[1], "title"))

    # Second pass: identical or near-identical abstracts under different titles.
    # A deposit re-titled between versions keeps its abstract, so the abstract is
    # the stronger signal. Block on a signature of the abstract's first tokens.
    abs_blocks = defaultdict(list)
    for w in works:
        a = norm(w.get("abstract"))
        if len(a) >= 120:
            abs_blocks[" ".join(a.split()[:8])].append((a, w))

    for group in abs_blocks.values():
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                a, b = group[i], group[j]
                key = tuple(sorted((a[1]["id"], b[1]["id"])))
                if key in seen_pairs:
                    continue
                score = difflib.SequenceMatcher(None, a[0][:1500], b[0][:1500]).ratio()
                if score > ABSTRACT_THRESHOLD:
                    seen_pairs.add(key)
                    pairs.append((score, a[1], b[1], "abstract"))

    pairs.sort(key=lambda p: -p[0])
    by_kind = Counter(p[3] for p in pairs)
    print(f"{len(pairs)} near-duplicate pairs across {len(works):,} works "
          f"({len(pairs)/len(works):.2%})")
    print(f"  matched on title: {by_kind['title']}, on abstract: {by_kind['abstract']}\n")

    records = []
    for score, a, b, kind in pairs:
        # Prefer the peer-reviewed record; fall back to the older deposit.
        keep, drop = (a, b) if (a.get("peer_reviewed") and not b.get("peer_reviewed")) else \
                     (b, a) if (b.get("peer_reviewed") and not a.get("peer_reviewed")) else \
                     ((a, b) if (a.get("publication_year") or 9999) <= (b.get("publication_year") or 9999) else (b, a))
        records.append({
            "score": round(score, 3),
            "keep": keep["id"].split("/")[-1],
            "drop": drop["id"].split("/")[-1],
            "keep_title": keep.get("title"),
            "drop_title": drop.get("title"),
            "keep_peer_reviewed": bool(keep.get("peer_reviewed")),
            "drop_peer_reviewed": bool(drop.get("peer_reviewed")),
            "keep_year": keep.get("publication_year"),
            "drop_year": drop.get("publication_year"),
            "matched_on": kind,
        })
        print(f"{score:.3f} [{kind}]  keep {records[-1]['keep']} ({records[-1]['keep_year']}, "
              f"reviewed={records[-1]['keep_peer_reviewed']})  "
              f"drop {records[-1]['drop']} ({records[-1]['drop_year']}, "
              f"reviewed={records[-1]['drop_peer_reviewed']})")
        print(f"       {keep.get('title')[:100]}")
        print(f"       {drop.get('title')[:100]}")

    if args.write:
        OUT.write_text(json.dumps(records, indent=1), encoding="utf-8")
        print(f"\nwrote {OUT}")


if __name__ == "__main__":
    main()
