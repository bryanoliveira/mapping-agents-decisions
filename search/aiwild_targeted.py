#!/usr/bin/env python3
"""Targeted full-text census for four safety decision-map questions.

Stage 8 sampled every theme to measure abstract/full-text agreement. This
stage is different: it reads *every* open-access work behind four questions
about the safety part of the decision map, so the paper can report "of the N
works that carry this claim, k measured it" with N set by the literature.

    python3 search/aiwild_targeted.py pool       # write search/aiwild-reading-plan.md
    python3 search/aiwild_targeted.py fetch      # download PDFs, extract text, split parts
    python3 search/aiwild_targeted.py manifests  # manifests/<Q>.json + sealed/<Q>.json

Everything lands under $SURVEY_STORE/deep-dives/targeted/aiwild/ and never
touches the seeded stage-8 sample or its agreement figure. Reading protocol:
evidence/aiwild-census-protocol.md (extends evidence/stage8-reading-protocol.md).
"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import io
import json
import shutil
import subprocess
import sys
import time
import urllib.request
from collections import OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import sample_deep_dives as sd  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
STORE = sd.STORE
STAGE8 = STORE / "deep-dives"
OUT = STAGE8 / "targeted" / "aiwild"
PLAN_MD = REPO / "search" / "aiwild-reading-plan.md"
PART_CAP = 38_000  # chars per part incl. ~8 chars/line of file_read prefix

# The four census questions. `mode` says which works of each decision count:
# all options, the leading merged option only, or the options about humans.
QUESTIONS = OrderedDict([
    ("Q1", dict(
        title="Is what the map calls *settled* measured or asserted?",
        ids=["D-0434", "D-0522", "D-0540", "D-0536", "D-0533", "D-0502", "D-0575"],
        mode="all")),
    ("Q2", dict(
        title="Where the map is *contested*, does anyone measure the alternatives against each other?",
        ids=["D-0501", "D-0504", "D-0520", "D-0598", "D-0566"],
        mode="all")),
    ("Q3", dict(
        title="For the largest *open* decisions, does the leading option report a control and a utility or latency cost?",
        ids=["D-0507", "D-0508", "D-0547"],
        mode="leading")),
    ("Q4", dict(
        title="What does the human-oversight literature actually measure about approval gates?",
        ids=["D-0996"],
        mode="hitl")),
])
HITL_KEYS = ("approval", "human-in-the-loop", "human in the loop", "oversight")


def load_all():
    with contextlib.redirect_stdout(io.StringIO()):
        meta = sd.load_meta()
    tax = json.loads((STORE / "taxonomy5/taxonomy.json").read_text())
    decs = {d["id"]: d for d in json.loads((REPO / "evidence/decisions.json").read_text())["decisions"]}
    nodes = {}
    for line in open(STORE / "synthesis-nodes5/nodes.jsonl"):
        r = json.loads(line)
        nodes[(r["theme"], r["decision"])] = r
    return meta, tax, decs, nodes


def stage8_reads() -> dict[str, str]:
    out = {}
    for p in (STAGE8 / "reads").glob("*.jsonl"):
        for line in open(p):
            if line.strip():
                out[json.loads(line)["id"]] = p.stem
    return out


def build_pool(meta, tax, decs, nodes):
    """question -> {work id -> {meta fields, placements[]}}. A work that carries
    several decisions of one question appears once per question, with every
    placement listed; a work in two questions is read once and counted in both."""
    def reachable(w):
        m = meta.get(w)
        return bool(m) and w not in sd.CITATION_INHERITING and bool(sd.oa_pdf(m))

    pool, carrying = OrderedDict(), OrderedDict()
    for q, spec in QUESTIONS.items():
        rows, nw = OrderedDict(), set()
        for did in spec["ids"]:
            d = decs[did]
            node = nodes[(d["theme"], d["decision"])]
            if spec["mode"] == "all":
                opts = [(opt, ws) for opt, ws in tax[d["theme"]][d["decision"]].items()]
            else:
                merged = sorted(node["fields"]["option"], key=lambda o: -len(o["work_ids"]))
                if spec["mode"] == "leading":
                    merged = merged[:1]
                else:
                    merged = [o for o in merged if any(k in o["text"].lower() for k in HITL_KEYS)]
                opts = [(o["text"], o["work_ids"]) for o in merged]
            for opt, ws in opts:
                for w in ws:
                    nw.add(w)
                    if not reachable(w):
                        continue
                    m = meta[w]
                    r = rows.setdefault(w, {
                        "id": w, "title": (m.get("title") or "").strip(),
                        "date": (m.get("publication_date") or str(m.get("publication_year")))[:10],
                        "cites": m.get("cited_by_count") or 0, "type": m.get("type"),
                        "pdf": sd.oa_pdf(m), "placements": []})
                    r["placements"].append({"decision_id": did, "decision": d["decision"],
                                            "status": d["status"], "option": opt})
        pool[q] = rows
        carrying[q] = nw
    return pool, carrying


def cmd_pool(a):
    meta, tax, decs, nodes = load_all()
    pool, carrying = build_pool(meta, tax, decs, nodes)
    read = stage8_reads()
    distinct = set().union(*pool.values())
    already = {w for w in distinct if w in read}
    L = ["# Safety decision map — question-driven reading plan", "",
         f"*Generated {dt.date.today().isoformat()} by `python3 search/aiwild_targeted.py pool` from "
         "`taxonomy5`, `synthesis-nodes5`, `evidence/decisions.json` and the stage-8 `deep-dives/` store.*", "",
         "## What the reading is for", "",
         "The census records what the safety part of the decision map settles, contests, "
         "and only argues. The abstract-level map already gives the counts; full-text reading answers, for the works "
         "that carry those counts, whether the claim is measured with a control or asserted. The reading is therefore a "
         "**census of the open-access works behind four questions**, not a sample: each question's pool is every work "
         "with a reachable PDF among the decisions (or options) named, so the count is set by the literature, not by us.", "",
         "Records go to a **separate** targeted set (`deep-dives/targeted/aiwild/{reads,compare}/*.jsonl`) under "
         "`evidence/aiwild-census-protocol.md`, which extends the stage-8 protocol; the reader never edits the trees. "
         "They never enter the stage-8 seeded sample or its agreement figure; the evidence records them as a "
         "question-driven census with its own N. Works already read at stage 8 are read again under the census "
         "schema, so every record in the set has the same fields.", "",
         "## The four questions and their pools", ""]
    for q, spec in QUESTIONS.items():
        rows = pool[q]
        nrd = sum(1 for w in rows if w in read)
        how = {"all": "all options", "leading": "leading merged option only",
               "hitl": "options about approval gates, oversight, or full autonomy"}[spec["mode"]]
        L += [f"### {q}. {spec['title']}", "",
              f"Decisions: {', '.join(spec['ids'])} ({how}). Works carrying them: {len(carrying[q])}; "
              f"with a reachable OA PDF: **{len(rows)}**; already read at stage 8: {nrd}.", ""]
        for r in sorted(rows.values(), key=lambda r: (-r["cites"], r["date"])):
            tags = "; ".join(f"{p['decision_id']} · {p['option'][:60]}" for p in r["placements"])
            flag = f" — *read at stage 8 ({read[r['id']]})*" if r["id"] in read else ""
            L.append(f"- `{r['id']}` {r['date']}, {r['cites']} cites — {r['title'][:110]} — {tags}{flag}")
        L.append("")
    L += ["## Totals", "",
          f"- Distinct OA works across the four questions: **{len(distinct)}**; already read at stage 8: "
          f"{len(already)}; **new full-text reads: {len(distinct) - len(already)}**.",
          "- Stage-8 fetch outcome as a prior: 30 HTTP failures and 4 non-PDF responses out of 237 attempts, so "
          "expect roughly 15% of the new pool to be unreachable; the reachable N is reported per question.",
          "- Stage-8 reader wall-clock, from the 38 reader transcripts: 214 reader-minutes for 220 reads, median "
          "0.8 min per read in runs of four or more reads; readers run in parallel.",
          "- Left out on purpose: D-0537 (open, 142 works; leading option \"multi-agent specialized coordination\", "
          "25 works, 11 OA) — an architecture choice filed under the safety theme whose OA works are court "
          "simulation, pathology, wireless and SRE systems, not safety controls.", ""]
    PLAN_MD.write_text("\n".join(L))
    print(f"distinct {len(distinct)} already-read {len(already)} new {len(distinct) - len(already)}; wrote {PLAN_MD}")
    for q in QUESTIONS:
        print(f"  {q}: {len(carrying[q])} works carry, {len(pool[q])} OA, {sum(1 for w in pool[q] if w in read)} read at stage 8")


def fetch_pdf(r, dest: Path) -> str:
    cached = STAGE8 / "pdf" / f"{r['id']}.pdf"
    if dest.exists() and dest.stat().st_size > 20000:
        return "cached"
    if cached.exists() and cached.stat().st_size > 20000:
        shutil.copyfile(cached, dest)
        return "stage8-copy"
    try:
        req = urllib.request.Request(r["pdf"], headers={"User-Agent": "agent-survey/1.0 (research)"})
        with urllib.request.urlopen(req, timeout=90) as resp:
            blob = resp.read()
        if not blob.startswith(b"%PDF"):
            return "not-a-pdf"
        dest.write_bytes(blob)
        return f"ok {len(blob) // 1024}kb"
    except Exception as e:  # noqa: BLE001
        return f"FAIL {type(e).__name__}"
    finally:
        time.sleep(0.5)


def extract_text(pdf: Path, txt: Path) -> int:
    """pdftotext -layout, as at stage 8. Returns the word count."""
    if not txt.exists():
        subprocess.run(["pdftotext", "-layout", str(pdf), str(txt)], check=False,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not txt.exists():
        return 0
    return len(txt.read_text(errors="ignore").split())


def split_parts(txt: Path, parts_dir: Path) -> list[str]:
    lines = txt.read_text(errors="ignore").split("\n")
    parts, start, size = [], 0, 0
    for i, l in enumerate(lines):
        c = len(l) + 8
        if size + c > PART_CAP and i > start:
            parts.append((start, i))
            start, size = i, 0
        size += c
    parts.append((start, len(lines)))
    parts_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for k, (a, b) in enumerate(parts, 1):
        p = parts_dir / f"{txt.stem}.p{k:02d}.L{a + 1:04d}-{b:04d}.txt"
        p.write_text("\n".join(lines[a:b]) + "\n")
        paths.append(str(p))
    return paths


def cmd_fetch(a):
    meta, tax, decs, nodes = load_all()
    pool, _ = build_pool(meta, tax, decs, nodes)
    works = {}
    for rows in pool.values():
        for w, r in rows.items():
            works.setdefault(w, r)
    for d in ("pdf", "text", "text/parts"):
        (OUT / d).mkdir(parents=True, exist_ok=True)
    status = {}
    print(f"{len(works)} distinct works to retrieve")
    for i, (w, r) in enumerate(works.items(), 1):
        pdf, txt = OUT / "pdf" / f"{w}.pdf", OUT / "text" / f"{w}.txt"
        st = fetch_pdf(r, pdf)
        entry = {"fetch": st}
        if st.startswith(("ok", "cached", "stage8-copy")):
            s8txt = STAGE8 / "text" / f"{w}.txt"
            if s8txt.exists() and not txt.exists():
                shutil.copyfile(s8txt, txt)
            entry["words"] = extract_text(pdf, txt)
            if entry["words"] < 200:
                entry["text"] = "no-text"  # scanned or broken PDF: unreadable, reported
            else:
                entry["parts"] = len(split_parts(txt, OUT / "text/parts" / w))
        status[w] = entry
        print(f"  [{i}/{len(works)}] {w} {json.dumps(entry)}", flush=True)
    (OUT / "fetch-status.json").write_text(json.dumps(
        {"generated": dt.datetime.now().isoformat(timespec="seconds"), "status": status}, indent=1))
    ok = sum(1 for v in status.values() if v.get("parts"))
    print(f"\n{ok}/{len(works)} readable. Written to {OUT / 'fetch-status.json'}")


def cmd_manifests(a):
    meta, tax, decs, nodes = load_all()
    pool, carrying = build_pool(meta, tax, decs, nodes)
    status = json.loads((OUT / "fetch-status.json").read_text())["status"]
    screening = {}
    for line in open(STORE / "screening5/rows.jsonl"):
        r = json.loads(line)
        screening[r["id"]] = r
    (OUT / "manifests").mkdir(exist_ok=True)
    (OUT / "sealed").mkdir(exist_ok=True)
    (OUT / "reads").mkdir(exist_ok=True)
    (OUT / "compare").mkdir(exist_ok=True)
    summary = {}
    for q, spec in QUESTIONS.items():
        works, sealed, unreadable = [], {}, []
        for w, r in sorted(pool[q].items(), key=lambda kv: (-kv[1]["cites"], kv[1]["date"])):
            st = status.get(w, {})
            if not st.get("parts"):
                unreadable.append({"id": w, "title": r["title"], "why": st.get("text") or st.get("fetch", "not fetched")})
                continue
            txt = OUT / "text" / f"{w}.txt"
            parts = sorted(str(p) for p in (OUT / "text/parts" / w).glob("*.txt"))
            # The manifest names the decision questions, never the option the work
            # was filed under: the reader states the paper's position in its own
            # words first, and the placement is compared afterwards from sealed/.
            works.append({"id": w, "title": r["title"], "date": r["date"], "cites": r["cites"],
                          "type": r["type"], "words": st["words"],
                          "decisions": sorted({(p["decision_id"], p["decision"]) for p in r["placements"]}),
                          "text": str(txt), "parts": parts})
            sealed[w] = {"placements": r["placements"],
                         "screening": {k: screening.get(w, {}).get(k) for k in (
                             "context", "mechanism", "experimental_setup", "results", "takeaways",
                             "has_evaluation", "controls", "base_models", "evidence_role", "confidence")}}
        (OUT / "manifests" / f"{q}.json").write_text(json.dumps({
            "question": q, "title": spec["title"], "decisions": spec["ids"], "mode": spec["mode"],
            "n_works_carrying": len(carrying[q]), "n_oa": len(pool[q]), "n_readable": len(works),
            "unreadable": unreadable, "works": works}, indent=1, ensure_ascii=False))
        (OUT / "sealed" / f"{q}.json").write_text(json.dumps(
            {"question": q, "extractions": sealed}, indent=1, ensure_ascii=False))
        summary[q] = (len(carrying[q]), len(pool[q]), len(works), len(unreadable))
        print(f"{q}: carry {len(carrying[q])}, OA {len(pool[q])}, readable {len(works)}, unreadable {len(unreadable)}")
    (OUT / "census.json").write_text(json.dumps({
        "generated": dt.date.today().isoformat(), "questions": {
            q: {"title": QUESTIONS[q]["title"], "decisions": QUESTIONS[q]["ids"], "mode": QUESTIONS[q]["mode"],
                "works_carrying": c, "oa": o, "readable": r, "unreadable": u}
            for q, (c, o, r, u) in summary.items()}}, indent=1))


def cmd_shards(a):
    """Split a question's manifest into reader shards of at most --max works.

    Readers run in parallel, one per shard; each writes reads/<Q><shard>.jsonl
    and compare/<Q><shard>.jsonl. The report keys on the `question` field in
    the records, so sharding changes who reads what, never what is counted."""
    (OUT / "manifests" / "shards").mkdir(exist_ok=True)
    for q in QUESTIONS:
        m = json.loads((OUT / "manifests" / f"{q}.json").read_text())
        works = m["works"]
        n_shards = max(1, -(-len(works) // a.max))
        for k in range(n_shards):
            shard = "" if n_shards == 1 else "abcdef"[k]
            sub = dict(m, shard=shard, works=works[k::n_shards])
            p = OUT / "manifests" / "shards" / f"{q}{shard}.json"
            p.write_text(json.dumps(sub, indent=1, ensure_ascii=False))
            print(f"{p.name}: {len(sub['works'])} works, "
                  f"{sum(len(w['parts']) for w in sub['works'])} parts, "
                  f"{sum(w['words'] for w in sub['works']):,} words")


EVIDENCE = {"measured-with-control", "measured-no-control", "asserted"}
COSTS = {"utility", "latency", "tokens-or-dollars", "none"}


def cmd_validate(a):
    """Check every shard's reads/ and compare/ files against its manifest.

    A record is accepted when it is one JSON object per line, carries the
    shard's question, names a work of the shard, covers every decision the
    manifest lists for that work with a position whose `evidence` and
    `cost_reported` use the protocol's vocabulary, and reports parts_read equal
    to parts_total. Problems are printed, never repaired: a reader's file is
    evidence and is replaced by a fresh read, not edited."""
    problems = 0
    for mp in sorted((OUT / "manifests" / "shards").glob("*.json")):
        m = json.loads(mp.read_text())
        shard, q = mp.stem, m["question"]
        want = {w["id"]: w for w in m["works"]}
        for kind in ("reads", "compare"):
            p = OUT / kind / f"{shard}.jsonl"
            if not p.exists():
                print(f"{shard} {kind}: missing")
                problems += 1
                continue
            seen = {}
            for ln, line in enumerate(p.read_text().splitlines(), 1):
                if not line.strip():
                    continue
                try:
                    r = json.loads(line)
                except json.JSONDecodeError as e:
                    print(f"{shard} {kind}:{ln} not JSON ({e})"); problems += 1; continue
                if r.get("question") != q:
                    print(f"{shard} {kind}:{ln} question={r.get('question')!r}, want {q}"); problems += 1
                if r.get("id") not in want:
                    print(f"{shard} {kind}:{ln} id {r.get('id')} not in shard"); problems += 1; continue
                if r["id"] in seen:
                    print(f"{shard} {kind}:{ln} duplicate {r['id']}"); problems += 1
                seen[r["id"]] = r
                if kind == "reads":
                    if r.get("parts_read") != r.get("parts_total") or r.get("parts_total") != len(want[r["id"]]["parts"]):
                        print(f"{shard} reads {r['id']}: parts_read={r.get('parts_read')} parts_total={r.get('parts_total')} "
                              f"manifest={len(want[r['id']]['parts'])}"); problems += 1
                    got = {pos.get("decision_id") for pos in r.get("positions", [])}
                    need = {d[0] for d in want[r["id"]]["decisions"]}
                    if got != need:
                        print(f"{shard} reads {r['id']}: positions cover {sorted(got)}, manifest lists {sorted(need)}"); problems += 1
                    for pos in r.get("positions", []):
                        if pos.get("evidence") not in EVIDENCE:
                            print(f"{shard} reads {r['id']} {pos.get('decision_id')}: evidence={pos.get('evidence')!r}"); problems += 1
                        if pos.get("cost_reported") not in COSTS:
                            print(f"{shard} reads {r['id']} {pos.get('decision_id')}: cost_reported={pos.get('cost_reported')!r}"); problems += 1
                else:
                    for k in ("placement_holds", "screening_evidence_holds"):
                        if not isinstance(r.get(k), bool):
                            print(f"{shard} compare {r['id']}: {k}={r.get(k)!r}"); problems += 1
            missing = set(want) - set(seen)
            print(f"{shard} {kind}: {len(seen)}/{len(want)} works" + (f", missing {sorted(missing)}" if missing else ""))
            problems += len(missing)
    print(f"\n{problems} problems")
    return problems


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("pool").set_defaults(fn=cmd_pool)
    sub.add_parser("fetch").set_defaults(fn=cmd_fetch)
    sub.add_parser("manifests").set_defaults(fn=cmd_manifests)
    sub.add_parser("validate").set_defaults(fn=cmd_validate)
    s = sub.add_parser("shards"); s.set_defaults(fn=cmd_shards)
    s.add_argument("--max", type=int, default=9)
    args = ap.parse_args()
    args.fn(args)
