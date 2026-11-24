#!/usr/bin/env python3
"""Camera-ready extension of the targeted safety census: arXiv full texts.

The census (search/aiwild_targeted.py) read every work behind its four
questions that had an open-access PDF on record in OpenAlex. Reviewers asked
about the paywalled remainder. This script looks each remaining work up on
arXiv by exact title and, where a preprint exists, fetches it and writes
manifests and sealed files in the census format, so the same protocol
(evidence/aiwild-census-protocol.md) reads them.

    python3 search/aiwild_arxiv.py lookup     # arxiv-lookup.json
    python3 search/aiwild_arxiv.py fetch      # pdf/, text/, manifests/, sealed/

Output: $SURVEY_STORE/deep-dives/targeted/aiwild-cr/arxiv/. The frozen census
under deep-dives/targeted/aiwild/ is never written.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import aiwild_targeted as at  # noqa: E402

OUT = at.STAGE8 / "targeted" / "aiwild-cr" / "arxiv"
FROZEN = at.OUT
UA = {"User-Agent": "agent-survey/1.0 (research)"}
ATOM = "{http://www.w3.org/2005/Atom}"


def norm(t: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", (t or "").lower()).split())


def remaining(meta, tax, decs, nodes):
    """question -> {work id -> row with placements}, for every carrying work the
    frozen census did not read (no OA PDF on record, or unreachable)."""
    read = set()
    for p in (FROZEN / "reads").glob("*.jsonl"):
        read |= {json.loads(l)["id"] for l in open(p) if l.strip()}
    out = {}
    for q, spec in at.QUESTIONS.items():
        rows = {}
        for did in spec["ids"]:
            d = decs[did]
            node = nodes[(d["theme"], d["decision"])]
            if spec["mode"] == "all":
                opts = list(tax[d["theme"]][d["decision"]].items())
            else:
                merged = sorted(node["fields"]["option"], key=lambda o: -len(o["work_ids"]))
                merged = merged[:1] if spec["mode"] == "leading" else [
                    o for o in merged if any(k in o["text"].lower() for k in at.HITL_KEYS)]
                opts = [(o["text"], o["work_ids"]) for o in merged]
            for opt, ws in opts:
                for w in ws:
                    if w in read:
                        continue
                    m = meta.get(w) or {}
                    r = rows.setdefault(w, {
                        "id": w, "title": (m.get("title") or "").strip(),
                        "date": (m.get("publication_date") or str(m.get("publication_year")))[:10],
                        "cites": m.get("cited_by_count") or 0, "type": m.get("type"),
                        "placements": []})
                    r["placements"].append({"decision_id": did, "decision": d["decision"],
                                            "status": d["status"], "option": opt})
        out[q] = rows
    return out


def arxiv_search(title: str) -> dict | None:
    stop = {"into", "with", "from", "based", "using", "towards", "toward", "their", "that", "this", "through"}
    words = sorted({w for w in norm(title).split() if len(w) > 3 and w not in stop}, key=len, reverse=True)[:5]
    if not words:
        return None
    q = " AND ".join(f"ti:{w}" for w in words)
    url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode(
        {"search_query": q, "max_results": 5})
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
        root = ET.fromstring(r.read())
    best = None
    for e in root.findall(f"{ATOM}entry"):
        t = " ".join((e.findtext(f"{ATOM}title") or "").split())
        score = difflib.SequenceMatcher(None, norm(t), norm(title)).ratio()
        if best is None or score > best["score"]:
            aid = (e.findtext(f"{ATOM}id") or "").rsplit("/abs/", 1)[-1]
            best = {"arxiv_id": aid, "arxiv_title": t, "score": round(score, 3),
                    "published": (e.findtext(f"{ATOM}published") or "")[:10]}
    return best


def cmd_lookup(a):
    meta, tax, decs, nodes = at.load_all()
    rem = remaining(meta, tax, decs, nodes)
    works = {}
    for q, rows in rem.items():
        for w, r in rows.items():
            works.setdefault(w, r)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "arxiv-lookup.json"
    done = json.loads(path.read_text()) if path.exists() else {}
    for i, (w, r) in enumerate(works.items(), 1):
        if w in done:
            continue
        try:
            hit = arxiv_search(r["title"])
        except Exception as e:  # noqa: BLE001
            hit = {"error": type(e).__name__}
        done[w] = {"title": r["title"], "hit": hit,
                   "match": bool(hit and hit.get("score", 0) >= 0.92)}
        path.write_text(json.dumps(done, indent=1))
        time.sleep(3.1)  # arXiv API etiquette
        if i % 20 == 0:
            print(f"{i}/{len(works)}", flush=True)
    m = sum(1 for v in done.values() if v["match"])
    print(f"remaining works {len(works)}; arXiv matches {m}")
    for q, rows in rem.items():
        print(f"  {q}: remaining {len(rows)}, arXiv {sum(1 for w in rows if done.get(w, {}).get('match'))}")


def cmd_fetch(a):
    meta, tax, decs, nodes = at.load_all()
    rem = remaining(meta, tax, decs, nodes)
    look = json.loads((OUT / "arxiv-lookup.json").read_text())
    screening = {}
    for line in open(at.STORE / "screening5/rows.jsonl"):
        r = json.loads(line)
        screening[r["id"]] = r
    for sub in ("pdf", "text", "manifests", "sealed", "reads", "compare"):
        (OUT / sub).mkdir(parents=True, exist_ok=True)
    spath = OUT / "fetch-status.json"
    status = json.loads(spath.read_text()) if spath.exists() else {}
    for q, rows in rem.items():
        works, sealed, unreadable = [], {}, []
        for w, r in sorted(rows.items(), key=lambda kv: (-kv[1]["cites"], kv[1]["date"])):
            hit = look.get(w, {})
            if not hit.get("match"):
                continue
            aid = hit["hit"]["arxiv_id"]
            pdf = OUT / "pdf" / f"{w}.pdf"
            if w not in status or status[w]["fetch"].startswith(("FAIL", "not-a-pdf")):
                status[w] = {"arxiv_id": aid,
                             "fetch": at.fetch_pdf(dict(r, pdf=f"https://arxiv.org/pdf/{aid}"), pdf)}
                spath.write_text(json.dumps(status, indent=1))
                time.sleep(2.5)
            txt = OUT / "text" / f"{w}.txt"
            words = at.extract_text(pdf, txt) if pdf.exists() else 0
            status[w]["words"] = words
            if words < 300:
                unreadable.append({"id": w, "title": r["title"],
                                   "why": status[w]["fetch"] if not pdf.exists() else "no text"})
                continue
            parts = at.split_parts(txt, OUT / "text" / "parts" / w)
            works.append({"id": w, "title": r["title"], "date": r["date"], "cites": r["cites"],
                          "type": r["type"], "words": words, "arxiv_id": aid,
                          "decisions": sorted({(p["decision_id"], p["decision"]) for p in r["placements"]}),
                          "text": str(txt), "parts": parts})
            sealed[w] = {"placements": r["placements"],
                         "screening": {k: screening.get(w, {}).get(k) for k in (
                             "context", "mechanism", "experimental_setup", "results", "takeaways",
                             "has_evaluation", "controls", "base_models", "evidence_role", "confidence")}}
        spec = at.QUESTIONS[q]
        (OUT / "manifests" / f"{q}.json").write_text(json.dumps({
            "question": q, "title": spec["title"], "decisions": spec["ids"], "mode": spec["mode"],
            "source": "arXiv preprints of carrying works the frozen census could not read",
            "n_remaining": len(rows), "n_arxiv": sum(1 for w in rows if look.get(w, {}).get("match")),
            "n_readable": len(works), "unreadable": unreadable, "works": works},
            indent=1, ensure_ascii=False))
        (OUT / "sealed" / f"{q}.json").write_text(json.dumps(
            {"question": q, "extractions": sealed}, indent=1, ensure_ascii=False))
        print(f"{q}: remaining {len(rows)}, readable {len(works)}, unreadable {len(unreadable)}")
    spath.write_text(json.dumps(status, indent=1))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["lookup", "fetch"])
    a = ap.parse_args()
    {"lookup": cmd_lookup, "fetch": cmd_fetch}[a.cmd](a)
