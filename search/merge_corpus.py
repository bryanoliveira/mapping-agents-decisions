#!/usr/bin/env python3
"""Merge the retained facet records into one deduplicated corpus.

Implements search-plan-v3 section 9.1: cluster on identity, then choose each
field from the most reliable variant and keep the union of every source link.

    python3 search/merge_corpus.py

Reads search/results/T1-*.json, writes search/results/_corpus-<date>.json plus
a flat CSV for reading. Read-only against the network: no API calls.
"""
import argparse
import csv
import gzip
import json
import re
from collections import defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
RESULTS = REPO / "search" / "results"
RUN_DATE = "2026-08-27"


def norm_title(t):
    """Lowercase, punctuation and whitespace collapsed, subtitle retained.

    Keeps every alphanumeric character in any script, not only ASCII. Stripping
    non-ASCII made every Cyrillic, Greek and CJK title normalize to the empty
    string, so they all shared one identity key and clustered into a single
    false duplicate group. Six such records were merged into one in the
    anchor-gap pass before this was fixed on 2026-09-01.
    """
    return re.sub(r"[^\w]+", "", (t or "").lower(), flags=re.UNICODE).replace("_", "")


def norm_doi(d):
    if not d:
        return None
    return re.sub(r"^https?://(dx\.)?doi\.org/", "", d.strip().lower())


def arxiv_of(work):
    ids = work.get("ids") or {}
    for value in list(ids.values()) + [(work.get("primary_location") or {}).get("landing_page_url")]:
        if not isinstance(value, str):
            continue
        m = re.search(r"arxiv\.org/(?:abs|pdf)/([0-9]{4}\.[0-9]{4,5})", value)
        if m:
            return m.group(1)
    return None


def is_published(work):
    if work.get("type") and work["type"] != "preprint":
        return True
    return (work.get("primary_location") or {}).get("version") == "publishedVersion"


def cluster(records):
    """Union-find over the identity keys: work id, DOI, normalized title, arXiv id."""
    parent = {}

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
            f"title:{norm_title(w.get('title') or w.get('display_name'))}",
            f"arxiv:{arxiv_of(w)}" if arxiv_of(w) else None,
        ]):
            union(wid, key)

    groups = defaultdict(list)
    for w in records:
        groups[find(w["id"])].append(w)
    return list(groups.values())


def all_links(variants):
    """Every route to the document, ordered by download preference, none discarded."""
    pdfs, landings, seen_pdf, seen_land = [], [], set(), set()

    def rank(loc):
        version = (loc.get("version") or "")
        if version == "publishedVersion":
            return 0
        if version == "acceptedVersion":
            return 1
        if "arxiv" in (loc.get("pdf_url") or "").lower():
            return 2
        return 3

    locs = []
    for w in variants:
        for loc in (w.get("locations") or []):
            locs.append(loc)
        primary = w.get("primary_location")
        if primary:
            locs.append(primary)
        best = w.get("best_oa_location")
        if best:
            locs.append(best)
    for loc in sorted(locs, key=rank):
        pdf = loc.get("pdf_url")
        if pdf and pdf not in seen_pdf:
            seen_pdf.add(pdf)
            pdfs.append({
                "url": pdf,
                "version": loc.get("version"),
                "license": loc.get("license"),
                "source": ((loc.get("source") or {}).get("display_name")),
            })
        land = loc.get("landing_page_url")
        if land and land not in seen_land:
            seen_land.add(land)
            landings.append(land)
    return pdfs, landings


