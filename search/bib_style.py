"""One citation style for every generated bibliography (make_bib.py and
make_foundations.py in each paper folder).

OpenAlex venue names are inconsistent ("arXiv" vs "arXiv (Cornell University)",
lower-case series names, "A/B" duplicates), and every entry used to be @misc with
an OpenAlex id in the note. This maps a record to a standard BibTeX entry:
arXiv works as "arXiv preprint arXiv:ID", other preprint servers as @misc,
proceedings as @inproceedings, journals as @article, with a DOI where the record
has one. Nothing is invented: every field still comes from the record, except
for preprints with a verified published version (the "published" map of
evidence/bib-venues.json, each with the page that confirms it), which are cited
as that version.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

_VENUES = Path(__file__).resolve().parent.parent / "evidence" / "bib-venues.json"
PUBLISHED = {k: v for k, v in (json.loads(_VENUES.read_text(encoding="utf-8")).get("published", {})
                               if _VENUES.exists() else {}).items() if v.get("published")}

ARXIV_DOI = re.compile(r"^10\.48550/arxiv\.(.+)$", re.I)
PREPRINT_SERVERS = {
    "arxiv": "arXiv preprint", "zenodo": "Zenodo", "techrxiv": "TechRxiv",
    "biorxiv": "bioRxiv", "medrxiv": "medRxiv", "ssrn": "SSRN", "repec": "RePEc",
    "research square": "Research Square", "preprints.org": "Preprints.org",
}
VENUE_ALIASES = {
    "acl findings": "Findings of the Association for Computational Linguistics",
    "emnlp": "Proceedings of the Conference on Empirical Methods in Natural Language Processing",
    "lecture notes in computer science": "Lecture Notes in Computer Science",
}
PROCEEDINGS = re.compile(r"\b(proceedings|conference|workshop|symposium|findings|lecture notes)\b", re.I)
SMALL = {"a", "an", "and", "as", "at", "by", "for", "in", "of", "on", "or", "the", "to", "via", "with"}


def title_case(s: str) -> str:
    words = s.lower().split()
    return " ".join(w if (i and w in SMALL) else w[:1].upper() + w[1:] for i, w in enumerate(words))


def clean_title(t: str) -> str:
    t = re.sub(r"^[IVX]+\.\s*-+\s*", "", t.strip())       # "I.---COMPUTING ..." (journal article numbering)
    letters = [c for c in t if c.isalpha()]
    if letters and sum(c.isupper() for c in letters) / len(letters) > 0.8:
        t = title_case(t)
    return t


def clean_venue(v: str | None) -> str | None:
    if not v:
        return None
    parts = [x.strip() for x in v.split("/")]
    if len(parts) == 2 and min(len(x) for x in parts) > 25:  # "A/B": one venue under two names
        v = parts[0]
    v = v.rstrip(".").strip()
    v = re.sub(r"\s*\((?:Cornell University|CERN[^)]*)\)$", "", v)
    v = re.sub(r"^(Advances in Neural Information Processing Systems) \d+$", r"\1", v)  # one name for every volume
    if v.lower() in VENUE_ALIASES:
        return VENUE_ALIASES[v.lower()]
    words = [w for w in v.split() if w[:1].isalpha() and w.lower() not in SMALL]
    if v == v.lower() or (len(words) > 2 and sum(w[:1].isupper() for w in words) <= 1):
        v = title_case(v)
    elif v[:1].islower():
        v = v[:1].upper() + v[1:]
    return v


def entry(key: str, authors: str | None, title: str | None, year, venue: str | None,
          doi: str | None, tex, kind: str | None = None) -> list[str]:
    """BibTeX lines for one work; `tex` escapes a string for LaTeX."""
    doi = (doi or "").replace("https://doi.org/", "").strip() or None
    pub = PUBLISHED.get(key)
    if pub:  # the published version of a preprint: its venue, year and DOI
        venue, year, doi, kind = pub["venue"], pub["year"], pub.get("doi"), pub["kind"]
        title = pub.get("title") or title  # the published wording, where it changed
    venue = clean_venue(venue)
    fields = []
    if authors:
        fields.append(f"  author = {{{tex(authors)}}}")
    if title:
        fields.append(f"  title = {{{{{tex(clean_title(title))}}}}}")
    m = ARXIV_DOI.match(doi or "")
    server = next((name for k, name in PREPRINT_SERVERS.items() if venue and venue.lower().startswith(k)), None)
    if m:
        kind = "misc"
        fields.append(f"  howpublished = {{arXiv preprint arXiv:{m.group(1)}}}")
        doi = None
    elif server:
        kind = "misc"
        fields.append(f"  howpublished = {{{server}}}")
    elif venue and (kind == "inproceedings" or PROCEEDINGS.search(venue)):
        kind = "inproceedings"
        fields.append(f"  booktitle = {{{tex(venue)}}}")
    elif venue:
        kind = "article"
        fields.append(f"  journal = {{{tex(venue)}}}")
    else:
        kind = "misc"
    if year:
        fields.append(f"  year = {{{year}}}")
    if doi:
        fields.append(f"  doi = {{{doi}}}")
    return [f"@{kind}{{{key},", ",\n".join(fields), "}", ""]


if __name__ == "__main__":
    ident = lambda s: s  # noqa: E731
    assert entry("k", "A", "T", 2023, "arXiv (Cornell University)", "https://doi.org/10.48550/arxiv.2311.11855", ident)[1].count("arXiv:2311.11855") == 1
    assert entry("k", "A", "T", 2023, "Lecture notes in computer science", None, ident)[0] == "@inproceedings{k,"
    assert "journal = {IEEE Access}" in entry("k", "A", "T", 2023, "IEEE Access", "10.1/x", ident)[1]
    assert "Zenodo" in entry("k", "A", "T", 2023, "Zenodo (CERN European Organization for Nuclear Research)", None, ident)[1]
    assert clean_venue("The international archives of the photogrammetry, remote sensing") == "The International Archives of the Photogrammetry, Remote Sensing"
    assert clean_venue("2025 38th SBC/SBMicro/IEEE Symposium on Integrated Circuits and Systems Design (SBCCI)").startswith("2025 38th SBC/SBMicro/IEEE")
    assert clean_title("I.---COMPUTING MACHINERY AND INTELLIGENCE") == "Computing Machinery and Intelligence"
    assert clean_venue("Advances in Neural Information Processing Systems 38") == "Advances in Neural Information Processing Systems"
    print("ok")
