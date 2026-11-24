#!/usr/bin/env python3
"""Test whether a large decision is one decision or several.

Six of the induced decisions hold 27.3% of all work-attributions between them,
and each reads as its theme's question restated -- "How is the agent's memory
structured and bounded as history grows?" carries 933 works. A count like that
admits two readings, and no count can separate them. Either the field has
converged on one question and answers it nine hundred ways, which is a finding
about a crowded area; or several different questions were lumped under one
wording, in which case the 933 is an artefact of phrasing and every statement
derived from it is about nothing.

The test is not the work count -- a genuine decision can be popular. It is
whether the options are alternatives to each other, so taking one argues against
taking another, or whether they answer different questions, so one work can hold
several without contradicting itself. "Retain full history in context" and
"knowledge graphs for structured memory" are not rival answers: they answer what
is stored and how it is represented.

So the options do the deciding. `propose` asks what question each option answers
and lets the candidate sub-questions fall out of the answers; `verdict` asks
whether those candidates are genuinely different questions or one question
described at several levels of detail; `apply` rewrites only the decisions whose
verdict was to split.

A KEEP verdict is a result, not a failure. If the options under a 933-work
decision really are nine hundred ways of doing one thing, that is the more
interesting finding and it is what gets reported.

    /tmp/embvenv/bin/python search/split_umbrella.py propose --concurrency 8
    python3 search/split_umbrella.py verdict
    python3 search/split_umbrella.py apply
    python3 search/split_umbrella.py report
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
import threading
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from cluster_semantic import call, run_pool, EMB_MODEL          # noqa: E402

STORE = Path(os.environ.get("SURVEY_STORE", Path.home() / ".survey-store"))
TAX = STORE / os.environ.get("CLUSTER_TAXONOMY", "taxonomy5")

# A decision holding at least this share of all work-attributions is tested.
TEST_SHARE = 0.02
# Options per proposal request. Small enough that the model reads each one.
BATCH = 60
# A candidate sub-question needs this many options to stand on its own.
MIN_OPTIONS = 5

PROPOSE_BRIEF = """You are examining the answers that papers gave to one
question in a survey of LLM-agent engineering decisions.

The question was phrased broadly, so these answers may not all answer the SAME
question. Your job is to find out which question each answer actually answers.

Read the answers. Group them by the question they answer. For each group give:
- `name`: that question, phrased as a question a builder has to answer. Be
  specific -- "What is stored in memory?" not "Memory questions".
- `questions`: every answer belonging to it, copied EXACTLY as given.

Two answers belong to the same group when they are ALTERNATIVES: a system
adopting one is thereby not adopting the other. They belong to different groups
when a single system could sensibly adopt both, because they answer different
questions.

Every answer goes in exactly one group. Do not invent answers, and do not change
their wording. If all the answers really are alternatives to each other, return
one group holding all of them -- that is a legitimate result."""

MERGE_BRIEF = """You are consolidating candidate questions proposed for one
broad question in a survey of LLM-agent engineering decisions.

Different batches of answers were read independently, so the same question may
have been proposed under several wordings ("What is stored?" / "What goes into
memory?"). Merge those.

Return the final list. Each entry has:
- `name`: the clearest phrasing of that question, as a question.
- `questions`: every proposed wording that maps onto it, copied EXACTLY.

Merge only wordings of the SAME question. Two questions that are merely related
are not the same question: "What is stored in memory?" and "How is memory
retrieved?" both concern memory and remain different questions."""

VERDICT_BRIEF = """You are deciding whether one broad question in a survey of
LLM-agent engineering decisions is a single engineering decision, or several
decisions that ended up sharing a wording.

You are given the original question and the candidate sub-questions that its
answers fell into, each with how many answers and how many papers it holds.

Answer with:
- `verdict`: "split" if these are genuinely different decisions a builder makes
  separately; "keep" if they are one decision described at different levels of
  detail, or facets of a single choice.
- `reason`: one or two sentences, naming the specific sub-questions that decided
  it.
- `parts`: when the verdict is "split", the sub-questions to keep, copied
  EXACTLY as given. Merge or drop any that are not real decisions on their own.

Choose "split" when a system could answer these sub-questions independently of
each other -- answering one leaves the others open. Choose "keep" when answering
one effectively answers the rest, or when the sub-questions are the same choice
seen from different angles.

"keep" is a real answer and is sometimes the right one: a popular decision with
many rival answers is a finding, not a defect. Do not split a question merely
because it holds many answers."""

GROUP_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["groups"],
    "properties": {"groups": {"type": "array", "items": {
        "type": "object", "additionalProperties": False,
        "required": ["name", "questions"],
        "properties": {"name": {"type": "string"},
                       "questions": {"type": "array",
                                     "items": {"type": "string"}}}}}}}

