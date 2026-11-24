#!/usr/bin/env python3
"""Third screening — one clean context per paper, over the whole corpus.

Every work is one request carrying the brief and exactly one title and abstract.
No context ever sees a second paper, so no decision is made on a context filled by
earlier decisions. That is the defect this pass exists to remove; see
`search/abstract-screening-plan.md` §1.

    python3 search/abstract_screening.py plan
    python3 search/abstract_screening.py filter
    python3 search/abstract_screening.py calibrate --n 60      # gate, run first
    python3 search/abstract_screening.py run --concurrency 32
    python3 search/abstract_screening.py verify

Resumable by construction: a work with a validated row on disk is never sent
again, so an interrupted run resumes by re-running the same command. Nothing here
writes into the repository or touches the second screening's rows — the two passes
are compared, not merged.
"""

from __future__ import annotations

import argparse
import json
import os
import random
import re
import sys
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STORE = Path(os.environ.get("SURVEY_STORE", Path.home() / ".survey-store"))
# Both overridable so a second corpus can be screened by exactly this code, with
# the same brief and the same schema, into its own output directory. The
# anchor-gap pass sets SCREEN_MANIFEST=$STORE/anchor-gap/manifest.jsonl and
# SCREEN_OUT=$STORE/screening4; unset, they are the third screening's own paths.
MANIFEST = Path(os.environ.get("SCREEN_MANIFEST", STORE / "manifest.jsonl"))
OUT = Path(os.environ.get("SCREEN_OUT", STORE / "screening3"))
ROWS = OUT / "rows.jsonl"
QUARANTINE = OUT / "quarantine.jsonl"
FILTERED = OUT / "mechanical-filter.jsonl"

BASE = os.environ.get("SCREEN_BASE", "$LLM_ENDPOINT")
MODEL = os.environ.get("SCREEN_MODEL", "Qwen/Qwen3.8-27B-FP8")

BRIEF_PATH = ROOT / "search" / "third-screening-BRIEF.md"

# M-2: the non-research records left in the corpus, excluded by a title rule
# applied to every manifest record rather than by a list of identifiers; see
# plan §3. A title that announces its own document type as a white paper is not
# research writing. The rule reads each segment of the title -- the parts either
# side of " - ", ": " and a spaced en or em dash -- so it fires both on a leading
# "White paper - ..." and on "SOFIEL v19.0 - Whitepaper Tecnico: ...", while a
# title that merely mentions a white paper further into a segment is untouched.
WHITE_PAPER = re.compile(r"^\s*white\s?-?\s?paper\b", re.I)
TITLE_SEGMENT = re.compile(r" - |: |\s[\u2013\u2014]\s")
M2_REASON = "M-2 white paper: a title segment names the document type"


def is_white_paper_title(title: str) -> bool:
    """True when a segment of `title` opens by calling the work a white paper."""
    return any(WHITE_PAPER.match(seg) for seg in TITLE_SEGMENT.split(title or ""))

CATEGORIES = ["A1", "A2", "B", "C", "D", "E", "F", "G", "H"]
CONTEXTS = ["industry", "healthcare", "enterprise", "academia", "government",
            "education", "finance", "robotics-embodied", "software-engineering",
            "toy-benchmark", "simulation", "unstated"]
CONTROLS = ["cost-matched-baseline", "equal-budget-comparison",
            "head-to-head-same-instances", "repeated-runs", "human-agreement",
            "adaptive-attack", "ablation"]
