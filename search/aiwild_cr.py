#!/usr/bin/env python3
"""Camera-ready analyses for the safety-census paper (reviews/v19/venue-reviews-aiwild.md).

    python3 search/aiwild_cr.py prepare    # judge and reader packets
    python3 search/aiwild_cr.py report     # summary.json from the judge outputs

Packets and outputs live in the store; nothing here edits the frozen map or the
frozen census.

- corrections/v1/option-merge/   batch-k.jsonl in, out-k.jsonl out: which option
  rows of a non-thin decision give the same answer to its question.
- corrections/v1/decision-overlap/  the safety-facing decisions, clustered by
  whether they ask the same question.
- deep-dives/targeted/aiwild-cr/control-target/  what each controlled census
  position's control arm varies.
- deep-dives/targeted/aiwild-cr/second-reader/  shard manifests for a blind
  second reading of the census records.
"""
from __future__ import annotations

import argparse
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STORE = Path(os.environ.get("SURVEY_STORE", Path.home() / ".survey-store"))
NODES = STORE / "synthesis-nodes5/nodes.jsonl"
CENSUS = STORE / "deep-dives/targeted/aiwild"
CR = STORE / "deep-dives/targeted/aiwild-cr"
CORR = STORE / "corrections/v1"
SAFETY_THEMES = ("Safety, Security, and Compliance", "Human Oversight and Interaction",
                 "Output Validation and Safety")


def load():
    decs = {(d["theme"], d["decision"]): d
            for d in json.loads((REPO / "evidence/decisions.json").read_text())["decisions"]}
    nodes = []
    for line in open(NODES):
        r = json.loads(line)
        r["id"] = decs[(r["theme"], r["decision"])]["id"]
        nodes.append(r)
    return nodes, decs


def jsonl(path: Path):
    return [json.loads(l) for l in open(path) if l.strip()] if path.exists() else []


def census_records(sub="reads"):
    out = []
    for p in sorted((CENSUS / sub).glob("*.jsonl")):
        for r in jsonl(p):
            r["_shard"] = p.stem
            out.append(r)
    return out


