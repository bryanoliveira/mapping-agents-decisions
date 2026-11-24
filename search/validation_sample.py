#!/usr/bin/env python3
"""validation_sample.py -- stratified semantic-validation sample of the map.

The venue reviews asked for stage-specific error rates on a random sample:
screening (admitted and rejected works), work-to-decision placement, option
assignment and synthesis. This draws that sample once, with a fixed seed, writes
judge packets, exports a blank CSV form for human annotators, and tallies
labels. The first labelling pass is a model validation (claude-opus-5.5, high
effort); human passes fill the same forms.

    python3 search/validation_sample.py prepare     # packets + human CSV forms
    python3 search/validation_sample.py report      # tallies the model labels

Store: $SURVEY_STORE/camera-ready-validation/model-validation/
"""
from __future__ import annotations

import collections
import csv
import glob
import json
import os
import random
import sys
from pathlib import Path

STORE = Path(os.environ.get("SURVEY_STORE", Path.home() / ".survey-store"))
REPO = Path(__file__).resolve().parent.parent
OUT = STORE / "camera-ready-validation" / "model-validation"
SEED = 20261113
N = {"screen_admitted": 50, "screen_rejected": 50, "placement": 150, "synthesis": 50}
SHARD = {"screening": 1, "placement": 3, "synthesis": 2}


def jl(path):
    return [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]


def prepare() -> None:
    rng = random.Random(SEED)
    meta = {r["id"]: r for r in jl(STORE / "broad-manifest.jsonl")}
    rows = {r["id"]: r for r in jl(STORE / "screening5/rows.jsonl")}
    surv = set(json.loads((STORE / "dedup5/survivors.json").read_text()))
    tax = json.loads((STORE / "taxonomy5/taxonomy.json").read_text())
    dec = json.loads((REPO / "evidence/decisions.json").read_text())["decisions"]
    did = {(d["theme"], d["decision"]): d["id"] for d in dec}

    def work(w):
        m, r = meta.get(w, {}), rows.get(w, {})
        return {"id": w, "title": m.get("title"), "abstract": m.get("abstract"),
                "extraction": {k: r.get(k) for k in ("mechanism", "results", "takeaways",
                                                      "evidence_role")}}

    admitted = sorted(w for w in surv if w in rows and rows[w]["keep"])
    rejected = sorted(w for w, r in rows.items() if not r["keep"] and w not in surv and w in meta)
    screening = [dict(work(w), item="screen", stratum="admitted", verdict="keep")
                 for w in rng.sample(admitted, N["screen_admitted"])]
    screening += [dict(work(w), item="screen", stratum="rejected", verdict="reject",
                       reject_route=rows[w]["reject_route"])
                  for w in rng.sample(rejected, N["screen_rejected"])]
    rng.shuffle(screening)                       # the judge does not see strata in order

    pls = sorted((did[(th, q)], th, q, opt, w) for th, ds in tax.items()
                 for q, opts in ds.items() for opt, ws in opts.items() for w in ws)
    placement = [dict(work(w), item="placement", decision_id=d, theme=th, decision=q, option=opt)
                 for d, th, q, opt, w in rng.sample(pls, N["placement"])]

    nodes = jl(STORE / "synthesis-nodes5/nodes.jsonl")
    opt_rows = sorted(((did.get((n["theme"], n["decision"])), n["theme"], n["decision"],
                        o["text"], tuple(sorted(set(o["work_ids"]))))
                       for n in nodes if n["status"] != "thin" for o in n["fields"]["option"]),
                      key=lambda x: (x[0] or "", x[3]))
    synthesis = []
    for d, th, q, text, ws in rng.sample(opt_rows, N["synthesis"]):
        shown = sorted(rng.sample(list(ws), min(5, len(ws))))
        synthesis.append({"item": "synthesis", "decision_id": d, "theme": th, "decision": q,
                          "option_row": text, "n_attributed": len(ws),
                          "works": [work(w) for w in shown]})

    OUT.mkdir(parents=True, exist_ok=True)
    hidden = {}
    for name, items in (("screening", screening), ("placement", placement),
                        ("synthesis", synthesis)):
        for i in range(SHARD[name]):
            with open(OUT / f"{name}-{i}.jsonl", "w") as fh:
                for k, it in enumerate(items[i::SHARD[name]]):
                    it = dict(it, key=f"{name}-{i}-{k:03d}")
                    if name == "screening":     # blind: the pipeline's verdict goes to a sidecar
                        hidden[it["key"]] = {x: it.pop(x, None) for x in
                                             ("stratum", "verdict", "reject_route", "extraction")}
                    fh.write(json.dumps(it) + "\n")
    (OUT / "screening-key.json").write_text(json.dumps(hidden, indent=1))
    # blank human forms: one row per item, the verdict columns empty
    forms = {"screening": ["key", "id", "title", "should_keep", "note"],
             "placement": ["key", "id", "title", "decision_id", "decision", "option",
                           "decision_addressed", "option_held", "note"],
             "synthesis": ["key", "decision_id", "decision", "option_row", "work_id",
                           "row_describes_work", "note"]}
    for name, cols in forms.items():
        with open(OUT / f"human-form-{name}.csv", "w", newline="") as fh:
            wr = csv.writer(fh)
            wr.writerow(cols)
            for f in sorted(glob.glob(str(OUT / f"{name}-[0-9]*.jsonl"))):
                for it in jl(f):
                    if name == "synthesis":
                        for w in it["works"]:
                            wr.writerow([it["key"], it["decision_id"], it["decision"],
                                         it["option_row"], w["id"], "", ""])
                    else:
                        base = {"key": it["key"], "id": it["id"], "title": it["title"],
                                "decision_id": it.get("decision_id"),
                                "decision": it.get("decision"), "option": it.get("option")}
                        wr.writerow([base.get(c, "") for c in cols])
    print(f"screening {len(screening)}, placement {len(placement)}, synthesis {len(synthesis)} "
          f"rows ({sum(len(s['works']) for s in synthesis)} work checks); {OUT}")


def report() -> dict:
    lab = {}
    for f in sorted(glob.glob(str(OUT / "labels-*.jsonl"))):
        for r in jl(f):
            lab[r["key"]] = r
    items = {it["key"]: it for f in sorted(glob.glob(str(OUT / "*-[0-9].jsonl")))
             for it in jl(f)}
    hidden = json.loads((OUT / "screening-key.json").read_text())
    res = {"items": len(items), "labelled": len(lab)}
    sc = collections.Counter()
    pl_d, pl_o = collections.Counter(), collections.Counter()
    sy = collections.Counter()
    for k, it in items.items():
        L = lab.get(k)
        if not L:
            continue
        if it["item"] == "screen":
            sc[(hidden[k]["stratum"], L["should_keep"])] += 1
        elif it["item"] == "placement":
            pl_d[L["decision_addressed"]] += 1
            pl_o[L["option_held"]] += 1
        else:
            for w in L["works"]:
                sy[w["row_describes_work"]] += 1
    res["screening"] = {f"{a}|{b}": v for (a, b), v in sorted(sc.items())}
    res["placement_decision"] = dict(pl_d)
    res["placement_option"] = dict(pl_o)
    res["synthesis_work_checks"] = dict(sy)
    return res


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "prepare":
        prepare()
    elif cmd == "report":
        print(json.dumps(report(), indent=1))
    else:
        sys.exit(__doc__)