ROUTES = ["R-1", "R-2", "R-3", "R-4", "R-5", "R-7", "R-8"]   # no R-6; retired

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["keep", "reject_route", "language_is_english", "context",
                 "context_detail", "mechanism", "experimental_setup", "results",
                 "takeaways", "has_evaluation", "controls", "base_models",
                 "categories", "evidence_role", "confidence", "notes"],
    "properties": {
        "keep": {"type": "boolean"},
        "reject_route": {"type": ["string", "null"], "enum": ROUTES + [None]},
        "language_is_english": {"type": "boolean"},
        "context": {"type": "string", "enum": CONTEXTS},
        "context_detail": {"type": ["string", "null"], "maxLength": 160},
        "mechanism": {"type": ["string", "null"], "maxLength": 400},
        "experimental_setup": {"type": ["string", "null"], "maxLength": 400},
        "results": {"type": ["string", "null"], "maxLength": 500},
        "takeaways": {"type": ["string", "null"], "maxLength": 300},
        "has_evaluation": {"type": "boolean"},
        "controls": {"type": "array", "maxItems": 7,
                     "items": {"type": "string", "enum": CONTROLS}},
        "base_models": {"type": "array", "maxItems": 12,
                        "items": {"type": "string", "maxLength": 60}},
        "categories": {"type": "array", "maxItems": 9,
                       "items": {"type": "string", "enum": CATEGORIES}},
        "evidence_role": {"type": "string", "enum": ["primary", "related-work"]},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "notes": {"type": ["string", "null"], "maxLength": 240},
    },
}


def load_brief() -> str:
    """The operative system message is the fenced block in the brief file.

    Kept in the markdown rather than in this script so the text a reviewer reads
    is the text the screener was given.
    """
    text = BRIEF_PATH.read_text(encoding="utf-8")
    blocks = re.findall(r"^```\n(.*?)^```", text, re.S | re.M)
    if not blocks:
        sys.exit(f"no fenced system message found in {BRIEF_PATH}")
    return blocks[0].strip()


def load_manifest() -> list[dict]:
    if not MANIFEST.exists():
        sys.exit(f"no manifest at {MANIFEST}")
    return [json.loads(l) for l in open(MANIFEST, encoding="utf-8") if l.strip()]


def mechanical_filter(records: list[dict] | None = None) -> dict[str, str]:
    """M-1 duplicates and M-2 white papers over `records`, as {id: reason}.

    `records` are the manifest records the filter runs on; by default the
    manifest this screener reads. Both routes are mechanical: M-1 comes from
    the duplicate groups, M-2 from the title of the record itself.
    """
    if records is None:
        records = load_manifest()
    out = {r["id"]: M2_REASON for r in records
           if is_white_paper_title(r.get("title") or r.get("display_name"))}
    groups = json.load(open(STORE / "duplicate-groups.json", encoding="utf-8"))
    for g in groups:
        for dup in g.get("duplicates", []):
            out.setdefault(dup, f"M-1 duplicate of {g['canonical']}")
    return out


def done_ids() -> set[str]:
    if not ROWS.exists():
        return set()
    ids = set()
    for line in open(ROWS, encoding="utf-8"):
        line = line.strip()
        if line:
            try:
                ids.add(json.loads(line)["id"])
            except (json.JSONDecodeError, KeyError):
                continue
    return ids


def validate(obj: dict) -> str | None:
    """Return an error string, or None when the row is well formed."""
    for field in SCHEMA["required"]:
        if field not in obj:
            return f"missing field {field}"
    if obj["keep"] and obj["reject_route"] is not None:
        return "kept row carries a reject_route"
    if not obj["keep"] and obj["reject_route"] not in ROUTES:
        return f"rejected row has bad route {obj['reject_route']!r}"
    if obj["reject_route"] == "R-8" and not obj.get("notes"):
        return "R-8 requires notes naming the mismatch"
    for c in obj["categories"]:
        if c not in CATEGORIES:
            return f"bad category {c}"
    for c in obj["controls"]:
        if c not in CONTROLS:
            return f"bad control {c}"
    if obj["context"] not in CONTEXTS:
        return f"bad context {obj['context']}"
    # A kept primary row must be placeable: the taxonomy is built from the
    # categories a primary work touches. A related-work row (a survey, review
    # or position piece kept for the related-work section) is not placed, so
    # it may legitimately touch no category.
    if obj["keep"] and obj["evidence_role"] == "primary" and not obj["categories"]:
        return "kept primary row names no category"
    return None


