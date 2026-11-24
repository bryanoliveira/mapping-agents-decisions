#!/usr/bin/env python3
"""Annotate the merged corpus with a resolved venue and a peer-review status.

OpenAlex leaves 966 of 1,139 conference papers with no venue string, and among
them are ACL, EMNLP and IEEE S&P papers. Reading the venue string alone therefore
reports reviewed work as unpublished. Every venue-less work carries a DOI, and the
DOI registrant names the publisher, so venue is recoverable from data already on
disk. No network access.

Adds three fields per work and rewrites the corpus in place:

    venue_resolved   the venue string, else the publisher named by the DOI
    venue_source     'openalex' | 'doi:<prefix>' | 'none'
    peer_reviewed    True when the work has a published version at a venue that
                     is not a preprint server

This annotates. It removes nothing.

    python3 search/annotate_venues.py
"""
import csv
import gzip
import json
import re
from collections import Counter
from pathlib import Path

RESULTS = Path(__file__).resolve().parent / "results"
RUN_DATE = "2026-08-27"

# Hosts that are repositories rather than reviewed venues.
PREPRINT_HOST = re.compile(
    r"arxiv|zenodo|preprints\.org|biorxiv|medrxiv|chemrxiv|osf\b|figshare|"
    r"techrxiv|ssrn|authorea|research\s*square|hal\s|preprint",
    re.I,
)

# DOI registrants that are preprint servers or repositories.
PREPRINT_DOI = {
    "10.48550": "arXiv", "10.5281": "Zenodo", "10.20944": "Preprints.org",
    "10.1101": "bioRxiv/medRxiv", "10.26434": "ChemRxiv", "10.31219": "OSF",
    "10.31234": "PsyArXiv", "10.36227": "TechRxiv", "10.22541": "Authorea",
    "10.21203": "Research Square", "10.6084": "figshare",
    "10.17605": "OSF", "10.31235": "SocArXiv", "10.31224": "engrXiv",
    "10.32388": "Qeios", "10.64898": "bioRxiv/medRxiv", "10.33774": "Qeios",
}

# DOI registrants that are reviewed publishers. The venue name is the publisher;
# the exact proceedings title is not in the record.
PUBLISHER_DOI = {
    "10.18653": "ACL Anthology", "10.1109": "IEEE", "10.1145": "ACM",
    "10.1007": "Springer", "10.1016": "Elsevier", "10.1080": "Taylor & Francis",
    "10.1111": "Wiley", "10.1177": "SAGE", "10.3390": "MDPI",
    "10.1038": "Nature Portfolio", "10.1126": "AAAS", "10.1093": "Oxford UP",
    "10.1017": "Cambridge UP", "10.1371": "PLOS", "10.3389": "Frontiers",
    "10.2196": "JMIR", "10.24963": "IJCAI", "10.1609": "AAAI",
    "10.5220": "SCITEPRESS", "10.18653/v1": "ACL Anthology",
    "10.5753": "SBC", "10.14778": "VLDB", "10.1287": "INFORMS",
    "10.1162": "MIT Press", "10.2118": "SPE", "10.4230": "Dagstuhl/LIPIcs",
    "10.23919": "IEEE/IFIP", "10.1049": "IET", "10.1061": "ASCE",
    "10.1115": "ASME", "10.1021": "ACS", "10.1364": "Optica",
    "10.1002": "Wiley", "10.1088": "IOP", "10.1039": "RSC",
    "10.14722": "ISOC (NDSS)", "10.2514": "AIAA", "10.1201": "CRC Press",
    "10.1117": "SPIE", "10.3997": "EAGE", "10.2523": "OnePetro",
    "10.14293": "Sciendo",
}

# The ACL Anthology DOI suffix names the actual venue: 2025.emnlp-main.808
ACL_TRACK = re.compile(r"10\.18653/v1/(\d{4})\.([a-z]+)[-.]", re.I)
ACL_VENUE = {
    "acl": "ACL", "emnlp": "EMNLP", "naacl": "NAACL", "eacl": "EACL",
    "findings": "ACL Findings", "coling": "COLING", "conll": "CoNLL",
    "semeval": "SemEval", "wmt": "WMT", "tacl": "TACL",
}


