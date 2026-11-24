#!/usr/bin/env python3
"""make_foundations.py -- the pre-window foundational works the introduction cites.

    python3 make_foundations.py --fetch   # resolve every DOI below at OpenAlex, write foundations.json
    python3 make_foundations.py           # write foundations.bib from foundations.json (offline)
    python3 make_foundations.py --check   # exit 1 if foundations.bib differs from a fresh run

The corpus window opens in 2023, so the historical recap in the introduction
cites works the corpus cannot: the agent literature before language models,
and the handful of 2020-2023 papers that fixed the vocabulary the corpus
uses. The set is fixed here by DOI; every bibliographic field comes from the
OpenAlex record for that DOI (foundations.json, fetched once and versioned), so
nothing is typed from memory. \\citefound{key} is accepted by the verifier in
the introduction only.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.parse
import urllib.request
import urllib.error
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[2] / "search"))
import bib_style  # noqa: E402

JSON = HERE / "foundations.json"
BIB = HERE / "foundations.bib"

# key -> (identifier, title fragment that must appear in the resolved record).
# Identifiers are DOIs, or arXiv ids for preprints (resolved at the arXiv API,
# whose records are authoritative for them; OpenAlex maps several arXiv DOIs to
# unrelated works). A record whose title lacks the fragment is rejected.
FOUNDATIONS = {
    "turing1950":     ("10.1093/mind/LIX.236.433", "computing machinery"),
    "fikes1971":      ("10.1016/0004-3702(71)90010-5", "strips"),
    "bratman1988":    ("10.1111/j.1467-8640.1988.tb00284.x", "resource"),
    "brooks1991":     ("10.1016/0004-3702(91)90053-M", "without representation"),
    "shoham1993":     ("10.1016/0004-3702(93)90034-9", "agent-oriented programming"),
    "maes1994":       ("10.1145/176789.176792", "reduce work"),
    "wooldridge1995": ("10.1017/S0269888900008122", "intelligent agents"),
    "franklin1997":   ("10.1007/BFb0013570", "just a program"),
    "jennings1998":   ("10.1023/A:1010090405266", "roadmap"),
    "vaswani2017":    ("arXiv:1706.03762", "attention is all you need"),
    "brown2020":      ("arXiv:2005.14165", "few-shot learners"),
    "wei2022":        ("arXiv:2201.11903", "chain-of-thought"),
    "nakano2021":     ("arXiv:2112.09332", "webgpt"),
    "ahn2022":        ("arXiv:2204.01691", "do as i can"),
    "yao2022":        ("arXiv:2210.03629", "react"),
    "schick2023":     ("arXiv:2302.04761", "toolformer"),
    "shinn2023":      ("arXiv:2303.11366", "reflexion"),
    "park2023":       ("arXiv:2304.03442", "generative agents"),
    "wang2023voyager": ("arXiv:2305.16291", "voyager"),
    "yao2023tot":     ("arXiv:2305.10601", "tree of thoughts"),
    "li2023camel":    ("arXiv:2303.17760", "camel"),
    "wu2023autogen":  ("arXiv:2308.08155", "autogen"),
    "sumers2023":     ("arXiv:2309.02427", "cognitive architectures"),
    "zhou2023webarena": ("arXiv:2307.13854", "webarena"),
    "mialon2023":     ("arXiv:2302.07842", "augmented language models"),
    "kapoor2024":     ("arXiv:2407.01502", "agents that matter"),
    # The prior LLM-agent surveys this survey positions itself against. They are
    # in the corpus but are surveys, so no decision places them; the introduction
    # and the Related Work section cite them as the related work whose method
    # this one departs from. Nine of them are admitted works of the corpus in the
    # related-work stratum: Ramos W4405185373, Sapkota W4413427262, Guo
    # W4391591599, Raza W7133236347, Huang W4391620956, Wang W4393065402, Xi
    # W4386794445, Liu W7133976416, and W7165628461 "A survey of LLMs in
    # multi-agent systems". They are cited here by identifier rather than through
    # \citeat because no synthesized decision places a survey.
    "xi2023survey":   ("arXiv:2309.07864", "rise and potential"),
    "wang2024survey": ("arXiv:2308.11432", "autonomous agents"),
    "guo2024survey":  ("arXiv:2402.01680", "multi-agents"),
    "masterman2024":  ("arXiv:2404.11584", "emerging ai agent architectures"),
    "huang2024planning": ("arXiv:2402.02716", "planning of llm agents"),
    "sapkota2025":    ("arXiv:2505.10468", "agents vs. agentic ai"),
    "ramos2024chem":  ("10.1039/d4sc03921a", "autonomous agents in chemistry"),
    "raza2026trism":  ("arXiv:2506.04133", "trism for agentic ai"),
    "zhang2024memory": ("arXiv:2404.13501", "memory mechanism"),
    "durante2024":    ("arXiv:2401.03568", "surveying the horizons"),
    "liu2024se":      ("arXiv:2409.02977", "software engineering: a survey"),
    "zhao2023survey": ("arXiv:2303.18223", "survey of large language models"),
    # Related-methods citations for AutoMLR Part 2 (committee rationale and
    # grammar-constrained output). Not corpus evidence.
    "verga2024":     ("arXiv:2404.18796", "replacing judges with juries"),
    "smit2024":      ("arXiv:2311.17371", "going mad"),
    "geng2023":      ("10.18653/v1/2023.emnlp-main.674", "grammar-constrained"),
}

UNICODE_MAP = {"\u2013": "--", "\u2014": "---", "\u2018": "`", "\u2019": "'",
               "\u201c": "``", "\u201d": "''", "\u00a0": " "}


def tex(s: str) -> str:
    out = []
    for ch in s or "":
        if ch in UNICODE_MAP:
            out.append(UNICODE_MAP[ch])
        elif ch in "&%$#_{}":
            out.append("\\" + ch)
        else:
            out.append(ch)
    return "".join(out).strip()


def fetch_openalex(doi: str) -> dict:
    url = ("https://api.openalex.org/works/https://doi.org/" + urllib.parse.quote(doi, safe="/:()")
           + "?mailto=survey-build@example.org")
    req = urllib.request.Request(url, headers={"User-Agent": "agent-survey make_foundations.py"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        r = json.load(resp)
    src = ((r.get("primary_location") or {}).get("source") or {})
    return {"doi": doi, "openalex": (r.get("id") or "").rsplit("/", 1)[-1],
            "title": r.get("title") or r.get("display_name"),
            "authors": [a["author"]["display_name"] for a in (r.get("authorships") or [])
                        if a.get("author", {}).get("display_name")],
            "year": r.get("publication_year"), "venue": src.get("display_name"),
            "type": r.get("type")}


def fetch_arxiv(arxiv_id: str) -> dict:
    import xml.etree.ElementTree as ET
    # max_results=1 is required: arXiv's API answers an id_list query without it
    # with HTTP 429 on this host. It also rate-limits a burst, so a 429 is
    # retried with a growing pause rather than reported as a missing work.
    url = "https://export.arxiv.org/api/query?id_list=" + arxiv_id + "&max_results=1"
    req = urllib.request.Request(url, headers={"User-Agent": "agent-survey make_foundations.py"})
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                root = ET.fromstring(resp.read())
            break
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 4:
                raise
            time.sleep(10 * (attempt + 1))
    ns = {"a": "http://www.w3.org/2005/Atom"}
    e = root.find("a:entry", ns)
    if e is None or e.find("a:title", ns) is None:
        raise ValueError("no arXiv entry")
    title = " ".join(e.find("a:title", ns).text.split())
    if title.lower().startswith("error"):
        raise ValueError(title)
    return {"doi": f"10.48550/arXiv.{arxiv_id}", "arxiv": arxiv_id,
            "title": title,
            "authors": [" ".join(n.find("a:name", ns).text.split()) for n in e.findall("a:author", ns)],
            "year": int(e.find("a:published", ns).text[:4]), "venue": "arXiv", "type": "preprint"}


def fetch() -> int:
    out = {}
    last_arxiv = 0.0
    for key, (ident, fragment) in FOUNDATIONS.items():
        try:
            if ident.startswith("arXiv:"):
                # arXiv's API asks for a pause between calls and answers a burst
                # with HTTP 429; three seconds apart resolves the whole list.
                wait = 3.0 - (time.monotonic() - last_arxiv)
                if wait > 0:
                    time.sleep(wait)
                r = fetch_arxiv(ident[6:])
                last_arxiv = time.monotonic()
            else:
                r = fetch_openalex(ident)
        except Exception as e:                       # noqa: BLE001 - reported, not hidden
            print(f"{key}: FAILED {ident}: {e}")
            continue
        if fragment not in (r["title"] or "").lower():
            print(f"{key}: REJECTED {ident}: resolved title {r['title']!r} lacks {fragment!r}")
            continue
        out[key] = r
        print(f"{key}: {r['year']} {r['title'][:70]}")
    JSON.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    missing = [k for k in FOUNDATIONS if k not in out]
    print(f"resolved {len(out)} of {len(FOUNDATIONS)}" + (f"; missing {missing}" if missing else ""))
    return 1 if missing else 0


def build() -> str:
    recs = json.loads(JSON.read_text(encoding="utf-8"))
    lines = ["% foundations.bib -- GENERATED by make_foundations.py from foundations.json",
             "% (OpenAlex records for a fixed list of DOIs). Do not edit.", ""]
    for key in FOUNDATIONS:
        r = recs.get(key)
        if not r:
            continue
        names = r["authors"][:8] + (["others"] if len(r["authors"]) > 8 else [])
        lines += bib_style.entry(key, " and ".join(names), r["title"], r["year"],
                                 r.get("venue"), r["doi"], tex)
    return "\n".join(lines) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--fetch", action="store_true")
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    if a.fetch:
        return fetch()
    bib = build()
    if a.check:
        if not BIB.exists() or BIB.read_text(encoding="utf-8") != bib:
            print("foundations.bib is stale (run make_foundations.py)")
            return 1
        print("foundations.bib matches a fresh generation")
        return 0
    BIB.write_text(bib, encoding="utf-8")
    print(f"wrote foundations.bib ({bib.count('\n@')} entries)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
