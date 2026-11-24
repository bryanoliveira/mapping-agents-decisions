#!/usr/bin/env python3
"""Fill missing or generic venues of cited works from Crossref, by DOI.

Some OpenAlex records carry no venue, or only a publisher ("IEEE"). For every
work a paper cites whose record lacks a usable venue but has a DOI, this asks
Crossref for the container, event and type, and writes them to
evidence/bib-venues.json with the query date. make_bib.py reads that file
offline; the network is only needed to refresh it.

    python3 search/bib_venues.py <paper latex folder> [<paper latex folder> ...]
"""
from __future__ import annotations

import datetime as dt
import html
import json
import re
import sys
import time
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "evidence" / "bib-venues.json"
GENERIC = {"ieee", "springer", "elsevier", "acm"}


def needs_venue(bib: str):
    for e in re.split(r"\n(?=@)", bib):
        m = re.match(r"@\w+\{(W\d+),", e)
        if not m:
            continue
        v = re.search(r"(howpublished|journal|booktitle) = \{([^}]*)\}", e)
        doi = re.search(r"doi = \{([^}]*)\}", e)
        if doi and (not v or v.group(2).strip().lower() in GENERIC):
            yield m.group(1), doi.group(1)


def crossref(doi: str) -> dict:
    req = urllib.request.Request("https://api.crossref.org/works/" + doi,
                                 headers={"User-Agent": "agent-survey/1.0 (research)"})
    r = json.load(urllib.request.urlopen(req, timeout=30))["message"]
    clean = lambda s: html.unescape(s).strip() if s else None  # noqa: E731
    return {"doi": doi, "type": r.get("type"),
            "container": clean((r.get("container-title") or [None])[0]),
            "event": clean((r.get("event") or {}).get("name")),
            "publisher": clean(r.get("publisher"))}


def main(folders: list[str]) -> int:
    known = json.loads(OUT.read_text()) if OUT.exists() else {"source": "", "works": {}}
    for f in folders:
        for wid, doi in needs_venue((REPO / f / "references.bib").read_text(encoding="utf-8")):
            if wid in known["works"]:
                continue
            known["works"][wid] = crossref(doi)
            print(wid, known["works"][wid]["container"])
            time.sleep(0.5)
    known["source"] = f"Crossref REST API /works/<doi>, queried {dt.date.today().isoformat()}"
    OUT.write_text(json.dumps(known, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{len(known['works'])} works in {OUT.relative_to(REPO)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
