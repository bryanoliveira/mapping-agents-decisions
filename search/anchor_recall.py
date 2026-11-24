#!/usr/bin/env python3
"""Anchor-set recall of the retrieval ANCHOR query (camera-ready validation).

The anchor set is the in-window references of the ten LLM-agent surveys in
evidence/surveys-related-work.md that a per-work judgement (title + abstract,
recorded in judgements.json, written by hand, not by this script) calls an
LLM-agent paper. For each anchor paper it records whether it matches ANCHOR,
passes STAGE1, was retrieved, screened, admitted and placed in the taxonomy,
and classifies every miss by cause.

    python3 search/anchor_recall.py fetch   # network: caches raw OpenAlex responses
    python3 search/anchor_recall.py         # offline: cache + store -> JSON summary

The query, window and stage-1 filters are imported from run_facets.py and the
identity keys from dedup_corpus.py, so the test runs under the retrieval and
dedup contracts rather than restating them.
"""
from __future__ import annotations

import glob
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run_facets import ANCHOR, STAGE1, WINDOW, abstract_of  # noqa: E402
from dedup_corpus import norm_abstract, norm_doi, norm_title  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
STORE = Path(os.environ.get("SURVEY_STORE", Path.home() / ".survey-store"))
CACHE = STORE / "camera-ready-validation" / "anchor-recall"
JUDGE = CACHE / "judgements.json"
API = "https://api.openalex.org/works"
META = "id,doi,ids,title,display_name,publication_date,type,is_paratext,abstract_inverted_index"
W_FROM, W_TO = "2017-01-01", "2026-08-01"

# The ten requested surveys. Every OpenAlex record of a survey (preprint and
# published, when OpenAlex keeps both) contributes its referenced_works.
SURVEYS = {
    "Xi2023": ["W4406800520", "W4386794445"],
    "Wang2024": ["W4393065402"],
    "Guo2024": ["W4401023556", "W4391591599"],
    "Huang2024": ["W4391620956"],
    "Sumers2024": ["W4386528753"],
    "Sapkota2025": ["W4413427262", "W4412505619"],
    "Ramos2024": ["W4405185373"],
    "Raza2026": ["W7133236347"],
    "Zhang2024": ["W4412203333"],
    "Durante2024": ["W4390722514"],
}


def short(wid: str) -> str:
    return (wid or "").rsplit("/", 1)[-1]


# ---------------------------------------------------------------- fetch (network)

def get(params: dict) -> dict:
    key = os.environ.get("OPENALEX_KEY")
    if key:
        params = {**params, "api_key": key}
    url = f"{API}?{urllib.parse.urlencode(params, safe=':|,')}"
    for attempt in range(5):
        try:
            with urllib.request.urlopen(url, timeout=120) as r:
                return json.load(r)
        except (urllib.error.URLError, TimeoutError) as e:
            if attempt == 4:
                raise
            print(f"  retry after {e}", flush=True)
            time.sleep(10 * (attempt + 1))


def cached(path: Path, params: dict) -> dict:
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(get(params)))
        time.sleep(0.5)
    return json.loads(path.read_text())


def batches(ids: list[str], n: int = 50):
    for i in range(0, len(ids), n):
        yield i // n, ids[i:i + n]


def cmd_fetch() -> None:
    for name, ids in SURVEYS.items():
        cached(CACHE / "surveys" / f"{name}.json",
               {"filter": "openalex_id:" + "|".join(ids), "per-page": 50,
                "select": "id,doi,display_name,referenced_works"})
    refs = sorted(set().union(*survey_refs().values()))
    print(f"{len(refs)} distinct referenced works")
    for i, chunk in batches(refs):
        cached(CACHE / "refs" / f"batch-{i:03d}.json",
               {"filter": "openalex_id:" + "|".join(chunk), "per-page": 50, "select": META})
    window = sorted(w["id"] for w in ref_meta().values() if in_window(w))
    print(f"{len(window)} in window; testing ANCHOR and ANCHOR+STAGE1 live")
    for i, chunk in batches(window):
        base = f"openalex_id:{'|'.join(chunk)},title_and_abstract.search:{ANCHOR},{WINDOW}"
        cached(CACHE / "anchor" / f"batch-{i:03d}.json",
               {"filter": base, "per-page": 50, "select": "id"})
        cached(CACHE / "stage1" / f"batch-{i:03d}.json",
               {"filter": f"{base},{STAGE1}", "per-page": 50, "select": "id"})
    print("fetch complete")