VERDICT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["verdict", "reason", "parts"],
    "properties": {"verdict": {"type": "string", "enum": ["split", "keep"]},
                   "reason": {"type": "string"},
                   "parts": {"type": "array", "items": {"type": "string"}}}}


def load_tax() -> dict:
    return json.loads((TAX / "taxonomy.json").read_text(encoding="utf-8"))


_COUNT = re.compile(r"\s*\(\d+\s+(?:papers?|answers?)\)\s*$")


def resolve(returned: str, allowed: dict) -> str | None:
    """Map a string the model returned back to the option it names.

    Options are shown with their paper count on the same line, and the model
    often copies the whole line back. Matching the raw string then rejects a
    correct group and silently empties the batch. So the count suffix is
    stripped, and the comparison ignores case and surrounding space; anything
    that still does not name a supplied option is dropped, which is what keeps
    attribution mechanical.
    """
    for cand in (returned, _COUNT.sub("", returned)):
        key = cand.strip().casefold()
        if key in allowed:
            return allowed[key]
    return None


def works_of(opts: dict) -> set:
    return {i for v in opts.values() for i in v}


def candidates(tax: dict) -> list:
    """Every decision at or above the tested share of total attributions."""
    total = sum(len(works_of(o)) for ds in tax.values() for o in ds.values())
    out = []
    for theme, decs in tax.items():
        for dec, opts in decs.items():
            n = len(works_of(opts))
            if n >= TEST_SHARE * total:
                out.append({"theme": theme, "decision": dec, "works": n,
                            "options": len(opts), "share": n / total})
    out.sort(key=lambda r: -r["works"])
    return out


def cooccurrence(opts: dict) -> float:
    """Share of a decision's works holding more than one of its options.

    Weak evidence of unity when low, because most works contribute a single
    extraction and so cannot co-occur at all; strong evidence of conflation when
    high, because a work holding two options is answering two questions.
    """
    c = Counter()
    for ids in opts.values():
        for i in set(ids):
            c[i] += 1
    return sum(1 for v in c.values() if v > 1) / len(c) if c else 0.0


def cmd_stats(a):
    tax = load_tax()
    print(f"{'works':>6} {'opts':>6} {'1-work':>7} {'co-occ':>7}  decision")
    for r in candidates(tax):
        opts = tax[r["theme"]][r["decision"]]
        singles = sum(1 for v in opts.values() if len(set(v)) == 1)
        print(f"{r['works']:6} {r['options']:6} {singles:7} "
              f"{cooccurrence(opts):6.1%}  {r['decision'][:60]}")
    print()
    print("co-occurrence baseline over decisions holding 20-60 works:")
    vals = sorted(cooccurrence(o) for ds in tax.values() for o in ds.values()
                  if 20 <= len(works_of(o)) <= 60)
    if vals:
        print(f"  median {vals[len(vals) // 2]:.1%} over {len(vals)} decisions")


def cmd_propose(a):
    from sentence_transformers import SentenceTransformer
    from cluster_semantic import _neighbour_order

    tax = load_tax()
    cands = candidates(tax)
    print(f"{len(cands)} decisions at or above {TEST_SHARE:.0%} of total mass",
          flush=True)

    path = TAX / "split-proposals.jsonl"
    done = set()
    if path.exists():
        for l in open(path, encoding="utf-8"):
            if l.strip():
                r = json.loads(l)
                done.add((r["decision"], r["batch"]))

    emb = SentenceTransformer(EMB_MODEL)
    jobs = []
    for r in cands:
        opts = tax[r["theme"]][r["decision"]]
        # Order by embedding so near-identical answers share a request, then cut
        # into batches. The ordering only decides what is read together; the
        # grouping is the model's.
        names = list(opts)
        e = emb.encode(names, normalize_embeddings=True, show_progress_bar=False)
        ordered = [names[i] for i in _neighbour_order(e)]
        for b, i in enumerate(range(0, len(ordered), BATCH)):
            if (r["decision"], b) not in done:
                jobs.append((r, b, ordered[i:i + BATCH]))
    print(f"{len(jobs)} proposal batches to run", flush=True)
    if not jobs:
        return

    fh = open(path, "a", encoding="utf-8")
    lock = threading.Lock()

    def do(item):
        r, b, chunk = item
        opts = tax[r["theme"]][r["decision"]]
        body = "\n".join(f"- {o}  ({len(set(opts[o]))} papers)" for o in chunk)
        user = (f"QUESTION AS EXTRACTED: {r['decision']}\n"
                f"AREA: {r['theme']}\n\nANSWERS PAPERS GAVE:\n{body}")
        obj = call(PROPOSE_BRIEF, user, GROUP_SCHEMA, max_tokens=6000)
        allowed = {o.strip().casefold(): o for o in chunk}
        groups = []
        for g in obj.get("groups", []):
            picked = [p for p in (resolve(q, allowed)
                                  for q in g.get("questions", [])) if p]
            if picked and g.get("name"):
                groups.append({"name": g["name"].strip(), "options": picked})
        with lock:
            fh.write(json.dumps({"decision": r["decision"], "theme": r["theme"],
                                 "batch": b, "groups": groups},
                                ensure_ascii=False) + "\n")
            fh.flush()

    run_pool(jobs, do, a.concurrency, "propose")
    fh.close()
    print(f"wrote {path}")


