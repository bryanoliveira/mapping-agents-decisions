#!/usr/bin/env python3
"""Give each theme a depth its evidence supports.

The first subtheme pass split every theme with at least eight decisions into
named areas, whatever the evidence behind them. That produced two opposite
faults at once. "Agent Capability and Specialization" got five named areas out
of 26 work-attributions, so a reader meets a heading like "Speculative
Execution" backed by one abstract. Meanwhile "Agent Control Flow and
Orchestration" carries 3,178 attributions across 176 decisions under fifteen
flat headings, which is still too much to study one at a time.

Depth here follows mass. Mass is work-attributions: the sum over a theme's
decisions of the works behind each. It counts a paper once per decision it
speaks to, which is the right unit because the question is how much evidence
supports statements at this level, not how many distinct papers exist.

The thresholds are shares of total mass rather than absolute counts, so the
rule survives the corpus growing:

    >= 10%   two layers   subtheme, then a group within it
    1-10%    one layer    subthemes, as now
    < 1%     none         the theme is its own list

On the current 15,047 attributions those cuts fall where the distribution
already separates: four themes hold 10% or more (Control Flow 21.1%, Memory
14.1%, Evaluation 10.5%, Safety 10.3%), eleven sit between 1% and 10%, and the
remaining twenty are below 1% -- several of them a single decision behind a
category name.

The floor is a statement about what may be asserted, not about what is kept. A
decision with one work stays in the tree and stays in the evidence export with
its count visible. What the floor governs is whether a group of them is
presented as an area of the field.

    python3 search/regroup_by_mass.py plan          # what the rule decides
    /tmp/embvenv/bin/python search/regroup_by_mass.py split --concurrency 24
"""
from __future__ import annotations

import argparse
import json
import os
import threading
from pathlib import Path

STORE = Path(os.environ.get("SURVEY_STORE", Path.home() / ".survey-store"))
TAX = STORE / os.environ.get("CLUSTER_TAXONOMY", "taxonomy5")

# Shares of total work-attributions. See the module docstring for why these are
# shares and not counts.
TWO_LAYER_SHARE = 0.10
ONE_LAYER_SHARE = 0.01
# A group that would hold fewer decisions than this is not worth a heading of
# its own; its decisions stay directly under the subtheme.
MIN_GROUP = 4


def mass(decisions: dict) -> int:
    """Work-attributions: a work counted once per decision it supports."""
    return sum(len({i for v in opts.values() for i in v})
               for opts in decisions.values())


def load():
    tax = json.loads((TAX / "taxonomy.json").read_text(encoding="utf-8"))
    subs_path = TAX / "subthemes.json"
    subs = (json.loads(subs_path.read_text(encoding="utf-8"))
            if subs_path.exists() else {})
    return tax, subs


def depth_for(share: float) -> int:
    if share >= TWO_LAYER_SHARE:
        return 2
    if share >= ONE_LAYER_SHARE:
        return 1
    return 0


def plan_rows(tax: dict):
    total = sum(mass(d) for d in tax.values())
    rows = []
    for theme, decs in tax.items():
        m = mass(decs)
        rows.append({"theme": theme, "mass": m, "share": m / total,
                     "decisions": len(decs), "depth": depth_for(m / total)})
    rows.sort(key=lambda r: -r["mass"])
    return rows, total


def cmd_plan(a):
    tax, subs = load()
    rows, total = plan_rows(tax)
    print(f"total work-attributions: {total}")
    print(f"{'mass':>6} {'share':>6} {'decs':>5} {'now':>4} {'depth':>5}  theme")
    for r in rows:
        now = len(subs.get(r["theme"], {})) or "-"
        print(f"{r['mass']:6} {r['share']:6.1%} {r['decisions']:5} "
              f"{now:>4} {r['depth']:5}  {r['theme'][:44]}")
    by = {}
    for r in rows:
        by[r["depth"]] = by.get(r["depth"], 0) + 1
    print()
    print("themes by depth:", {k: by[k] for k in sorted(by, reverse=True)})


