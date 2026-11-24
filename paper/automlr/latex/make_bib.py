#!/usr/bin/env python3
"""make_bib.py -- generate references.bib for the works main.tex cites.

    python3 make_bib.py            # writes references.bib and cited-works.json here
    python3 make_bib.py --check    # exit 1 if references.bib differs from a fresh run

The bibliography is a projection of the store: every entry is a work id that
main.tex (and its \\input files) cites through \\citeat, \\citeatt, \\citeread
or \\citereadt, and every field comes from the work's own retrieval record
(title, authors, venue, year, DOI). Nothing is invented; a field the record
lacks is left out. Pre-window foundational works cited with \\citefound live in
foundations.bib, which is hand-maintained from citations.md and is the one
bibliography file the generator does not write.

Metadata sources, in this order: the anchor-gap OpenAlex pages
($SURVEY_STORE/anchor-gap/pages/*.json) and the faceted-search corpus
(search/results/_corpus-2026-08-27.json.gz) for authors and venue, then
$SURVEY_STORE/broad-manifest.jsonl for title, date and DOI.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[2]
sys.path.insert(0, str(REPO / "search"))
import bib_style  # noqa: E402  one citation style for every generated bibliography
_CR = REPO / "evidence" / "bib-venues.json"
CROSSREF = json.loads(_CR.read_text(encoding="utf-8"))["works"] if _CR.exists() else {}
STORE = Path(os.environ.get("SURVEY_STORE", Path.home() / ".survey-store"))
CORPUS = REPO / "search" / "results" / "_corpus-2026-08-27.json.gz"

CITE_RE = re.compile(r"\\cite(?:at|att|read|readt)\{(?:[^{}]*)\}(?:\{([^{}]*)\})?")

UNICODE_MAP = {
    "\u2013": "--", "\u2014": "---", "\u2018": "`", "\u2019": "'",
    "\u201c": "``", "\u201d": "''", "\u00d7": r"$\times$",
    "\u2192": r"$\rightarrow$", "\u00a0": " ",
}


def tex(s: str) -> str:
    out = []
    for ch in s or "":
        if ch in UNICODE_MAP:
            out.append(UNICODE_MAP[ch])
        elif ch in "&%$#_":
            out.append("\\" + ch)
        elif ch in "{}":
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out).strip()


def tex_sources(main: Path) -> list[Path]:
    """main.tex plus every writer-authored file it \\inputs (generated files excluded)."""
    generated = {"facts", "decisions", "preamble", "decision-map"}
    seen, todo, out = set(), [main], []
    while todo:
        p = todo.pop()
        if p in seen or not p.exists():
            continue
        seen.add(p)
        out.append(p)
        for m in re.finditer(r"\\(?:input|include)\{([^}]+)\}", p.read_text(encoding="utf-8")):
            name = m.group(1)
            if name in generated or name.startswith("figs/"):
                continue
            todo.append((p.parent / (name if name.endswith(".tex") else name + ".tex")))
    return out


def cited_works(main: Path) -> set[str]:
    ids: set[str] = set()
    for p in tex_sources(main):
        text = p.read_text(encoding="utf-8")
        for m in re.finditer(r"\\citeat{1,2}\{[^{}]*\}\{([^{}]*)\}", text):
            ids.update(x.strip() for x in m.group(1).split(",") if x.strip())
        for m in re.finditer(r"\\citeread{1,2}\{([^{}]*)\}", text):
            ids.update(x.strip() for x in m.group(1).split(",") if x.strip())
    return ids


def load_records(ids: set[str]) -> dict[str, dict]:
    recs: dict[str, dict] = {}
    if not (STORE / "broad-manifest.jsonl").is_file():
        sys.exit(f"evidence store not found at {STORE}: export SURVEY_STORE=<path to the store> "
                 f"(in the review package, the data folder) and rerun")
    with (STORE / "broad-manifest.jsonl").open(encoding="utf-8") as fh:
        for line in fh:
            r = json.loads(line)
            if r["id"] in ids:
                recs[r["id"]] = {"title": r.get("title"), "date": r.get("publication_date"),
                                 "doi": r.get("doi"), "peer_reviewed": r.get("peer_reviewed")}
    pages = STORE / "anchor-gap" / "pages"
    for p in sorted(pages.glob("*.json")):
        for r in json.loads(p.read_text(encoding="utf-8")):
            wid = (r.get("id") or "").rsplit("/", 1)[-1]
            if wid in recs and "authors" not in recs[wid]:
                names = [a["author"]["display_name"] for a in (r.get("authorships") or [])
                         if a.get("author", {}).get("display_name")]
                src = ((r.get("primary_location") or {}).get("source") or {})
                recs[wid]["authors"] = names
                recs[wid]["venue"] = src.get("display_name")
    missing = {w for w in recs if "authors" not in recs[w]}
    if missing and CORPUS.exists():
        for r in json.loads(gzip.open(CORPUS, "rt", encoding="utf-8").read()):
            wid = str(r.get("id")).rsplit("/", 1)[-1]
            if wid in missing:
                names = [a["author"]["display_name"] for a in (r.get("authorships") or [])
                         if a.get("author", {}).get("display_name")]
                recs[wid]["authors"] = names
                recs[wid]["venue"] = r.get("venue_resolved") or r.get("venue")
    return recs


def author_field(names: list[str]) -> str:
    fixed = []
    for nm in names:
        nm = nm.strip()
        if "," in nm:                      # "Yao, Shunyu" -> "Shunyu Yao"
            last, first = [x.strip() for x in nm.split(",", 1)]
            nm = f"{first} {last}".strip()
        fixed.append(nm)
    if len(fixed) > 8:
        fixed = fixed[:8] + ["others"]
    return " and ".join(fixed)


def build(main: Path) -> tuple[str, dict]:
    ids = cited_works(main)
    recs = load_records(ids)
    lines = ["% references.bib -- GENERATED by make_bib.py for the survey paper.",
             "% One entry per work main.tex cites through \\citeat / \\citeread; every",
             "% field comes from the work's retrieval record. Do not edit.", ""]
    report = {"cited": sorted(ids), "resolved": [], "unresolved": []}
    for wid in sorted(ids):
        r = recs.get(wid)
        if not r:
            report["unresolved"].append(wid)
            continue
        report["resolved"].append(wid)
        venue, kind = r.get("venue"), None
        cr = CROSSREF.get(wid)
        if cr and (not venue or venue.strip().lower() in ("ieee", "springer", "elsevier", "acm")):
            # evidence/bib-venues.json: the Crossref container for records with no venue
            venue = cr["container"]
            if cr.get("event") and not bib_style.PROCEEDINGS.search(venue or "") \
                    and bib_style.PROCEEDINGS.search(cr["event"]):
                venue = cr["event"]
            kind = "inproceedings" if cr.get("type") == "proceedings-article" else None
        lines += bib_style.entry(
            wid, author_field(r["authors"]) if r.get("authors") else None, r.get("title"),
            (r.get("date") or "")[:4] or None, venue, r.get("doi"), tex, kind)
    return "\n".join(lines) + "\n", report


def main_cli() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--main", default=str(HERE / "main.tex"))
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    bib, report = build(Path(a.main))
    out = HERE / "references.bib"
    if a.check:
        if not out.exists() or out.read_text(encoding="utf-8") != bib:
            print("references.bib is stale (run make_bib.py)")
            return 1
        if report["unresolved"]:
            print("cited works with no store record: " + ", ".join(report["unresolved"]))
            return 1
        print(f"references.bib matches a fresh generation ({len(report['resolved'])} works)")
        return 0
    out.write_text(bib, encoding="utf-8")
    (HERE / "cited-works.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    print(f"wrote references.bib: {len(report['resolved'])} works resolved, "
          f"{len(report['unresolved'])} unresolved")
    if report["unresolved"]:
        print("  unresolved: " + ", ".join(report["unresolved"]))
    return 1 if report["unresolved"] else 0


if __name__ == "__main__":
    sys.exit(main_cli())