def merge(variants):
    """One record per cluster. The published version is the paper; see plan 9.1."""
    published = [w for w in variants if is_published(w)]
    if published:
        canonical = max(published, key=lambda w: len(json.dumps(w)))
    else:
        with_doi = [w for w in variants if w.get("doi")]
        pool = with_doi or variants
        canonical = max(pool, key=lambda w: len(json.dumps(w)))

    field_sources = {}

    def pick(field, fallback_key=None):
        """Published value wins; a preprint fills a gap only when it is empty."""
        value = canonical.get(field)
        if value:
            field_sources[field] = "published" if published else "best-preprint"
            return value
        others = [w for w in variants if w is not canonical and w.get(field)]
        if not others:
            return value
        best = max(others, key=fallback_key) if fallback_key else others[0]
        field_sources[field] = "gap-filled from " + best["id"]
        return best.get(field)

    abstract = pick("abstract", fallback_key=lambda w: len(w.get("abstract") or ""))
    authorships = pick("authorships", fallback_key=lambda w: len(w.get("authorships") or []))
    preprints = [w for w in variants if not is_published(w)]

    refs = set()
    for w in variants:
        refs.update(w.get("referenced_works") or [])
    topics, keywords, rows, dps = {}, {}, set(), set()
    for w in variants:
        for t in (w.get("topics") or []):
            topics[t.get("id")] = t
        for k in (w.get("keywords") or []):
            keywords[k.get("id") or k.get("display_name")] = k
        if w.get("_facet_row"):
            rows.add(w["_facet_row"])
        if w.get("_decision_points"):
            dps.update(x.strip() for x in w["_decision_points"].split(","))

    pdfs, landings = all_links(variants)
    return {
        "id": canonical["id"],
        "title": pick("title"),
        "publication_date": pick("publication_date"),
        "publication_year": pick("publication_year"),
        "type": canonical.get("type"),
        "venue": ((canonical.get("primary_location") or {}).get("source") or {}).get("display_name"),
        "doi": norm_doi(canonical.get("doi")),
        "abstract": abstract,
        "authorships": authorships,
        "is_published_version": bool(published),
        "field_sources": field_sources,
        "cited_by_count": max((w.get("cited_by_count") or 0) for w in variants),
        "cited_by_count_per_variant": {w["id"]: w.get("cited_by_count") for w in variants},
        "first_posted_date": min((w.get("publication_date") for w in preprints), default=None),
        "referenced_works": sorted(refs),
        "topics": list(topics.values()),
        "keywords": list(keywords.values()),
        # every route kept, ordered by preference
        "openalex_ids": sorted({w["id"] for w in variants}),
        "dois": sorted({norm_doi(w.get("doi")) for w in variants if w.get("doi")}),
        "arxiv_ids": sorted({a for a in (arxiv_of(w) for w in variants) if a}),
        "pdf_urls": pdfs,
        "landing_page_urls": landings,
        "is_oa": any(w.get("open_access", {}).get("is_oa") for w in variants),
        # provenance: which facet rows found this paper
        "facet_rows": sorted(rows),
        "decision_points": sorted(dps),
        # distinct works merged, NOT raw rows: a work found by six facet rows
        # arrives six times and is one variant, not six.
        "variant_count": len({w["id"] for w in variants}),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.parse_args()

    files = sorted(RESULTS.glob("T1-*.json"))
    if not files:
        raise SystemExit("no T1-*.json in search/results/ — run run_facets.py first")
    records, per_row = [], {}
    for f in files:
        rows = json.loads(f.read_text())
        per_row[f.stem.split("-2026")[0]] = len(rows)
        records.extend(rows)

    clusters = cluster(records)
    merged = [merge(c) for c in clusters]
    merged.sort(key=lambda m: -(m["cited_by_count"] or 0))

    out = RESULTS / f"_corpus-{RUN_DATE}.json.gz"
    with gzip.open(out, "wt", encoding="utf-8") as fh:
        json.dump(merged, fh, indent=1)

    with gzip.open(RESULTS / f"_corpus-{RUN_DATE}.csv.gz", "wt",
                   newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "doi", "date", "year", "cites", "type", "venue",
                    "variants", "rows", "dps", "pdfs", "title", "abstract"])
        for m in merged:
            w.writerow([m["id"].split("/")[-1], m["doi"] or "", m["publication_date"],
                        m["publication_year"], m["cited_by_count"], m["type"],
                        m["venue"] or "", m["variant_count"], " ".join(m["facet_rows"]),
                        " ".join(m["decision_points"]), len(m["pdf_urls"]),
                        m["title"] or "", (m["abstract"] or "")[:1500]])

    raw = len(records)
    distinct_ids = len({w["id"] for w in records})
    print(f"rows on disk:          {len(files)}")
    print(f"raw records fetched:   {raw:,}")
    print(f"distinct work ids:     {distinct_ids:,}"
          f"   (-{raw - distinct_ids:,} same work returned by several facet rows)")
    print(f"distinct works merged: {len(merged):,}"
          f"   (-{distinct_ids - len(merged):,} duplicate records of the same paper,"
          f" {(distinct_ids - len(merged)) / distinct_ids * 100:.1f}%)")
    multi = sum(1 for m in merged if m["variant_count"] > 1)
    print(f"works with >1 record:        {multi:,}")
    cross = sum(1 for m in merged if len(m["facet_rows"]) > 1)
    print(f"works found by >1 facet row: {cross:,}")
    pub = sum(1 for m in merged if m["is_published_version"])
    print(f"works with a published version: {pub:,} ({pub / len(merged) * 100:.0f}%)")
    gapfilled = sum(1 for m in merged
                    if any("gap-filled" in v for v in m["field_sources"].values()))
    print(f"  of which gap-filled from a preprint: {gapfilled:,}")
    nopdf = sum(1 for m in merged if not m["pdf_urls"])
    print(f"works with no PDF link: {nopdf:,} ({nopdf / len(merged) * 100:.0f}%)")
    print(f"\nwrote {out.name} and .csv")


if __name__ == "__main__":
    main()
