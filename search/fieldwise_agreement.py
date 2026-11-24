#!/usr/bin/env python3
"""fieldwise_agreement.py -- per-field agreement for the 219 full-text audit readings.

The stage-8 audit (`evidence/stage8-reading-protocol.md`) scores only the
extraction's claim fields (takeaways, results). This adds the two fields that
build the map: is the work placed at a decision it addresses, and does it hold
the option it is filed under. It also codes the source of each of the 128
claim-field disagreements (abstract framing vs extraction error).

    python3 search/fieldwise_agreement.py prepare   # writes judge packets to the store
    python3 search/fieldwise_agreement.py report    # tallies judge output; no model call

Judges write $SURVEY_STORE/camera-ready-validation/fieldwise/out-*.jsonl, one
object per packet (schema in evidence/fieldwise-agreement.md).
"""
from __future__ import annotations

import collections
import glob
import json
import os
import sys
from pathlib import Path

STORE = Path(os.environ.get("SURVEY_STORE", Path.home() / ".survey-store"))
REPO = Path(__file__).resolve().parent.parent
OUT = STORE / "camera-ready-validation" / "fieldwise"
DD = STORE / "deep-dives"


def jl(path):
    return [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]


def placements() -> dict[str, list[dict]]:
    tax = json.loads((STORE / "taxonomy5/taxonomy.json").read_text())
    dec = json.loads((REPO / "evidence/decisions.json").read_text())["decisions"]
    did = {(d["theme"], d["decision"]): d["id"] for d in dec}
    pl = collections.defaultdict(list)
    for th, ds in tax.items():
        for q, opts in ds.items():
            for opt, ws in opts.items():
                for w in ws:
                    pl[w].append({"decision_id": did.get((th, q)), "theme": th,
                                  "decision": q, "option": opt})
    return pl


def prepare() -> None:
    cmp = [r for f in sorted(glob.glob(str(DD / "compare/*.jsonl"))) for r in jl(f)]
    reads = {}
    for f in sorted(glob.glob(str(DD / "reads/*.jsonl"))):
        for r in jl(f):
            reads[(r["id"], r["theme"])] = r          # a later correction line wins
    sealed = {}
    for f in glob.glob(str(DD / "sealed/*.json")):
        s = json.load(open(f))
        for e in s["extractions"]:
            sealed[(e["id"], s["theme"])] = e
    ids = sorted({r["id"] for r in cmp})
    meta = {}
    with (STORE / "broad-manifest.jsonl").open() as fh:
        for r in map(json.loads, fh):
            if r["id"] in ids:
                meta[r["id"]] = {"title": r.get("title"), "abstract": r.get("abstract")}
    pl = placements()
    OUT.mkdir(parents=True, exist_ok=True)
    packets = []
    for w in ids:
        rs = [r for r in cmp if r["id"] == w]
        txt = DD / "text" / f"{w}.txt"
        packets.append({
            "id": w, **meta.get(w, {}),
            "fulltext": str(txt) if txt.exists() else None,
            "audits": [{"theme": r["theme"], "compare": r,
                        "sealed_extraction": sealed.get((w, r["theme"])),
                        "fulltext_reading": reads.get((w, r["theme"]))} for r in rs],
            "placements": pl[w],
        })
    n_batches = 6
    for i in range(n_batches):
        with open(OUT / f"batch-{i}.jsonl", "w") as fh:
            for p in packets[i::n_batches]:
                fh.write(json.dumps(p) + "\n")
    print(f"{len(packets)} packets, {sum(len(p['placements']) for p in packets)} placements, "
          f"{sum(1 for p in packets for a in p['audits'] if not a['compare']['agrees'])} "
          f"disagreements, {sum(1 for p in packets if not p['fulltext'])} without text, "
          f"{n_batches} batches in {OUT}")


def report() -> dict:
    outs = [r for f in sorted(glob.glob(str(OUT / "out-*.jsonl"))) for r in jl(f)]
    dec, opt, src = collections.Counter(), collections.Counter(), collections.Counter()
    both = collections.Counter()
    for r in outs:
        for p in r["placements"]:
            dec[p["decision_addressed"]] += 1
            opt[p["option_held"]] += 1
            both[(p["decision_addressed"], p["option_held"])] += 1
        for d in r.get("disagreements", []):
            src[d["source"]] += 1
    res = {"works": len(outs), "placements": sum(dec.values()),
           "decision_addressed": dict(dec), "option_held": dict(opt),
           "joint": {f"{a}|{b}": v for (a, b), v in both.items()},
           "disagreement_source": dict(src)}
    return res


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "prepare":
        prepare()
    elif cmd == "report":
        print(json.dumps(report(), indent=1))
    else:
        sys.exit(__doc__)