def cmd_apply(a):
    """Write the depth plan and flatten the themes that no longer earn a layer.

    Flattening is mechanical, so it runs without the model: a theme below the
    one-layer share keeps its decisions directly, and its invented area names
    are dropped. Deepening needs induction and lives in `split`.
    """
    tax, subs = load()
    rows, total = plan_rows(tax)
    depth = {r["theme"]: r["depth"] for r in rows}

    out, flattened = {}, []
    for theme, decs in tax.items():
        if depth[theme] == 0:
            if len(subs.get(theme, {})) > 1:
                flattened.append((theme, len(subs[theme])))
            # One group named for the theme itself: the export renders this as
            # a plain list of questions, with no invented areas.
            out[theme] = {theme: sorted(decs)}
        else:
            out[theme] = subs.get(theme) or {theme: sorted(decs)}

    (TAX / "subthemes.json").write_text(
        json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    (TAX / "depth-plan.json").write_text(
        json.dumps({"total_mass": total, "themes": rows}, indent=1,
                   ensure_ascii=False), encoding="utf-8")
    placed = sum(len(q) for v in out.values() for q in v.values())
    flat = sum(len(d) for d in tax.values())
    assert placed == flat, f"{placed} decisions placed, {flat} in the taxonomy"
    print(f"flattened {len(flattened)} themes below {ONE_LAYER_SHARE:.0%} mass:")
    for theme, n in flattened:
        print(f"  {theme[:46]} — {n} invented areas dropped")
    print(f"subthemes now: {sum(len(v) for v in out.values())}")
    print(f"wrote {TAX / 'subthemes.json'} and depth-plan.json")


def cmd_split(a):
    """Add a third layer inside the subthemes of the largest themes.

    Only themes at or above the two-layer share, and only their subthemes
    holding at least MIN_GROUP * 2 decisions: splitting six questions into
    groups of three names two areas where there is one.
    """
    import sys
    sys.path.insert(0, str(Path(__file__).parent))
    from cluster_semantic import (call, run_pool, _neighbour_order,
                                  SUBTHEME_SCHEMA, EMB_MODEL)
    from sentence_transformers import SentenceTransformer

    BRIEF = """You are organising the research questions inside one subtheme of
a survey of LLM-agent engineering decisions.

These questions all concern the same area. Split them into the smaller groups a
reader would take one at a time. Each group has:
- `name`: a short noun phrase naming what the group is about. Never a question.
- `questions`: every input line belonging to it, copied EXACTLY as given.

A question belongs to exactly one group. Do not invent questions. Prefer groups
of several questions; a single distinctive question may stand alone. If these
questions genuinely do not divide, return one group holding all of them."""

    tax, subs = load()
    rows, _ = plan_rows(tax)
    deep = {r["theme"] for r in rows if r["depth"] == 2}
    print(f"two-layer themes: {len(deep)}")

    jobs = []
    for theme in deep:
        for sub, qs in subs.get(theme, {}).items():
            if len(qs) >= MIN_GROUP * 2:
                jobs.append((theme, sub, qs))
    print(f"{len(jobs)} subthemes to split", flush=True)
    if not jobs:
        return

    emb = SentenceTransformer(EMB_MODEL)
    path = TAX / "groups-raw.jsonl"
    done = set()
    if path.exists():
        for l in open(path, encoding="utf-8"):
            if l.strip():
                r = json.loads(l)
                done.add((r["theme"], r["subtheme"]))
    jobs = [j for j in jobs if (j[0], j[1]) not in done]
    if not jobs:
        print("all splits already done")
    else:
        fh = open(path, "a", encoding="utf-8")
        lock = threading.Lock()

        def do(item):
            theme, sub, qs = item
            e = emb.encode(qs, normalize_embeddings=True, show_progress_bar=False)
            ordered = [qs[i] for i in _neighbour_order(e)]
            user = (f"THEME: {theme}\nSUBTHEME: {sub}\n\nRESEARCH QUESTIONS:\n"
                    + "\n".join(ordered))
            obj = call(BRIEF, user, SUBTHEME_SCHEMA, max_tokens=5000)
            allowed = set(qs)
            groups = []
            for g in obj.get("subthemes", []):
                picked = [q for q in g.get("questions", []) if q in allowed]
                if picked and g.get("name"):
                    groups.append({"name": g["name"].strip(), "questions": picked})
            with lock:
                fh.write(json.dumps({"theme": theme, "subtheme": sub,
                                     "groups": groups}, ensure_ascii=False) + "\n")
                fh.flush()

        run_pool(jobs, do, a.concurrency, "split")
        fh.close()

    # Build theme -> subtheme -> group -> [decision]
    raw = {}
    for l in open(path, encoding="utf-8"):
        if l.strip():
            r = json.loads(l)
            raw[(r["theme"], r["subtheme"])] = r["groups"]

    tree, n_groups = {}, 0
    for theme, sub_map in subs.items():
        tree[theme] = {}
        for sub, qs in sub_map.items():
            groups = raw.get((theme, sub))
            if not groups:
                tree[theme][sub] = {sub: sorted(qs)}
                n_groups += 1
                continue
            placed, seen = {}, set()
            for g in groups:
                keep = [q for q in g["questions"] if q not in seen]
                if len(keep) < MIN_GROUP and len(groups) > 1:
                    continue          # too small to name; falls to the remainder
                seen.update(keep)
                if keep:
                    placed[g["name"]] = sorted(keep)
            leftover = [q for q in qs if q not in seen]
            if leftover:
                placed.setdefault(sub, []).extend(sorted(leftover))
            tree[theme][sub] = placed
            n_groups += len(placed)

    placed_total = sum(len(v) for s in tree.values() for g in s.values()
                       for v in g.values())
    flat = sum(len(d) for d in tax.values())
    assert placed_total == flat, f"{placed_total} placed, {flat} in the taxonomy"
    (TAX / "groups.json").write_text(
        json.dumps(tree, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"groups {n_groups}, decisions placed {placed_total}")
    print(f"wrote {TAX / 'groups.json'}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("plan", cmd_plan), ("apply", cmd_apply),
                     ("split", cmd_split)):
        s = sub.add_parser(name)
        s.set_defaults(fn=fn)
        s.add_argument("--concurrency", type=int, default=24)
    args = ap.parse_args()
    args.fn(args)