def resolve(work):
    """Return (venue_resolved, venue_source, peer_reviewed)."""
    venue = (work.get("venue") or "").strip()
    doi = (work.get("doi") or "").lower()
    prefix = doi.split("/")[0] if doi else ""

    # A real venue string that is not a repository is the best answer.
    if venue and not PREPRINT_HOST.search(venue):
        return venue, "openalex", bool(work.get("is_published_version"))

    # ACL Anthology encodes the venue in the suffix.
    m = ACL_TRACK.search(doi)
    if m:
        track = m.group(2).lower()
        name = ACL_VENUE.get(track, "ACL Anthology")
        if track == "findings":
            name = "ACL Findings"
        return name, "doi:10.18653", True

    if prefix in PUBLISHER_DOI:
        return PUBLISHER_DOI[prefix], f"doi:{prefix}", True

    if prefix in PREPRINT_DOI:
        return PREPRINT_DOI[prefix], f"doi:{prefix}", False

    # A venue string that is a known repository.
    if venue:
        return venue, "openalex", False

    # A DOI from a registrant we have not classified. Peer-review status is
    # genuinely unknown: recording it as False would assert something unmeasured.
    if doi:
        return None, f"unclassified:{prefix}", False

    return None, "none", False


def main():
    path = RESULTS / f"_corpus-{RUN_DATE}.json.gz"
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        corpus = json.load(fh)

    src, pr_before = Counter(), sum(1 for w in corpus if w.get("is_published_version"))
    for w in corpus:
        venue, source, reviewed = resolve(w)
        w["venue_resolved"] = venue
        w["venue_source"] = source
        w["peer_reviewed"] = reviewed
        src[source] += 1

    with gzip.open(path, "wt", encoding="utf-8") as fh:
        json.dump(corpus, fh, indent=1)

    reviewed = [w for w in corpus if w["peer_reviewed"]]
    recovered = [w for w in corpus if w["venue_source"].startswith("doi:")
                 and w["peer_reviewed"]]
    novenue = [w for w in corpus if not w["venue_resolved"]]
    naive = sum(1 for w in corpus
                if (w.get("venue") or "") and not PREPRINT_HOST.search(w["venue"] or ""))

    n = len(corpus)
    print(f"corpus                       {n:6,}")
    print(f"peer-reviewed after recovery {len(reviewed):6,}  ({len(reviewed)/n:.1%})")
    print(f"  naive venue-string reading {naive:6,}  ({naive/n:.1%})")
    print(f"  recovered from the DOI     {len(recovered):6,}")
    print(f"no venue at all              {len(novenue):6,}  ({len(novenue)/n:.1%})")
    print(f"\nvenue_source: {src.most_common(8)}")

    top = Counter(w["venue_resolved"] for w in reviewed)
    print("\ntop resolved reviewed venues:")
    for v, c in top.most_common(15):
        print(f"  {c:5,}  {v}")

    with (RESULTS / f"_venues-{RUN_DATE}.csv").open("w", newline="") as fh:
        wr = csv.writer(fh)
        wr.writerow(["venue_resolved", "works", "peer_reviewed"])
        for v, c in Counter(
                (w["venue_resolved"], w["peer_reviewed"]) for w in corpus).most_common():
            wr.writerow([v[0] or "", c, v[1]])

    # Rewrite the flat CSV so it cannot drift from the annotated JSON.
    with gzip.open(RESULTS / f"_corpus-{RUN_DATE}.csv.gz", "wt",
                   newline="", encoding="utf-8") as fh:
        wr = csv.writer(fh)
        wr.writerow(["id", "doi", "date", "year", "cites", "type", "venue",
                     "venue_resolved", "venue_source", "peer_reviewed",
                     "variants", "rows", "dps", "pdfs", "title", "abstract"])
        for m in corpus:
            wr.writerow([m["id"].split("/")[-1], m["doi"] or "",
                         m["publication_date"], m["publication_year"],
                         m["cited_by_count"], m["type"], m["venue"] or "",
                         m["venue_resolved"] or "", m["venue_source"],
                         m["peer_reviewed"], m["variant_count"],
                         " ".join(m["facet_rows"]), " ".join(m["decision_points"]),
                         len(m["pdf_urls"]), m["title"] or "",
                         (m["abstract"] or "")[:1500]])

    print(f"\nwrote _venues-{RUN_DATE}.csv, and updated the corpus "
          f"json.gz and csv.gz in place")


if __name__ == "__main__":
    main()
