#!/usr/bin/env python3
"""Targeted safety census report: what the full texts behind four questions
about the safety part of the decision map measure, assert and cost.

    python3 search/aiwild_report.py            # writes deep-dives/targeted/aiwild/report.md
    python3 search/aiwild_report.py --json     # prints the figures as JSON

Reads, and only reads, $SURVEY_STORE/deep-dives/targeted/aiwild/{manifests/*.json,
reads/*.jsonl, compare/*.jsonl, readers.json}, plus taxonomy5/taxonomy.json and
synthesis-nodes5/nodes.jsonl for the works that carry each decision under the
question's mode (search/aiwild_targeted.py QUESTIONS). Every number is a count
over the records; nothing is typed. Protocol: evidence/aiwild-census-protocol.md.

A position counts only when its decision is one the manifest lists for that
work in that question; a reader's extra position on another decision is kept
in the record and reported here as `extra_positions`, never counted.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, OrderedDict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from aiwild_targeted import HITL_KEYS, QUESTIONS  # noqa: E402

REPO = Path(__file__).resolve().parent.parent
STORE = Path(os.environ.get("SURVEY_STORE", Path.home() / ".survey-store"))
OUT = STORE / "deep-dives" / "targeted" / "aiwild"

EVIDENCE = ("measured-with-control", "measured-no-control", "asserted")
COSTS = ("utility", "latency", "tokens-or-dollars", "none")
PREPRINT = re.compile(r"\bpreprint\b|\barxiv\b|medrxiv|biorxiv", re.I)


def load_jsonl(path: Path) -> list:
    if not path.exists():
        return []
    return [json.loads(l) for l in path.open(encoding="utf-8") if l.strip()]


def direction(note: str | None) -> str:
    """The comparison note's direction: the protocol asks for
    'direction overclaimed|undersold|null'; a note that only uses one of the two
    words says the same thing. Both words, or neither, is unclassified."""
    t = (note or "").lower()
    m = re.findall(r"direction:?\s*\*{0,2}\s*`?(overclaimed|undersold|null|none)", t)
    if m:
        return {"null": "none", "none": "none"}.get(m[-1], m[-1])
    over, under = bool(re.search(r"\boverclaim\w*|\boverstat\w*", t)), bool(re.search(r"\bunders(?:old|tat\w*)\b", t))
    if over != under:
        return "overclaimed" if over else "undersold"
    return "unclassified"


def carrying_sets() -> dict[str, set[str]]:
    """decision id -> works that carry it under its question's mode (all
    options, the leading merged option, or the options about humans), the
    same selection search/aiwild_targeted.py used to build the pool."""
    tax = json.loads((STORE / "taxonomy5" / "taxonomy.json").read_text(encoding="utf-8"))
    decs = {d["id"]: d for d in json.loads((REPO / "evidence" / "decisions.json").read_text(encoding="utf-8"))["decisions"]}
    nodes = {}
    for r in load_jsonl(STORE / "synthesis-nodes5" / "nodes.jsonl"):
        nodes[(r["theme"], r["decision"])] = r
    out = {}
    for spec in QUESTIONS.values():
        for did in spec["ids"]:
            d = decs[did]
            if spec["mode"] == "all":
                ws = {w for opt in tax[d["theme"]][d["decision"]].values() for w in opt}
            else:
                merged = sorted(nodes[(d["theme"], d["decision"])]["fields"]["option"],
                                key=lambda o: -len(o["work_ids"]))
                if spec["mode"] == "leading":
                    merged = merged[:1]
                else:
                    merged = [o for o in merged if any(k in o["text"].lower() for k in HITL_KEYS)]
                ws = {w for o in merged for w in o["work_ids"]}
            out[did] = ws
    return out, decs


def empty_bucket() -> dict:
    return {"records": 0, "positions": 0, "extra_positions": 0,
            "evidence": {k: 0 for k in EVIDENCE}, "cost": {k: 0 for k in COSTS}, "cost_any": 0,
            "compared": 0, "placement_holds": 0, "placement_fails": 0,
            "screening_holds": 0, "screening_fails": 0,
            "direction": {"undersold": 0, "overclaimed": 0, "none": 0, "unclassified": 0}}


def figures() -> dict:
    carry, decs = carrying_sets()
    readers = json.loads((OUT / "readers.json").read_text(encoding="utf-8")) if (OUT / "readers.json").exists() else None
    questions, decisions = OrderedDict(), OrderedDict()
    tot = empty_bucket()
    all_oa, all_readable, all_unreadable, all_read, pos_keys = set(), set(), set(), set(), set()
    preprint_by_work = {}
    for q, spec in QUESTIONS.items():
        m = json.loads((OUT / "manifests" / f"{q}.json").read_text(encoding="utf-8"))
        listed = {w["id"]: {d[0] for d in w["decisions"]} for w in m["works"]}
        unreadable = [u["id"] for u in m["unreadable"]]
        b = empty_bucket()
        b.update({"title": spec["title"], "decisions": list(spec["ids"]), "mode": spec["mode"],
                  "works_carrying": m["n_works_carrying"], "oa": m["n_oa"], "readable": m["n_readable"],
                  "unreadable": unreadable, "read_works": 0})
        all_oa.update(listed); all_oa.update(unreadable)
        all_readable.update(listed); all_unreadable.update(unreadable)
        for did in spec["ids"]:
            d = decs[did]
            decisions[did] = {"question": q, "theme": d["theme"], "decision": d["decision"],
                              "status": d["status"], "mode": spec["mode"],
                              "works_carrying": len(carry[did]),
                              "readable": sum(1 for w, ds in listed.items() if did in ds),
                              "unreadable": sorted(w for w in unreadable if w in carry[did]),
                              "read": 0, "evidence": {k: 0 for k in EVIDENCE},
                              "cost": {k: 0 for k in COSTS}, "cost_any": 0}
            decisions[did]["oa"] = decisions[did]["readable"] + len(decisions[did]["unreadable"])
        read_works = set()
        for shard in sorted((OUT / "manifests" / "shards").glob(f"{q}?.json")):
            for r in load_jsonl(OUT / "reads" / f"{shard.stem}.jsonl"):
                b["records"] += 1
                read_works.add(r["id"]); all_read.add(r["id"])
                preprint_by_work.setdefault(r["id"], bool(PREPRINT.search(r.get("peer_review_observed") or "")))
                for pos in r.get("positions", []):
                    did = pos.get("decision_id")
                    if did not in listed.get(r["id"], set()):
                        b["extra_positions"] += 1
                        continue
                    pos_keys.add((r["id"], did))
                    for bucket in (b, decisions[did]):
                        bucket["positions" if bucket is b else "read"] += 1
                        bucket["evidence"][pos["evidence"]] += 1
                        bucket["cost"][pos["cost_reported"]] += 1
                        bucket["cost_any"] += pos["cost_reported"] != "none"
            for c in load_jsonl(OUT / "compare" / f"{shard.stem}.jsonl"):
                b["compared"] += 1
                b["placement_holds" if c["placement_holds"] else "placement_fails"] += 1
                b["screening_holds" if c["screening_evidence_holds"] else "screening_fails"] += 1
                # direction is a property of a disagreement; a holding record has none
                b["direction"]["none" if c["screening_evidence_holds"] else direction(c.get("screening_note"))] += 1
        b["read_works"] = len(read_works)
        questions[q] = b
        for k in ("records", "positions", "extra_positions", "cost_any", "compared",
                  "placement_holds", "placement_fails", "screening_holds", "screening_fails"):
            tot[k] += b[k]
        for grp in ("evidence", "cost", "direction"):
            for k, v in b[grp].items():
                tot[grp][k] += v
    for d in decisions.values():
        d["percent_allowed"] = d["readable"] >= 3
    carrying_all = set().union(*(carry[d] for d in decisions))
    tot.update({
        "questions": len(questions), "decisions": len(decisions),
        "carrying_works": len(carrying_all),
        "oa_works": len(all_oa), "readable_works": len(all_readable), "unreadable_works": len(all_unreadable),
        "read_works": len(all_read), "distinct_positions": len(pos_keys),
        "preprint_works": sum(1 for v in preprint_by_work.values() if v),
        "reader_models": len(readers["by_model"]) if readers else None,
        "by_model": readers["by_model"] if readers else None,
    })
    return {"questions": questions, "decisions": decisions, "totals": tot}


def render(f: dict) -> str:
    t = f["totals"]
    L = ["# Targeted safety census — report", "",
         "Generated by `python3 search/aiwild_report.py` from `deep-dives/targeted/aiwild/`. "
         "Counts over the reading and comparison records; a position counts only for a decision "
         "the manifest lists for that work in that question.", "",
         f"- Works carrying the {t['decisions']} decisions under the questions' modes: {t['carrying_works']}. "
         f"Open-access works in the pool: {t['oa_works']} ({t['readable_works']} readable, "
         f"{t['unreadable_works']} unreachable); works read: {t['read_works']}; reading records: {t['records']} "
         f"(a work in two questions is read once per question); positions counted: {t['positions']} "
         f"(distinct work–decision pairs {t['distinct_positions']}; extra positions outside the manifest, "
         f"kept but not counted: {t['extra_positions']}).",
         f"- Evidence: measured with a control {t['evidence']['measured-with-control']}, measured without "
         f"{t['evidence']['measured-no-control']}, asserted {t['evidence']['asserted']}.",
         f"- Cost reported: any {t['cost_any']} of {t['positions']} (utility {t['cost']['utility']}, latency "
         f"{t['cost']['latency']}, tokens or dollars {t['cost']['tokens-or-dollars']}, none {t['cost']['none']}).",
         f"- Comparison: placement holds {t['placement_holds']} / fails {t['placement_fails']} of {t['compared']}; "
         f"screening evidence holds {t['screening_holds']} / fails {t['screening_fails']} "
         f"(undersold {t['direction']['undersold']}, overclaimed {t['direction']['overclaimed']}, "
         f"unclassified {t['direction']['unclassified']}).",
         f"- Preprints among read works: {t['preprint_works']} of {t['read_works']}; reader models: {t['by_model']}.", ""]
    for q, b in f["questions"].items():
        L += [f"## {q}. {b['title']}", "",
              f"Decisions {', '.join(b['decisions'])} ({b['mode']}). Works carrying {b['works_carrying']}; "
              f"open access {b['oa']}; readable {b['readable']}; unreachable {len(b['unreadable'])} "
              f"{b['unreadable'] or ''}; read {b['read_works']} works, {b['records']} records, {b['positions']} positions.",
              f"Evidence: with control {b['evidence']['measured-with-control']}, without "
              f"{b['evidence']['measured-no-control']}, asserted {b['evidence']['asserted']}. "
              f"Cost reported {b['cost_any']} (utility {b['cost']['utility']}, latency {b['cost']['latency']}, "
              f"tokens/dollars {b['cost']['tokens-or-dollars']}). Placement holds {b['placement_holds']}/{b['compared']}; "
              f"screening holds {b['screening_holds']}/{b['compared']} (undersold {b['direction']['undersold']}, "
              f"overclaimed {b['direction']['overclaimed']}).", ""]
        for did in b["decisions"]:
            d = f["decisions"][did]
            L.append(f"- {did} ({d['status']}): {d['decision']} — carrying {d['works_carrying']}, OA {d['oa']}, "
                     f"readable {d['readable']}, read {d['read']}; with control {d['evidence']['measured-with-control']}, "
                     f"without {d['evidence']['measured-no-control']}, asserted {d['evidence']['asserted']}; "
                     f"cost reported {d['cost_any']}" + ("" if d["percent_allowed"] else " (counts only: fewer than 3 readable)")
                     + (f"; unreachable {d['unreadable']}" if d["unreadable"] else ""))
        L.append("")
    return "\n".join(L)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    f = figures()
    if a.json:
        print(json.dumps(f, indent=1, ensure_ascii=False))
        return
    (OUT / "report.md").write_text(render(f), encoding="utf-8")
    print(render(f))


if __name__ == "__main__":
    main()