# ---------------------------------------------------------------- cache readers

def survey_refs() -> dict[str, set[str]]:
    out = {}
    for name in SURVEYS:
        data = json.loads((CACHE / "surveys" / f"{name}.json").read_text())
        out[name] = {short(r) for w in data["results"] for r in w.get("referenced_works") or []}
    return out


def ref_meta() -> dict[str, dict]:
    out = {}
    for p in sorted((CACHE / "refs").glob("batch-*.json")):
        for w in json.loads(p.read_text())["results"]:
            w["id"] = short(w["id"])
            w["abstract"] = abstract_of(w)
            out[w["id"]] = w
    return out


def in_window(w: dict) -> bool:
    return W_FROM <= (w.get("publication_date") or "") <= W_TO


def hit_ids(sub: str) -> set[str]:
    return {short(w["id"]) for p in (CACHE / sub).glob("batch-*.json")
            for w in json.loads(p.read_text())["results"]}


# ---------------------------------------------------------------- store readers

def retrieved_records() -> list[dict]:
    """Every record the anchor retrieval fetched: facet rows + anchor-gap pages."""
    recs = {}
    files = sorted(glob.glob(str(REPO / "search" / "results" / "T1-*.json")))
    files += sorted(glob.glob(str(STORE / "anchor-gap" / "pages" / "page-*.json")))
    for f in files:
        for w in json.loads(Path(f).read_text()):
            wid = short(w["id"])
            recs.setdefault(wid, {"id": wid, "doi": w.get("doi"), "title": w.get("title"),
                                  "abstract": w.get("abstract")})
    return list(recs.values())


def keys(w: dict) -> list[str]:
    """Identity keys in match priority order, as dedup_corpus.cluster uses them."""
    ks = [f"id:{w['id']}"]
    if w.get("doi"):
        ks.append(f"doi:{norm_doi(w['doi'])}")
    if norm_title(w.get("title")):
        ks.append(f"title:{norm_title(w['title'])}")
    if norm_abstract(w.get("abstract")):
        ks.append(f"abs:{norm_abstract(w['abstract'])}")
    return ks


def index(records) -> dict[str, list[str]]:
    idx = defaultdict(list)
    for r in records:
        for k in keys(r):
            idx[k].append(r["id"])
    return idx


def match(w: dict, idx: dict) -> tuple[list[str], str | None]:
    for k in keys(w):
        if k in idx:
            return idx[k], k.split(":", 1)[0]
    return [], None


def placed_ids() -> set[str]:
    tax = json.loads((STORE / "taxonomy5" / "taxonomy.json").read_text())
    return {wid for dec in tax.values() for opts in dec.values()
            for ids in opts.values() for wid in ids}


# ---------------------------------------------------------------- analysis

VOCAB = {
    "agent (any form)": r"\bagent", "agentic": r"\bagentic\b", "multi-agent": r"multi-?agent",
    "LLM / large language model": r"\bllms?\b|large language model",
    "language model (any)": r"language models?\b", "GPT / ChatGPT": r"gpt",
    "embodied": r"embodi", "robot": r"robot", "tool": r"\btools?\b",
    "planning / planner": r"\bplan", "reasoning": r"reason", "memory": r"memory",
    "web / browser": r"\bweb\b|browser", "game": r"\bgames?\b",
    "assistant": r"assistant", "autonomous": r"autonomous", "simulation": r"simulat",
    "interactive / environment": r"interactive|environment", "prompt": r"prompt",
    "self-refine / feedback / reflection": r"refine|feedback|reflect",
}
PHRASES = re.compile(r"llm[- ]agent|language model agent|llm-based agent|llm-powered agent|"
                     r"multi-agent llm|llm-based multi-agent|agentic ai|agentic workflow|"
                     r"tool-using agent|ai agent|autonomous agent", re.I)