def call_model(rec: dict, brief: str, timeout: int = 600) -> dict:
    body = {
        "model": MODEL,
        # Qwen3 is a reasoning model with thinking ON by default, and its model
        # card is explicit: "DO NOT use greedy decoding, as it can lead to
        # performance degradation and endless repetitions." temperature 0 is
        # greedy decoding, so every earlier pass ran in the one configuration
        # the provider warns against. Thinking is switched off for extraction
        # and the non-thinking sampling parameters are sent in full rather than
        # left to the server's defaults.
        #   thinking mode:     Temperature 0.6, TopP 0.95, TopK 20, MinP 0
        #   non-thinking mode: Temperature 0.7, TopP 0.8,  TopK 20, MinP 0
        # Measured on a real map batch, non-thinking was faster and sharper: 5
        # specific decisions against 1 vague one. See pipeline/generation-config.md.
        "chat_template_kwargs": {"enable_thinking": False},
        "temperature": 0.7,
        "top_p": 0.8,
        "top_k": 20,
        "min_p": 0,
        # vLLM guided decoding does not enforce the schema's maxLength, so this
        # ceiling is what actually prevents a truncated, unparseable object. The
        # net rather than a binding limit: a well-formed row is ~350 tokens, so
        # this is ~8x headroom. It is NOT raised further because vLLM reserves
        # max_tokens per sequence when scheduling, so ceiling x concurrency must
        # stay inside the KV cache or the scheduler thrashes.
        "max_tokens": 3000,
        "messages": [
            {"role": "system", "content": brief},
            {"role": "user",
             "content": f"Title: {rec['title']}\n\nAbstract: {rec['abstract']}"},
        ],
        "response_format": {"type": "json_schema",
                            "json_schema": {"name": "screen", "schema": SCHEMA}},
    }
    req = urllib.request.Request(
        f"{BASE}/v1/chat/completions",
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    resp = json.loads(urllib.request.urlopen(req, timeout=timeout).read())
    return json.loads(resp["choices"][0]["message"]["content"])


def screen_many(recs: list[dict], brief: str, concurrency: int,
                sink, quarantine_sink) -> dict:
    """One request per record, `concurrency` in flight. Writes as results land."""
    lock = threading.Lock()
    idx = [0]
    stats = Counter()
    t0 = time.time()

    def worker():
        while True:
            with lock:
                if idx[0] >= len(recs):
                    return
                rec = recs[idx[0]]
                idx[0] += 1
            row, err = None, None
            for attempt in (1, 2):
                try:
                    obj = call_model(rec, brief)
                    err = validate(obj)
                    if err is None:
                        row = obj
                        break
                except Exception as e:                     # noqa: BLE001
                    err = f"{type(e).__name__}: {str(e)[:120]}"
                time.sleep(1.5 * attempt)
            with lock:
                if row is not None:
                    row["id"] = rec["id"]
                    sink.write(json.dumps(row, ensure_ascii=False) + "\n")
                    sink.flush()
                    stats["ok"] += 1
                    stats["reject" if not row["keep"] else "keep"] += 1
                else:
                    quarantine_sink.write(json.dumps(
                        {"id": rec["id"], "error": err}, ensure_ascii=False) + "\n")
                    quarantine_sink.flush()
                    stats["quarantined"] += 1
                n = stats["ok"] + stats["quarantined"]
                if n % 50 == 0 or n == len(recs):
                    rate = n / max(1e-9, time.time() - t0)
                    left = (len(recs) - n) / max(1e-9, rate)
                    print(f"  {n}/{len(recs)}  {rate*3600:.0f}/h  "
                          f"eta {left/60:.0f} min  "
                          f"keep {stats['keep']} reject {stats['reject']} "
                          f"quarantine {stats['quarantined']}", flush=True)

    threads = [threading.Thread(target=worker) for _ in range(concurrency)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    stats["wall_s"] = round(time.time() - t0)
    return stats


def cmd_plan(a):
    man = load_manifest()
    filt = mechanical_filter(man)
    done = done_ids()
    todo = [r for r in man if r["id"] not in filt and r["id"] not in done]
    print(f"manifest            {len(man)}")
    print(f"mechanically filtered {len(filt)}  "
          f"(M-1 duplicates {sum(1 for v in filt.values() if v.startswith('M-1'))}, "
          f"M-2 white papers {sum(1 for v in filt.values() if v.startswith('M-2'))})")
    print(f"already screened    {len(done)}")
    print(f"remaining           {len(todo)}")
    if todo:
        chars = sorted(len(r.get("abstract") or "") for r in todo)
        print(f"abstract chars: median {chars[len(chars)//2]}, "
              f"p95 {chars[int(.95*len(chars))]}, max {chars[-1]}")


def cmd_filter(a):
    OUT.mkdir(parents=True, exist_ok=True)
    filt = mechanical_filter()
    with open(FILTERED, "w", encoding="utf-8") as fh:
        for wid, reason in sorted(filt.items()):
            fh.write(json.dumps({"id": wid, "reason": reason}) + "\n")
    print(f"wrote {len(filt)} mechanical filter records to {FILTERED}")


def cmd_calibrate(a):
    """The §8 gate. A stratified sample, written where a human can read it."""
    OUT.mkdir(parents=True, exist_ok=True)
    brief = load_brief()
    man = load_manifest()
    filt = mechanical_filter(man)
    pool = [r for r in man if r["id"] not in filt]
    survey = re.compile(r"\b(survey|review|overview of|taxonomy|tutorial)\b", re.I)

    rng = random.Random(a.seed)
    surveys = [r for r in pool if survey.search(r["title"] or "")]
    rest = [r for r in pool if not survey.search(r["title"] or "")]
    n_surv = min(20, len(surveys), a.n // 3)
    sample = rng.sample(surveys, n_surv) + rng.sample(rest, a.n - n_surv)
    rng.shuffle(sample)

    path = OUT / f"calibration-{a.seed}.jsonl"
    print(f"calibration gate: {len(sample)} records "
          f"({n_surv} survey-titled, {len(sample)-n_surv} other)")
    with open(path, "w", encoding="utf-8") as sink, \
         open(OUT / f"calibration-{a.seed}.quarantine.jsonl", "w", encoding="utf-8") as q:
        stats = screen_many(sample, brief, a.concurrency, sink, q)

    rows = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    by_id = {r["id"]: r for r in rows}
    rejects = [r for r in rows if not r["keep"]]
    surv_ids = {r["id"] for r in sample if survey.search(r["title"] or "")}
    surv_rows = [by_id[i] for i in surv_ids if i in by_id]
    surv_rejected = [r for r in surv_rows if not r["keep"]]
    rw = sum(1 for r in surv_rows if r["keep"] and r["evidence_role"] == "related-work")

    print(f"\n  wall {stats['wall_s']}s   "
          f"{3600*stats['ok']/max(1,stats['wall_s']):.0f} records/h")
    print(f"  reject rate      {len(rejects)}/{len(rows)} "
          f"= {100*len(rejects)/max(1,len(rows)):.1f}%")
    print(f"  routes           {Counter(r['reject_route'] for r in rejects).most_common()}")
    print(f"  quarantined      {stats['quarantined']}")
    print(f"  surveys rejected {len(surv_rejected)}/{len(surv_rows)}   "
          f"(GATE FAILS IF NOT 0)")
    print(f"  surveys marked related-work {rw}/{sum(1 for r in surv_rows if r['keep'])}")
    # The controls field is what the survey's central question rests on, and it
    # is the field that failed silently before: a brief that named the seven
    # controls without defining them tagged 1 of 130 works whose abstracts
    # plainly reported beating a baseline. The gate now checks it directly.
    import re as _re
    cmp_pat = _re.compile(r"\b(outperform\w*|compared? (?:it |them )?(?:against|with|to)|"
                          r"baselines?|versus|vs\.)", _re.I)
    man_all = {m["id"]: m for m in load_manifest()}
    cmp_rows = [r for r in rows if r["keep"]
                and cmp_pat.search(man_all[r["id"]].get("abstract") or "")]
    h2h = sum(1 for r in cmp_rows if "head-to-head-same-instances" in r["controls"])
    nocontrol = sum(1 for r in cmp_rows if not r["controls"])
    ctl_counts = Counter(c for r in rows if r["keep"] for c in r["controls"])
    print(f"\n  -- controls --")
    print(f"  abstracts with comparison language: {len(cmp_rows)}")
    print(f"    of those tagged head-to-head:     {h2h}"
          f" ({100*h2h/max(1,len(cmp_rows)):.0f}%)  GATE FAILS IF UNDER 40%")
    print(f"    of those tagged no control:       {nocontrol}"
          f" ({100*nocontrol/max(1,len(cmp_rows)):.0f}%)")
    print(f"  control counts: {ctl_counts.most_common()}")
    if cmp_rows and 100 * h2h / len(cmp_rows) < 40:
        print("  FAILED: works that report beating a baseline are not being tagged "
              "head-to-head. The brief's control definitions are not landing.")

    print(f"  mean categories per kept row "
          f"{sum(len(r['categories']) for r in rows if r['keep'])/max(1,sum(1 for r in rows if r['keep'])):.1f}")
    print(f"\n  written to {path}")
    print("  GATE: a human reads this file before `run`. Surveys rejected must be 0.")
    if surv_rejected:
        print("  FAILED: " + ", ".join(f"{r['id']}={r['reject_route']}" for r in surv_rejected))


def cmd_run(a):
    OUT.mkdir(parents=True, exist_ok=True)
    brief = load_brief()
    man = load_manifest()
    filt = mechanical_filter(man)
    done = done_ids()
    todo = [r for r in man if r["id"] not in filt and r["id"] not in done]
    if a.limit:
        todo = todo[:a.limit]
    if not todo:
        print("nothing to do")
        return
    print(f"screening {len(todo)} records at concurrency {a.concurrency}")
    with open(ROWS, "a", encoding="utf-8") as sink, \
         open(QUARANTINE, "a", encoding="utf-8") as q:
        stats = screen_many(todo, brief, a.concurrency, sink, q)
    print(f"\ndone in {stats['wall_s']}s: {dict(stats)}")


def cmd_verify(a):
    man = load_manifest()
    filt = mechanical_filter(man)
    rows = [json.loads(l) for l in open(ROWS, encoding="utf-8")] if ROWS.exists() else []
    quar = [json.loads(l) for l in open(QUARANTINE, encoding="utf-8")] if QUARANTINE.exists() else []
    by_id = {r["id"] for r in rows}
    expected = {r["id"] for r in man} - set(filt)

    print(f"manifest {len(man)}, mechanically filtered {len(filt)}, "
          f"expected rows {len(expected)}")
    print(f"rows {len(rows)} ({len(by_id)} distinct), quarantined {len(quar)}")
    missing = expected - by_id - {q['id'] for q in quar}
    extra = by_id - expected
    dupes = len(rows) - len(by_id)
    print(f"missing {len(missing)}, unexpected {len(extra)}, duplicate rows {dupes}")

    bad = [(r["id"], validate(r)) for r in rows if validate(r)]
    print(f"schema failures {len(bad)}")
    for i, e in bad[:5]:
        print(f"  {i}: {e}")

    kept = [r for r in rows if r["keep"]]
    if kept:
        print(f"\nkeep {len(kept)}, reject {len(rows)-len(kept)} "
              f"= {100*(len(rows)-len(kept))/len(rows):.1f}%")
        print(f"routes {Counter(r['reject_route'] for r in rows if not r['keep']).most_common()}")
        cats = Counter(c for r in kept for c in r["categories"])
        print(f"categories {cats.most_common()}")
        ctrl = Counter(c for r in kept for c in r["controls"])
        print(f"controls {ctrl.most_common()}")
        print(f"no base model {sum(1 for r in kept if not r['base_models'])}"
              f"/{len(kept)}")
        print(f"has_evaluation {sum(1 for r in kept if r['has_evaluation'])}/{len(kept)}")
        print(f"related-work {sum(1 for r in kept if r['evidence_role']=='related-work')}")

    if missing or extra or dupes or bad:
        sys.exit(1)
    print("\nverify ok")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan").set_defaults(fn=cmd_plan)
    sub.add_parser("filter").set_defaults(fn=cmd_filter)
    c = sub.add_parser("calibrate"); c.set_defaults(fn=cmd_calibrate)
    c.add_argument("--n", type=int, default=60)
    c.add_argument("--seed", type=int, default=1)
    c.add_argument("--concurrency", type=int, default=32)
    r = sub.add_parser("run"); r.set_defaults(fn=cmd_run)
    r.add_argument("--concurrency", type=int, default=32)
    r.add_argument("--limit", type=int, default=0)
    sub.add_parser("verify").set_defaults(fn=cmd_verify)
    args = ap.parse_args()
    args.fn(args)