def cmd_verdict(a):
    """Consolidate each decision's candidates, then judge split or keep."""
    tax = load_tax()
    raw = {}
    for l in open(TAX / "split-proposals.jsonl", encoding="utf-8"):
        if l.strip():
            r = json.loads(l)
            raw.setdefault(r["decision"], []).append(r)

    # One verdict per decision, appended as it is decided: each costs a merge
    # and a judgement over hundreds of options, so a run that stops partway
    # must not throw away the decisions it already settled.
    path = TAX / "split-verdicts.jsonl"
    out = []
    done = set()
    if path.exists():
        for l in open(path, encoding="utf-8"):
            if l.strip():
                rec = json.loads(l)
                out.append(rec)
                done.add(rec["decision"])
    fh = open(path, "a", encoding="utf-8")
    for r in candidates(tax):
        dec, theme = r["decision"], r["theme"]
        if dec in done:
            continue
        if dec not in raw:
            print(f"no proposals for {dec[:50]}")
            continue
        opts = tax[theme][dec]

        # Candidate names from every batch, each carrying its options.
        by_name = {}
        for rec in raw[dec]:
            for g in rec["groups"]:
                by_name.setdefault(g["name"], []).extend(g["options"])
        names = sorted(by_name)

        if not names:
            print(f"  no usable groups: {dec[:50]}")
            continue

        # Batches named their groups independently; merge the wordings.
        if len(names) > 1:
            obj = call(MERGE_BRIEF,
                       f"BROAD QUESTION: {dec}\n\nPROPOSED QUESTIONS:\n"
                       + "\n".join(f"- {n}  ({len(set(by_name[n]))} answers)"
                                   for n in names),
                       GROUP_SCHEMA, max_tokens=6000)
            allowed = {n.strip().casefold(): n for n in names}
            merged, seen = {}, set()
            for g in obj.get("groups", []):
                picked = [p for p in (resolve(q, allowed)
                                      for q in g.get("questions", []))
                          if p and p not in seen]
                if picked and g.get("name"):
                    seen.update(picked)
                    merged[g["name"].strip()] = [o for n in picked
                                                 for o in by_name[n]]
            for n in names:                     # anything the merge dropped
                if n not in seen:
                    merged.setdefault(n, []).extend(by_name[n])
        else:
            merged = {names[0]: by_name[names[0]]}

        # An option can only be claimed once; ties go to the larger group.
        order = sorted(merged, key=lambda n: -len(set(merged[n])))
        claimed, parts = set(), {}
        for n in order:
            keep = [o for o in dict.fromkeys(merged[n])
                    if o in opts and o not in claimed]
            if keep:
                claimed.update(keep)
                parts[n] = keep
        leftover = [o for o in opts if o not in claimed]

        summary = "\n".join(
            f"- {n}  ({len(parts[n])} answers, "
            f"{len({i for o in parts[n] for i in opts[o]})} papers)"
            for n in sorted(parts, key=lambda x: -len(parts[x])))
        v = call(VERDICT_BRIEF,
                 f"BROAD QUESTION: {dec}\nAREA: {theme}\n"
                 f"{r['works']} papers, {r['options']} distinct answers\n\n"
                 f"CANDIDATE SUB-QUESTIONS:\n{summary}",
                 VERDICT_SCHEMA, max_tokens=2000)

        kept = [p for p in (resolve(q, {n.strip().casefold(): n for n in parts})
                            for q in v.get("parts", [])) if p]
        rec = {"theme": theme, "decision": dec, "works": r["works"],
               "options": r["options"], "share": r["share"],
               "cooccurrence": cooccurrence(opts),
               "verdict": v.get("verdict"), "reason": v.get("reason", ""),
               "candidates": {n: parts[n] for n in parts},
               "accepted": kept, "leftover": leftover}
        out.append(rec)
        fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
        fh.flush()
        print(f"{v.get('verdict','?'):>5}  {len(parts):3} candidates  "
              f"{r['works']:4}w  {dec[:52]}", flush=True)

    fh.close()
    (TAX / "split-verdicts.json").write_text(
        json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"\nwrote {TAX / 'split-verdicts.json'}")