CLAUSE2 = re.compile(r"ai agents?|agentic ai|agentic workflows?|autonomous agents?|tool-using agents?", re.I)
LLM_TERM = re.compile(r"\bllms?\b|large language models?|\bgpt", re.I)


def no_phrase_class(w: dict) -> str:
    """Why a paper's own title+abstract misses ANCHOR, in the query's own terms."""
    text = f"{w.get('title') or ''} {w.get('abstract') or ''}"
    if not w.get("abstract"):
        return "title only (no abstract in OpenAlex)"
    if CLAUSE2.search(text) and not LLM_TERM.search(text):
        return "clause-2 agent phrase but no LLM/GPT/large-language-model term"
    if re.search(r"\bagent", text, re.I):
        return ("'agent' and an LLM term, but not in a listed phrase" if LLM_TERM.search(text)
                else "'agent' without any LLM term or listed phrase")
    return "no 'agent' word at all"


def vocab(text: str) -> list[str]:
    t = text.lower()
    return [k for k, rx in VOCAB.items() if re.search(rx, t)]


def analyse() -> dict:
    refs_by_survey = survey_refs()
    meta = ref_meta()
    judged = {j["id"]: j for j in json.loads(JUDGE.read_text())}
    all_refs = set().union(*refs_by_survey.values())
    window = {i for i in all_refs if i in meta and in_window(meta[i])}
    anchors = sorted(i for i in window if judged.get(i, {}).get("is_llm_agent"))
    missing_judgement = sorted(window - judged.keys())

    anchor_hits, stage1_hits = hit_ids("anchor"), hit_ids("stage1")
    retrieved = retrieved_records()
    bm = {}
    for line in open(STORE / "broad-manifest.jsonl"):
        r = json.loads(line)
        bm[r["id"]] = r
    rows = {}
    for line in open(STORE / "screening5" / "rows.jsonl"):
        r = json.loads(line)
        rows[r["id"]] = r
    screened_recs = [bm[i] for i in rows if i in bm]
    admitted_recs = [bm[i] for i, r in rows.items() if r["keep"] and i in bm]
    survivors = set(json.loads((STORE / "dedup5" / "survivors.json").read_text()))
    # A dropped duplicate counts as placed when the variant kept for it is placed.
    kept_of = {d["id"]: c["kept"] for c in
               json.loads((STORE / "dedup5" / "clusters.json").read_text()) for d in c["dropped"]}
    placed = placed_ids()
    idx_ret, idx_scr, idx_adm = index(retrieved), index(screened_recs), index(admitted_recs)
    ret_by_id = {r["id"]: r for r in retrieved}

    per = []
    for i in anchors:
        w = meta[i]
        ret, how_ret = match(w, idx_ret)
        scr, _ = match(w, idx_scr)
        adm, _ = match(w, idx_adm)
        canon = {kept_of.get(x, x) for x in adm}
        rec = {
            "id": i, "title": w.get("title"), "date": w.get("publication_date"),
            "type": w.get("type"), "has_abstract": bool(w.get("abstract")),
            "surveys": sorted(s for s, r in refs_by_survey.items() if i in r),
            # A retrieved variant matched ANCHOR+STAGE1 by construction.
            "anchor": i in anchor_hits or bool(ret),
            "stage1": i in stage1_hits or bool(ret),
            "retrieved": bool(ret), "matched_by": how_ret,
            "screened": bool(scr), "admitted": bool(adm) and bool(canon & survivors),
            "placed": bool(canon & placed),
            "judged_survey": judged[i]["reason"].startswith("survey/position"),
            # OpenAlex once served another paper's text under this id (seen for ReAct).
            "retrieved_title_differs": bool(ret) and all(
                norm_title(ret_by_id[x].get("title")) != norm_title(w.get("title")) for x in ret),
        }
        if not rec["anchor"]:
            rec["miss"] = "no anchor phrase in title/abstract"
            rec["vocab"] = vocab(f"{w.get('title') or ''} {w.get('abstract') or ''}")
            rec["has_exact_phrase"] = bool(PHRASES.search(f"{w.get('title')} {w.get('abstract')}"))
            rec["no_phrase_class"] = no_phrase_class(w)
        elif not rec["stage1"]:
            why = []
            if not rec["has_abstract"]:
                why.append("no abstract")
            if w.get("type") not in STAGE1.split(",")[0][5:].split("|"):
                why.append(f"type={w.get('type')}")
            if w.get("is_paratext"):
                why.append("paratext")
            rec["miss"] = "failed STAGE1 (" + (", ".join(why) or "unexplained") + ")"
        elif not rec["retrieved"]:
            rec["miss"] = "matches ANCHOR+STAGE1 today but not retrieved (index changed since run)"
        elif not rec["screened"]:
            rec["miss"] = "retrieved, dropped before screening"
        elif not rec["admitted"]:
            routes = {rows[x].get("reject_route") for x in scr}
            rec["miss"] = "screened out"
            rec["reject_route"] = sorted(str(r) for r in routes)
        elif not rec["placed"]:
            primary = any(rows[x].get("evidence_role") == "primary" for x in adm)
            rec["miss"] = ("admitted as primary, not placed" if primary else
                           "admitted as related-work (reviews are not placed, by design)")
        per.append(rec)

    stages = ["anchor", "stage1", "retrieved", "screened", "admitted", "placed"]

    def recall(items):
        n = len(items)
        return {"n": n, **{s: {"k": sum(r[s] for r in items),
                               "recall": round(sum(r[s] for r in items) / n, 3) if n else None}
                           for s in stages}}

    misses = [r for r in per if "miss" in r]
    no_phrase = [r for r in misses if r["miss"].startswith("no anchor phrase")]
    out = {
        "construction": {
            "surveys": {s: {"records": SURVEYS[s], "refs": len(r),
                            "in_window": len(r & window),
                            "llm_agent": len(r & set(anchors))}
                        for s, r in refs_by_survey.items()},
            "distinct_refs": len(all_refs),
            "refs_with_metadata": len(all_refs & meta.keys()),
            "in_window": len(window),
            "judged_llm_agent": len(anchors),
            "missing_judgement": missing_judgement,
        },
        "overall": recall(per),
        "overall_excluding_judged_surveys": recall([r for r in per if not r["judged_survey"]]),
        "per_survey": {s: recall([r for r in per if s in r["surveys"]]) for s in SURVEYS},
        "matched_by": dict(Counter(r["matched_by"] for r in per if r["retrieved"])),
        "miss_causes": dict(Counter(r["miss"] for r in misses).most_common()),
        "no_phrase_vocab": dict(Counter(v for r in no_phrase for v in r["vocab"]).most_common()),
        "no_phrase_n": len(no_phrase),
        "no_phrase_classes": dict(Counter(r["no_phrase_class"] for r in no_phrase).most_common()),
        "no_phrase_class_examples": {c: [r["title"] for r in no_phrase if r["no_phrase_class"] == c][:6]
                                     for c in Counter(r["no_phrase_class"] for r in no_phrase)},
        "retrieved_title_differs": [r["id"] for r in per if r["retrieved_title_differs"]],
        "miss_examples": {c: [f"{r['id']} {r['title']}" for r in misses if r["miss"] == c][:6]
                          for c in Counter(r["miss"] for r in misses)},
    }
    return {**out, "per_work": per}


def main() -> None:
    if len(sys.argv) > 1 and sys.argv[1] == "fetch":
        cmd_fetch()
    elif len(sys.argv) == 1:
        res = analyse()
        (CACHE / "summary.json").write_text(json.dumps(res, indent=1))
        print(json.dumps({k: v for k, v in res.items() if k != "per_work"}, indent=1))
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