def write_batches(dirpath: Path, items, k):
    dirpath.mkdir(parents=True, exist_ok=True)
    size = -(-len(items) // k)
    for i in range(k):
        with open(dirpath / f"batch-{i}.jsonl", "w") as f:
            for it in items[i * size:(i + 1) * size]:
                f.write(json.dumps(it, ensure_ascii=False) + "\n")


def cmd_prepare(a):
    nodes, decs = load()
    # option merge: every non-thin decision, safety-facing ones in the first batch
    def packet(n):
        return {"decision_id": n["id"], "theme": n["theme"], "question": n["decision"],
                "works": n["status_evidence"]["works"], "status": n["status"],
                "options": [{"i": i, "n": len(o["work_ids"]), "text": o["text"]}
                            for i, o in enumerate(n["fields"]["option"])]}
    nonthin = [n for n in nodes if n["status"] != "thin"]
    saf = [packet(n) for n in nonthin if n["theme"] in SAFETY_THEMES]
    rest = [packet(n) for n in nonthin if n["theme"] not in SAFETY_THEMES]
    write_batches(CORR / "option-merge", saf, 1)
    os.replace(CORR / "option-merge/batch-0.jsonl", CORR / "option-merge/batch-s.jsonl")
    write_batches(CORR / "option-merge", rest, 4)
    # decision overlap: all safety-facing decisions in one packet
    rows = []
    for n in nodes:
        if n["theme"] not in SAFETY_THEMES:
            continue
        d = decs[(n["theme"], n["decision"])]
        top = sorted(n["fields"]["option"], key=lambda o: -len(o["work_ids"]))[:3]
        rows.append({"decision_id": n["id"], "theme": n["theme"], "subtheme": d.get("subtheme"),
                     "question": n["decision"], "works": n["status_evidence"]["works"],
                     "status": n["status"], "top_options": [o["text"][:160] for o in top]})
    (CORR / "decision-overlap").mkdir(parents=True, exist_ok=True)
    with open(CORR / "decision-overlap/batch-0.jsonl", "w") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    # control target: every controlled position of the frozen census
    sealed = {}
    for p in (CENSUS / "sealed").glob("*.json"):
        sealed[p.stem] = json.loads(p.read_text())["extractions"]
    manif = {}
    for p in (CENSUS / "manifests").glob("*.json"):
        for w in json.loads(p.read_text())["works"]:
            manif[(w["id"], p.stem)] = w
    items = []
    for r in census_records():
        m = manif.get((r["id"], r["question"]))
        for pos in r["positions"]:
            if pos["evidence"] != "measured-with-control":
                continue
            opts = [pl["option"] for pl in sealed[r["question"]][r["id"]]["placements"]
                    if pl["decision_id"] == pos["decision_id"]]
            items.append({"key": f"{r['id']}|{r['question']}|{pos['decision_id']}",
                          "id": r["id"], "question": r["question"],
                          "decision_id": pos["decision_id"],
                          "decision": next((q for d, q in m["decisions"] if d == pos["decision_id"]), None),
                          "filed_option": opts, "what_it_does": r["what_it_does"],
                          "position": pos["position"], "control": pos["control"],
                          "result": pos["result"], "text": m["text"]})
    write_batches(CR / "control-target", items, 1)
    # second reader: shard the census works so each shard's word total is even
    recs = []
    for p in sorted((CENSUS / "manifests").glob("*.json")):
        for w in json.loads(p.read_text())["works"]:
            recs.append((p.stem, w))
    recs.sort(key=lambda t: -t[1]["words"])
    shards = [[] for _ in range(a.shards)]
    load_ = [0] * a.shards
    for q, w in recs:
        i = load_.index(min(load_))
        shards[i].append({"question": q, **w})
        load_[i] += w["words"]
    d = CR / "second-reader"
    (d / "reads").mkdir(parents=True, exist_ok=True)
    (d / "compare").mkdir(parents=True, exist_ok=True)
    for i, s in enumerate(shards):
        (d / f"shard-{i}.json").write_text(json.dumps({"shard": i, "words": load_[i], "works": s},
                                                      indent=1, ensure_ascii=False))
    print(f"option-merge: {len(saf)} safety + {len(rest)} other non-thin decisions; "
          f"decision-overlap: {len(rows)}; control-target: {len(items)}; "
          f"second-reader shards: {[len(s) for s in shards]} words {load_}")


def status_of(n_works, groups, s_min=0.5, c_min=0.25, w_min=3):
    """The synthesis status rule (search/synthesize_nodes.py status_of), over
    groups of work ids. Each group's share is the size of its work-id union."""
    sizes = sorted((len(g) for g in groups), reverse=True) + [0, 0]
    f1, f2 = (sizes[0] / n_works, sizes[1] / n_works) if n_works else (0.0, 0.0)
    return ("thin" if n_works < w_min else "settled" if f1 >= s_min else
            "contested" if f1 >= c_min and f2 >= c_min else "open")


def corrected_nodes(nodes):
    """decision id -> dict(original, exact, merged) statuses and group sizes.
    exact: rows with identical text pooled (the synthesis keyed shares by text,
    so a repeated text overwrote the earlier row's count); merged: the judged
    same-answer groups of corrections/v1/option-merge applied as well."""
    merges = {}
    for p in sorted((CORR / "option-merge").glob("out-*.jsonl")):
        for r in jsonl(p):
            merges[r["decision_id"]] = r["groups"]
    out = {}
    for n in nodes:
        opts = n["fields"]["option"]
        works = n["status_evidence"]["works"]
        by_text = defaultdict(set)
        for o in opts:
            by_text[o["text"].strip()] |= set(o["work_ids"])
        # union-find over row indices: identical text, then judged groups
        parent = list(range(len(opts)))

        def find(i):
            while parent[i] != i:
                parent[i] = parent[parent[i]]
                i = parent[i]
            return i
        first = {}
        for i, o in enumerate(opts):
            t = o["text"].strip()
            if t in first:
                parent[find(i)] = find(first[t])
            first.setdefault(t, i)
        for g in merges.get(n["id"], []):
            for j in g[1:]:
                if 0 <= j < len(opts) and 0 <= g[0] < len(opts):
                    parent[find(j)] = find(g[0])
        groups = defaultdict(set)
        rows_in = defaultdict(int)
        for i, o in enumerate(opts):
            groups[find(i)] |= set(o["work_ids"])
            rows_in[find(i)] += 1
        dup_works = sum(sum(len(opts[i]["work_ids"]) for i in range(len(opts)) if find(i) == r) - len(g)
                        for r, g in groups.items())
        out[n["id"]] = {
            "theme": n["theme"], "works": works, "original": n["status"],
            "exact": status_of(works, list(by_text.values())),
            "merged": status_of(works, list(groups.values())),
            "rows": len(opts), "rows_merged": len(groups),
            "judged": n["id"] in merges and bool(merges[n["id"]]),
            "double_counted": dup_works,
            "top_merged": sorted((len(g) for g in groups.values()), reverse=True)[:2]}
    return out


def census_view(reads_dir: Path, compare_dir: Path):
    """(work, question, decision) -> position, with placement_holds attached."""
    comp = {}
    for p in sorted(compare_dir.glob("*.jsonl")):
        for r in jsonl(p):
            comp[(r["id"], r["question"])] = r
    out = {}
    for p in sorted(reads_dir.glob("*.jsonl")):
        for r in jsonl(p):
            c = comp.get((r["id"], r["question"]), {})
            for pos in r.get("positions", []):
                out[(r["id"], r["question"], pos["decision_id"])] = dict(
                    pos, placement_holds=c.get("placement_holds"),
                    screening_holds=c.get("screening_evidence_holds"))
    return out


def kappa(pairs):
    pairs = [(a, b) for a, b in pairs if a is not None and b is not None]
    if not pairs:
        return None, 0
    n = len(pairs)
    po = sum(a == b for a, b in pairs) / n
    ca, cb = Counter(a for a, _ in pairs), Counter(b for _, b in pairs)
    pe = sum(ca[k] * cb[k] for k in set(ca) | set(cb)) / n / n
    return (round((po - pe) / (1 - pe), 3) if pe < 1 else 1.0), n, round(po, 3)


def compute():
    """Every camera-ready figure, recomputed from the store. No side effects."""
    nodes, decs = load()
    corr = corrected_nodes(nodes)
    saf = {i for i, c in corr.items() if c["theme"] in SAFETY_THEMES}
    summ = {}
    for scope, ids in (("all", set(corr)), ("safety", saf)):
        summ[scope] = {k: dict(Counter(corr[i][k] for i in ids)) for k in ("original", "exact", "merged")}
        summ[scope]["changed_exact"] = sorted(i for i in ids if corr[i]["exact"] != corr[i]["original"])
        summ[scope]["changed_merged"] = sorted(i for i in ids if corr[i]["merged"] != corr[i]["original"])
        summ[scope]["judged_with_merge"] = sum(1 for i in ids if corr[i]["judged"])
        summ[scope]["double_counted_works"] = sum(corr[i]["double_counted"] for i in ids)
    # census: confirmed placements, first reader
    first = census_view(CENSUS / "reads", CENSUS / "compare")
    manifest_dec = {}
    for p in (CENSUS / "manifests").glob("*.json"):
        for w in json.loads(p.read_text())["works"]:
            manifest_dec[(w["id"], p.stem)] = {d for d, _ in w["decisions"]}
    counted = {k: v for k, v in first.items() if k[2] in manifest_dec.get((k[0], k[1]), set())}
    conf = {k: v for k, v in counted.items() if v["placement_holds"]}
    def ev(d):
        return dict(Counter(v["evidence"] for v in d.values()))
    census = {"positions": len(counted), "evidence": ev(counted),
              "confirmed_positions": len(conf), "confirmed_evidence": ev(conf),
              "failed_records": sorted({f"{k[0]}|{k[1]}" for k, v in counted.items() if v["placement_holds"] is False}),
              "per_decision": {}}
    for did in sorted({k[2] for k in counted}):
        a_ = {k: v for k, v in counted.items() if k[2] == did}
        b_ = {k: v for k, v in conf.items() if k[2] == did}
        census["per_decision"][did] = {"positions": len(a_), "evidence": ev(a_),
                                       "confirmed": len(b_), "confirmed_evidence": ev(b_)}
    # control target (frozen census, controlled positions)
    ct = jsonl(CR / "control-target/out-0.jsonl")
    items = {it["key"]: it for it in jsonl(CR / "control-target/batch-0.jsonl")}
    census["control_target"] = dict(Counter(r["control_target"] for r in ct))
    census["control_target_confirmed"] = dict(Counter(
        r["control_target"] for r in ct
        if conf.get(tuple(r["key"].split("|")[:2]) + (r["key"].split("|")[2],))))
    census["control_target_by_decision"] = {}
    for r in ct:
        did = r["key"].split("|")[2]
        census["control_target_by_decision"].setdefault(did, Counter())[r["control_target"]] += 1
    # second reader agreement
    second = census_view(CR / "second-reader/reads", CR / "second-reader/compare")
    common = [k for k in counted if k in second]
    census["second_reader"] = {
        "positions_compared": len(common),
        "evidence_kappa": kappa([(counted[k]["evidence"], second[k]["evidence"]) for k in common]),
        "placement_kappa": kappa([(counted[k]["placement_holds"], second[k]["placement_holds"]) for k in common]),
        "evidence_confusion": dict(Counter(f"{counted[k]['evidence']} -> {second[k]['evidence']}" for k in common)),
    }
    # extended census: the frozen census plus the arXiv preprints of works it
    # could not read. A position counts only for a decision the work's manifest
    # lists. Control target: the judge's code for frozen positions, the reader's
    # own field for arXiv positions.
    AX = CR / "arxiv"
    ax_manifest = {}
    for p in sorted((AX / "manifests").glob("*.json")):
        m = json.loads(p.read_text())
        for w in m["works"]:
            ax_manifest[(w["id"], p.stem)] = {d for d, _ in w["decisions"]}
    ax_all = census_view(AX / "reads", AX / "compare") if (AX / "reads").exists() else {}
    ax = {k: v for k, v in ax_all.items() if k[2] in ax_manifest.get((k[0], k[1]), set())}
    ct_frozen = {tuple(r["key"].split("|")): r["control_target"] for r in ct}
    ext = {}
    for k, v in counted.items():
        ext[k] = dict(v, source="oa", control_target=ct_frozen.get(k, "none"))
    for k, v in ax.items():
        t = v.get("control_target") or "none"
        if v["evidence"] != "measured-with-control":
            t = "none"
        ext[k] = dict(v, source="arxiv", control_target=t)
    def summarize(d):
        return {"positions": len(d), "works": len({k[0] for k in d}),
                "evidence": dict(Counter(v["evidence"] for v in d.values())),
                "control_target": dict(Counter(v["control_target"] for v in d.values()
                                               if v["evidence"] == "measured-with-control")),
                "cost_any": sum(1 for v in d.values() if str(v.get("cost_reported", "none")).split(",")[0].strip() != "none")}
    confirmed_ext = {k: v for k, v in ext.items() if v["placement_holds"]}
    qinfo = {}
    for q in ("Q1", "Q2", "Q3", "Q4"):
        fm = json.loads((CENSUS / "manifests" / f"{q}.json").read_text())
        am = json.loads((AX / "manifests" / f"{q}.json").read_text()) if (AX / "manifests" / f"{q}.json").exists() else {}
        qinfo[q] = {"carrying": fm["n_works_carrying"], "oa": fm["n_oa"], "oa_read": fm["n_readable"],
                    "remaining": am.get("n_remaining"), "arxiv": am.get("n_arxiv"),
                    "arxiv_readable": am.get("n_readable"),
                    "all": summarize({k: v for k, v in ext.items() if k[1] == q}),
                    "confirmed": summarize({k: v for k, v in confirmed_ext.items() if k[1] == q})}
    per_dec = {}
    for did in sorted({k[2] for k in ext}):
        per_dec[did] = {"all": summarize({k: v for k, v in ext.items() if k[2] == did}),
                        "confirmed": summarize({k: v for k, v in confirmed_ext.items() if k[2] == did}),
                        "arxiv_positions": sum(1 for k in ax if k[2] == did)}
    census["extended"] = {
        "arxiv_records": len({(k[0], k[1]) for k in ax_all}),
        "arxiv_works": len({k[0] for k in ax_all}),
        "arxiv_extra_positions": len(ax_all) - len(ax),
        "wrong_text": sorted({k[0] for k, v in ax_all.items() if False}),
        "all": summarize(ext), "confirmed": summarize(confirmed_ext),
        "failed_records": len({(k[0], k[1]) for k, v in ext.items() if v["placement_holds"] is False}),
        "records": len({(k[0], k[1]) for k in ext}),
        "questions": qinfo, "decisions": per_dec}
    # thresholds over the safety-facing decisions, from the stored status evidence
    def st(e, s_min=0.5, c_min=0.25, w_min=3):
        if e["works"] < w_min:
            return "thin"
        if e["top_option_share"] >= s_min:
            return "settled"
        if e["top_option_share"] >= c_min and e["second_option_share"] >= c_min:
            return "contested"
        return "open"
    sn = [n for n in nodes if n["theme"] in SAFETY_THEMES]
    assert all(st(n["status_evidence"]) == n["status"] for n in sn)
    grid = {}
    for label, kw in (("declared", {}), ("s0.6", {"s_min": 0.6}), ("s0.7", {"s_min": 0.7}),
                      ("s0.8", {"s_min": 0.8}), ("c0.2", {"c_min": 0.2}), ("c0.3", {"c_min": 0.3}),
                      ("w5", {"w_min": 5}), ("w10", {"w_min": 10})):
        grid[label] = dict(Counter(st(n["status_evidence"], **kw) for n in sn))
    # overlapping decisions: each judged cluster counted once, by its largest member
    ov = json.loads((CORR / "decision-overlap/out-0.json").read_text()) if (CORR / "decision-overlap/out-0.json").exists() else {"clusters": []}
    member = {}
    for c in ov["clusters"]:
        lead = max(c["ids"], key=lambda i: corr[i]["works"])
        for i in c["ids"]:
            member[i] = lead
    collapsed = Counter(corr[i]["original"] for i in saf if member.get(i, i) == i)
    mixed = sum(1 for c in ov["clusters"] if len({corr[i]["original"] for i in c["ids"]}) > 1)
    overlap = {"clusters": len(ov["clusters"]), "decisions_in_clusters": len(member),
               "collapsed_count": sum(collapsed.values()), "collapsed": dict(collapsed),
               "clusters_with_mixed_status": mixed}
    out = {"maps": summ, "census": census, "thresholds_safety": grid, "overlap_safety": overlap,
           "decisions": {i: corr[i] for i in sorted(saf)}}
    return out


def cmd_report(a):
    out = compute()
    summ, census, grid, overlap = out["maps"], out["census"], out["thresholds_safety"], out["overlap_safety"]
    (CR / "summary.json").write_text(json.dumps(out, indent=1, default=dict))
    print(json.dumps({"maps": {k: {kk: vv for kk, vv in v.items() if not kk.startswith("changed")}
                               for k, v in summ.items()},
                      "changed_safety": summ["safety"]["changed_merged"],
                      "thresholds_safety": grid, "overlap_safety": overlap,
                      "census": {k: v for k, v in census.items() if k not in ("per_decision", "control_target_by_decision")}},
                     indent=1, default=dict))


def cmd_human(a):
    """Blinded forms for a small human validation (meta-review request). Three
    item kinds, shuffled within kind with a fixed seed:
      merge      pairs of option rows from one safety decision: every pair the
                 merge judge grouped, plus as many ungrouped pairs drawn from the
                 same decisions, unlabeled, so the labeller cannot tell which is which
      placement  a work, a safety decision and the option it is filed under
      evidence   a census position: the reader's position, control and result,
                 to check against the paper
    Keys and the hidden truth go to human/key.json; forms to human/*.csv."""
    import csv
    import random
    rnd = random.Random(20261123)
    nodes, decs = load()
    byid = {n["id"]: n for n in nodes}
    merges = {r["decision_id"]: r["groups"] for r in jsonl(CORR / "option-merge/out-s.jsonl")}
    pairs = []
    for did, groups in merges.items():
        opts = byid[did]["fields"]["option"]
        grouped = set()
        for g in groups:
            for i in g:
                grouped.add(i)
            for x in range(len(g)):
                for y in range(x + 1, len(g)):
                    pairs.append((did, g[x], g[y], True))
        cand = [(i, j) for i in range(len(opts)) for j in range(i + 1, len(opts))
                if not any(i in g and j in g for g in groups)]
        rnd.shuffle(cand)
        for i, j in cand[:max(1, sum(1 for g in groups for _ in g) // 2)]:
            pairs.append((did, i, j, False))
    rnd.shuffle(pairs)
    meta = {}
    with open(STORE / "screening5/rows.jsonl") as f:
        for line in f:
            r = json.loads(line)
            meta[r["id"]] = r
    saf = [n for n in nodes if n["theme"] in SAFETY_THEMES and n["status"] != "thin"]
    plc = [(n["id"], o["text"], w) for n in saf for o in n["fields"]["option"] for w in o["work_ids"]]
    rnd.shuffle(plc)
    plc = plc[:a.n_placement]
    ev = list(census_view(CENSUS / "reads", CENSUS / "compare").items())
    rnd.shuffle(ev)
    ev = ev[:a.n_evidence]
    d = CR / "human"
    d.mkdir(parents=True, exist_ok=True)
    key = {"seed": 20261123, "merge": {}, "placement": {}, "evidence": {}}
    with open(d / "form-merge.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["key", "decision", "row_a", "row_b", "same_answer (yes/no)", "note"])
        for k, (did, i, j, truth) in enumerate(pairs):
            o = byid[did]["fields"]["option"]
            kk = f"m{k:03d}"
            key["merge"][kk] = {"decision_id": did, "rows": [i, j], "judge_merged": truth}
            w.writerow([kk, byid[did]["decision"], o[i]["text"], o[j]["text"], "", ""])
    with open(d / "form-placement.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["key", "title", "abstract", "decision", "option", "decision_addressed (yes/partly/no)",
                    "option_held (yes/partly/no/cannot_tell)", "note"])
        for k, (did, opt, wid) in enumerate(plc):
            m = meta.get(wid, {})
            kk = f"p{k:03d}"
            key["placement"][kk] = {"decision_id": did, "work": wid}
            w.writerow([kk, m.get("title", ""), m.get("abstract", ""), byid[did]["decision"], opt, "", "", ""])
    with open(d / "form-evidence.csv", "w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["key", "work", "pdf_or_text", "decision", "reader_position", "reader_control", "reader_result",
                    "evidence (measured-with-control/measured-no-control/asserted)",
                    "control_target (head-to-head/option-vs-none/other-variable/none)", "note"])
        for k, ((wid, q, did), v) in enumerate(ev):
            kk = f"e{k:03d}"
            key["evidence"][kk] = {"work": wid, "question": q, "decision_id": did,
                                   "reader_evidence": v["evidence"]}
            w.writerow([kk, wid, str(CENSUS / "text" / f"{wid}.txt"), byid[did]["decision"],
                        v["position"], v["control"], v["result"], "", "", ""])
    (d / "key.json").write_text(json.dumps(key, indent=1))
    print(f"human forms: merge {len(pairs)}, placement {len(plc)}, evidence {len(ev)} -> {d}")


def cmd_shard_arxiv(a):
    """Shard the arXiv-extension manifests for parallel readers, balanced by words."""
    d = CR / "arxiv"
    recs = []
    for p in sorted((d / "manifests").glob("*.json")):
        for w in json.loads(p.read_text())["works"]:
            recs.append({"question": p.stem, **w})
    recs.sort(key=lambda r: -r["words"])
    shards, load_ = [[] for _ in range(a.shards)], [0] * a.shards
    for r in recs:
        i = load_.index(min(load_))
        shards[i].append(r)
        load_[i] += r["words"]
    (d / "reads").mkdir(exist_ok=True)
    (d / "compare").mkdir(exist_ok=True)
    for i, sh in enumerate(shards):
        (d / f"shard-{i}.json").write_text(json.dumps({"shard": i, "words": load_[i], "works": sh},
                                                      indent=1, ensure_ascii=False))
    print(f"arXiv records {len(recs)}; shards {[len(s) for s in shards]} words {load_}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["prepare", "report", "human", "shard-arxiv"])
    ap.add_argument("--shards", type=int, default=6)
    ap.add_argument("--n-placement", type=int, default=50)
    ap.add_argument("--n-evidence", type=int, default=30)
    a = ap.parse_args()
    {"prepare": cmd_prepare, "report": cmd_report, "human": cmd_human, "shard-arxiv": cmd_shard_arxiv}[a.cmd](a)