def cmd_apply(a):
    """Rewrite the taxonomy for split verdicts only.

    Every option of a split decision lands in exactly one part, so the works
    under the parts union to the works under the original by construction --
    asserted here rather than assumed. Parts too small to stand alone, and any
    option no part claimed, stay together under the original question, which
    keeps its wording and its evidence.
    """
    tax = load_tax()
    verdicts = json.loads((TAX / "split-verdicts.json").read_text(encoding="utf-8"))
    subs = json.loads((TAX / "subthemes.json").read_text(encoding="utf-8"))
    groups_path = TAX / "groups.json"
    groups = (json.loads(groups_path.read_text(encoding="utf-8"))
              if groups_path.exists() else {})

    changed = []
    for v in verdicts:
        if v["verdict"] != "split":
            continue
        theme, dec = v["theme"], v["decision"]
        opts = tax[theme][dec]
        before = works_of(opts)

        new, residual = {}, []
        for name in v["accepted"]:
            picked = [o for o in v["candidates"][name] if o in opts]
            if len(picked) >= MIN_OPTIONS:
                new[name] = {o: opts[o] for o in picked}
            else:
                residual.extend(picked)
        placed = {o for m in new.values() for o in m}
        residual += [o for o in opts if o not in placed]
        if len(new) < 2:
            print(f"  not split after filtering: {dec[:50]}")
            continue
        if residual:
            new[dec] = {o: opts[o] for o in residual}

        after = {i for m in new.values() for i in works_of(m)}
        assert after == before, f"{dec}: {len(before)} works before, {len(after)} after"
        assert sum(len(m) for m in new.values()) == len(opts), "options lost"

        del tax[theme][dec]
        for name, m in new.items():
            tax[theme][name] = m

        # The parts take the umbrella's place wherever it was filed.
        for sub, qs in subs.get(theme, {}).items():
            if dec in qs:
                subs[theme][sub] = [q for q in qs if q != dec] + list(new)
        for sub, gs in groups.get(theme, {}).items():
            for g, qs in gs.items():
                if dec in qs:
                    groups[theme][sub][g] = [q for q in qs if q != dec] + list(new)
        changed.append((dec, len(new), len(before)))

    (TAX / "taxonomy.json").write_text(
        json.dumps(tax, indent=1, ensure_ascii=False), encoding="utf-8")
    (TAX / "subthemes.json").write_text(
        json.dumps(subs, indent=1, ensure_ascii=False), encoding="utf-8")
    if groups:
        groups_path.write_text(json.dumps(groups, indent=1, ensure_ascii=False),
                               encoding="utf-8")

    total = sum(len(d) for d in tax.values())
    print(f"split {len(changed)} decisions:")
    for dec, n, w in changed:
        print(f"  {w:4}w into {n:2} parts — {dec[:56]}")
    print(f"decisions now: {total}")


def cmd_report(a):
    tax = load_tax()
    verdicts = json.loads((TAX / "split-verdicts.json").read_text(encoding="utf-8"))
    lines = ["# Granularity test — is a large decision one decision or several?",
             "",
             "Every decision holding at least "
             f"{TEST_SHARE:.0%} of all work-attributions is tested. The test is "
             "not the work count: a genuine decision can be popular. It is "
             "whether the options are alternatives to each other, so taking one "
             "argues against taking another, or whether they answer different "
             "questions, so one work can hold several without contradiction.",
             "",
             "Co-occurrence is the share of a decision's works holding more than "
             "one of its options. It is weak evidence of unity when low, because "
             "most works contribute one extraction and so cannot co-occur, and "
             "strong evidence of conflation when high. It is recorded as input "
             "to the judgement, not as the judgement.",
             ""]
    for v in sorted(verdicts, key=lambda r: -r["works"]):
        lines += [f"## {v['decision']}", "",
                  f"*{v['theme']} — {v['works']} works, {v['options']} options, "
                  f"{v['share']:.1%} of all attributions, "
                  f"co-occurrence {v['cooccurrence']:.1%}*", "",
                  f"**Verdict: {v['verdict']}.** {v['reason']}", ""]
        if v["verdict"] == "split":
            for n in v["accepted"]:
                w = len({i for o in v["candidates"].get(n, [])
                         for i in tax.get(v["theme"], {}).get(n, {}).get(o, [])})
                lines.append(f"- **{n}** — {len(v['candidates'].get(n, []))} options")
            lines.append("")
    (TAX / "granularity-report.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"wrote {TAX / 'granularity-report.md'}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("stats", cmd_stats), ("propose", cmd_propose),
                     ("verdict", cmd_verdict), ("apply", cmd_apply),
                     ("report", cmd_report)):
        s = sub.add_parser(name)
        s.set_defaults(fn=fn)
        s.add_argument("--concurrency", type=int, default=8)
    args = ap.parse_args()
    args.fn(args)
