#!/usr/bin/env python3
"""Stage 7 — decision synthesis, the reduce, one record per taxonomy node.

The unit is a taxonomy node: a canonical decision from stage 6 together with
every option row induced for it and the work ids taking each option. This is
not the same unit as the retired category synthesis stage, which reduced over the nine
a-priori categories; that script answers "what does the literature say about
multi-agent coordination", and this one answers "what must a builder decide
here, and what happens if they decide each way".

Two levels. A node whose evidence fits one request is reduced directly. A node
with more works than one context can hold without the model ceasing to
discriminate between them is reduced in sub-batches first, and those partial
syntheses are then reduced together. Level two sees summaries, never raw
abstracts, so no request ever carries several hundred papers.

Nothing here caps what a node may contain: the schema has no maximum number of
options, open questions or anything else, and the batch size decides only how
many works share a request.

Usage:
    SURVEY_STORE=$SURVEY_STORE SCREEN_BASE=$LLM_ENDPOINT \
        python3 -u search/synthesize_nodes.py run --concurrency 83
    python3 search/synthesize_nodes.py report
"""
from __future__ import annotations

import argparse
import json
import os
import threading
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

STORE = Path(os.environ.get("SURVEY_STORE", Path.home() / ".survey-store"))
TAX = STORE / os.environ.get("NODE_TAXONOMY", "taxonomy5") / "taxonomy.json"
ROWS = STORE / os.environ.get("NODE_SCREENING", "screening5") / "rows.jsonl"
OUT = STORE / os.environ.get("NODE_OUT", "synthesis-nodes5")
SURVIVORS = os.environ.get("DEDUP_SURVIVORS", str(STORE / "dedup5" / "survivors.json"))
BASE = os.environ.get("SCREEN_BASE", "$LLM_ENDPOINT")
MODEL = os.environ.get("SCREEN_MODEL", "Qwen/Qwen3.8-27B-FP8")

# Works per level-one request. 25 made the prompt 5,300-5,800 tokens; with a
# 10,000-token answer that is 15,300-15,800 against a 16,384 max_model_len, and
# the requests whose prompt ran long were rejected outright with HTTP 400.
# Fifteen keeps prompt plus answer near 9,500 with room to spare.
SUB_BATCH = 15
# Nine fields over 15 works, each row carrying its ids, fits in 6,000 tokens.
# The ceiling exists to bound the request, not to shape the answer: a node that
# does not fit is split into more requests, never trimmed.
MAX_TOKENS = 6000
# Below this many works a node cannot support a claim about what the field
# converges on; it is still recorded, with its status derived as "thin".
MIN_WORKS = 3

FIELDS = ["option", "pros_cons", "convergence", "divergence", "open_questions",
          "low_hanging", "hard_vs_easy", "measured_vs_asserted"]

SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["rows"],
    "properties": {
        "rows": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["field", "text", "work_ids"],
                "properties": {
                    "field": {"type": "string", "enum": FIELDS},
                    "text": {"type": "string"},
                    "work_ids": {"type": "string"},
                },
            },
        },
    },
}

BRIEF = """You are synthesising what a body of research says about ONE
engineering decision that a builder of LLM-agent systems must make.

You get the decision, and the works that address it: each with its id, the
mechanism it proposes, its takeaway and its reported results.

Return flat rows. Every row has a `field`, a `text`, and `work_ids`, the
comma-separated ids of the works that support that row. Use the exact ids given.
Never invent an id. A row you cannot attribute to at least one given id must not
be returned.

Fields:
- `option`: one concrete way of answering the decision, as the works take it.
  One row per distinct option.
- `pros_cons`: an advantage or a cost of one option, AS THE WORKS STATE IT.
  Name the option it belongs to. Do not supply your own engineering judgement.
- `convergence`: something these works agree on.
- `divergence`: something they genuinely conflict about. Name both sides and put
  the ids of both sides in work_ids. This is the most valuable row type; do not
  soften a conflict into agreement.
- `open_questions`: a question this decision raises that NO work here answers.
- `low_hanging`: work that looks cheap and is not done. Say why it looks cheap.
- `hard_vs_easy`: something the works report as difficult, or as easy.
- `measured_vs_asserted`: for one option, whether it is `measured with a
  control`, `measured without a control`, or `asserted`. Begin the text with the
  option, then which of the three it is. Judge by whether the work reports a
  comparison against a baseline, a number without a baseline, or no evidence.

Report every option you can see. Do not aim for a particular number of rows and
do not stop early."""

# Merge level. The model never handles work ids here: each input row carries a
# tag such as p3r7 (partial 3, row 7) and a merged row cites the tags it was
# built from. The ids are unioned in code from the cited rows. Two reasons. The
# answer then scales with the number of distinct positions (tens) instead of
# the number of works (hundreds): a 680-work node cited its ids ~4.8 times over
# nine fields, ~10,600 tokens of ids alone, and could never fit any answer
# budget. And an id at merge level can no longer be invented or dropped by the
# model at all — attribution stays exactly what level one established.
MERGE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["rows"],
    "properties": {
        "rows": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["field", "text", "sources"],
                "properties": {
                    "field": {"type": "string", "enum": FIELDS},
                    "text": {"type": "string"},
                    "sources": {"type": "string"},
                },
            },
        },
    },
}

MERGE_BRIEF = """You are merging several partial syntheses of ONE engineering
decision that a builder of LLM-agent systems must make.

Each partial synthesis came from a different batch of works on the same
decision. All rows given to you belong to ONE field, named at the top. Every
input row has a tag like `p3r7` (partial 3, row 7) and a text. Merge them into
one list of flat rows: `field` (the same field), `text`, `sources`.

`sources` is the comma-separated list of input tags the merged row is built
from. Use the exact tags given and never invent one. A row with no source tag
must not be returned. The works behind each tag are attached afterwards from
the tags you cite, so cite every input row a merged row draws on.

- Merge rows that say the same thing in different words into one row citing all
  their tags.
- Keep rows that say different things separate.
- A conflict named in any partial synthesis must survive the merge. Do not
  resolve a disagreement by dropping one side.
- Report every distinct option. Do not aim for a particular number of rows."""

# Prompt tokens a merge request may hold, counting row text at ~4 characters
# a token. The answer runs to 0.75-1.0x the input text plus JSON overhead —
# the first four merged nodes came back at 0.73, 0.77, 0.97 and 0.98 — so the
# input is held to 4,000 for the answer to fit MAX_TOKENS without a retry.
MERGE_PROMPT_BUDGET = 4000


def call(brief: str, user: str, schema: dict, max_tokens: int = MAX_TOKENS,
         timeout: int = 5400, attempts: int = 3) -> dict:
    body = {"model": MODEL,
            # Non-thinking at Qwen's recommended sampling parameters, the same
            # configuration as every other stage; see pipeline/generation-config.md.
            "chat_template_kwargs": {"enable_thinking": False},
            "temperature": 0.7, "top_p": 0.8, "top_k": 20, "min_p": 0,
            "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": brief},
                         {"role": "user", "content": user}],
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": "synth", "schema": schema}}}
    req = urllib.request.Request(f"{BASE}/v1/chat/completions",
                                 data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    last = None
    for attempt in range(attempts):
        try:
            r = json.loads(urllib.request.urlopen(req, timeout=timeout).read())
            choice = r["choices"][0]
            # A length stop means the ceiling decided the size of the answer,
            # which is the defect this stage exists to avoid. Refuse it; the
            # caller splits instead.
            if choice.get("finish_reason") == "length":
                raise ValueError(f"truncated at max_tokens={max_tokens}")
            return json.loads(choice["message"]["content"])
        except ValueError:
            raise
        except urllib.error.HTTPError as e:
            # 400 is the server rejecting this request as malformed or too long
            # for max_model_len. It is deterministic, so retrying spends three
            # slots to get the same answer. Surface the body: it says which.
            if e.code == 400:
                raise ValueError(f"rejected: {e.read().decode()[:200]}")
            last = e
            if attempt < attempts - 1:
                time.sleep(5 * (attempt + 1))
        except Exception as e:                                  # noqa: BLE001
            last = e
            if attempt < attempts - 1:
                time.sleep(5 * (attempt + 1))
    raise last


def load_evidence() -> dict[str, dict]:
    """Screened rows keyed by work id, restricted to the stage 5 survivors."""
    rows = [json.loads(l) for l in open(ROWS, encoding="utf-8") if l.strip()]
    sv = Path(SURVIVORS)
    if not sv.exists():
        raise SystemExit(
            f"stage 5 survivors not found at {sv}. Run "
            f"`python3 search/dedup_corpus.py --write` first.")
    survivors = set(json.loads(sv.read_text()))
    kept = {r["id"]: r for r in rows if r["keep"] and r["id"] in survivors}
    print(f"evidence: {len(kept)} kept rows within {len(survivors)} distinct works")
    return kept


def load_nodes() -> list[dict]:
    """Every taxonomy node, largest first, with its options and work ids."""
    tax = json.loads(TAX.read_text(encoding="utf-8"))
    nodes = []
    for theme, decisions in tax.items():
        for decision, options in decisions.items():
            works = set()
            for ids in options.values():
                works.update(ids)
            nodes.append({"theme": theme, "decision": decision,
                          "options": {o: list(i) for o, i in options.items()},
                          "works": sorted(works)})
    nodes.sort(key=lambda n: -len(n["works"]))
    return nodes


def render(r: dict) -> str:
    parts = [f"[{r['id']}]"]
    if r.get("mechanism"):
        parts.append(f"mechanism: {r['mechanism']}")
    if r.get("takeaways"):
        parts.append(f"takeaway: {r['takeaways']}")
    if r.get("results"):
        parts.append(f"result: {str(r['results'])[:240]}")
    return " | ".join(parts)


def clean_rows(obj: dict, ids: set) -> tuple[list, int]:
    """Keep rows whose citations are inside the ids supplied to this request."""
    out, dropped = [], 0
    for row in obj.get("rows", []):
        cited = [w.strip() for w in row.get("work_ids", "").split(",") if w.strip()]
        good = [w for w in cited if w in ids]
        dropped += len(cited) - len(good)
        text = row.get("text", "").strip()
        if good and text and row.get("field") in FIELDS:
            out.append({"field": row["field"], "text": text, "work_ids": good})
    return out, dropped


def status_of(node: dict, rows: list) -> tuple[str, dict]:
    """Settled / contested / thin, by a stated rule over the extracted positions.

    The rule runs over the OPTIONS THE REDUCE MERGED, not over the raw option
    strings induced in stage 6. Those are unclustered phrasings — one node holds
    415 works across 332 wordings — so a share computed over them makes every
    large node look unsettled, which would be an artifact of the wording and not
    a fact about the field. The reduce merges wordings that say the same thing,
    and the share is computed over what it returned:

      thin       — fewer than MIN_WORKS works address the decision at all.
      settled    — the most common option holds at least half of the works.
      contested  — the two most common options each hold at least a quarter.
      open       — neither: the works spread across many options with no
                   dominant one, so the field agrees on no answer.
    """
    n = len(node["works"])
    share = Counter()
    for r in rows:
        if r["field"] == "option":
            share[r["text"]] = len(set(r["work_ids"]))
    top = [c for _, c in share.most_common(2)]
    frac1 = top[0] / n if n and top else 0.0
    frac2 = top[1] / n if n and len(top) > 1 else 0.0
    stat = ("thin" if n < MIN_WORKS else
            "settled" if frac1 >= 0.5 else
            "contested" if frac1 >= 0.25 and frac2 >= 0.25 else
            "open")
    return stat, {"works": n, "merged_options": len(share),
                  "raw_options": len(node["options"]),
                  "top_option_share": round(frac1, 3),
                  "second_option_share": round(frac2, 3)}


def node_head(node: dict) -> str:
    return (f"DECISION: {node['decision']}\nAREA: {node['theme']}\n"
            f"OPTIONS INDUCED FROM THESE WORKS:\n"
            + "\n".join(f"- {o}" for o in list(node["options"])[:25]))


def level_one(node: dict, chunk: list, ev: dict, stats: dict) -> list:
    """One level-one request: 15 abstracts, in a context holding only them.

    A request the server refuses as too long, or one that truncates, is never
    recorded: the chunk is halved and each half asked separately, so the number
    of works sharing a request shrinks until the answer fits. What the model may
    say about those works never shrinks — a ceiling that trimmed options would
    decide the result.
    """
    ids = set(chunk)
    user = (node_head(node) + "\n\nWORKS:\n"
            + "\n".join(render(ev[w]) for w in chunk))
    try:
        obj = call(BRIEF, user, SCHEMA)
    except ValueError:
        if len(chunk) == 1:
            raise
        stats["splits"] += 1
        mid = len(chunk) // 2
        return (level_one(node, chunk[:mid], ev, stats)
                + level_one(node, chunk[mid:], ev, stats))
    rows, d = clean_rows(obj, ids)
    stats["dropped"] += d
    return rows


def merge_once(node: dict, partials: list, stats: dict) -> list:
    """One merge request over tagged rows; ids are attached in code."""
    tagged, body = {}, []
    field = partials[0][0]["field"]
    body.append(f"FIELD: {field}")
    for i, rows in enumerate(partials, 1):
        body.append(f"--- partial synthesis {i} ---")
        for j, r in enumerate(rows, 1):
            tag = f"p{i}r{j}"
            tagged[tag] = r
            body.append(f"{tag}: {r['text']}")
    obj = call(MERGE_BRIEF, node_head(node) + "\n\n" + "\n".join(body),
               MERGE_SCHEMA)
    out, dropped = [], 0
    for row in obj.get("rows", []):
        cited = [t.strip() for t in row.get("sources", "").split(",") if t.strip()]
        good = [t for t in cited if t in tagged]
        dropped += len(cited) - len(good)
        text = row.get("text", "").strip()
        ids = sorted({w for t in good for w in tagged[t]["work_ids"]})
        if ids and text:
            out.append({"field": field, "text": text, "work_ids": ids})
    stats["dropped"] += dropped
    return out


def merge(node: dict, partials: list, allowed: set, stats: dict) -> list:
    """Level two: merge partial syntheses. Never sees an abstract again.

    The prompt is sized before any request: as many partials as fit the prompt
    budget are merged in one request, the rest in further requests, and the
    results merged again until one remains. The terminal case is a single
    partial, returned as it is — there is nothing to merge and it already has
    its ids. A request that still truncates is halved down to a pair, and a
    pair that truncates is kept unmerged (merge_pair) rather than looped on.
    """
    if len(partials) == 1:
        return partials[0]
    size = lambda rows: sum(len(r["text"]) + 24 for r in rows) // 4
    groups, cur, cur_tok = [], [], 0
    for p in partials:
        t = size(p)
        if cur and cur_tok + t > MERGE_PROMPT_BUDGET:
            groups.append(cur)
            cur, cur_tok = [], 0
        cur.append(p)
        cur_tok += t
    groups.append(cur)
    if len(groups) > 1 and any(len(g) > 1 for g in groups):
        stats["splits"] += len(groups) - 1
        return merge(node, [merge(node, g, allowed, stats) for g in groups],
                     allowed, stats)
    if len(groups) > 1:
        # Every partial alone exceeds the budget. Merge adjacent pairs, each
        # of which either merges or is kept unmerged; the list halves each
        # round, so this ends.
        stats["splits"] += len(groups) - 1
        results = [merge_pair(node, partials[i:i + 2], stats)
                   for i in range(0, len(partials), 2)]
        return merge(node, results, allowed, stats)
    if len(partials) == 2:
        return merge_pair(node, partials, stats)
    try:
        return merge_once(node, partials, stats)
    except ValueError:
        stats["splits"] += 1
        mid = len(partials) // 2
        return merge(node, [merge(node, partials[:mid], allowed, stats),
                            merge(node, partials[mid:], allowed, stats)],
                     allowed, stats)


def merge_pair(node: dict, pair: list, stats: dict) -> list:
    """Merge one or two partials; the two-partial case is the terminal one.

    Two partials whose merged answer overflows even without ids hold that many
    distinct positions. Both sides' rows are kept rather than looped on, and
    the record counts it so the report shows where a merge did not happen.
    """
    if len(pair) == 1:
        return pair[0]
    if sum(len(r["text"]) + 24 for p in pair for r in p) // 4 > 2 * MERGE_PROMPT_BUDGET:
        # Cannot fit the context at all; the server would refuse it with 400.
        stats["unmerged"] += 1
        return pair[0] + pair[1]
    try:
        return merge_once(node, pair, stats)
    except ValueError:
        stats["unmerged"] += 1
        return pair[0] + pair[1]


def run_pool(todo: list, fn, concurrency: int, label: str):
    """Run fn over todo with a fixed worker pool, reporting progress."""
    lock, idx, t0 = threading.Lock(), [0], time.time()

    def worker():
        while True:
            with lock:
                if idx[0] >= len(todo):
                    return
                item = todo[idx[0]]
                idx[0] += 1
            try:
                fn(item)
            except Exception as e:                              # noqa: BLE001
                with lock:
                    print(f"  {label} failed: {type(e).__name__}: {e}",
                          flush=True)
            with lock:
                n = idx[0]
                if n % 25 == 0:
                    el = time.time() - t0
                    eta = el / n * (len(todo) - n) / 60
                    print(f"  {label} {n}/{len(todo)}  eta {eta:.0f} min",
                          flush=True)

    ts = [threading.Thread(target=worker, daemon=True) for _ in range(concurrency)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    print(f"{label} done in {time.time() - t0:.0f}s", flush=True)


def cmd_run(a):
    """Two phases, because the unit of concurrency must be the request.

    Reducing a whole node in one worker serialises that node's sub-batches: the
    largest node is 434 works, which is 29 requests at roughly 470 seconds each,
    so one thread would spend nearly four hours on it while the pool ran the
    other big nodes and nothing was written. Phase one runs every sub-batch of
    every node concurrently and checkpoints each to disk; phase two merges each
    node's partials. Partial work therefore survives an interruption, and the
    pool stays full to the end.
    """
    OUT.mkdir(parents=True, exist_ok=True)
    ev = load_evidence()
    nodes = [n for n in load_nodes() if len([w for w in n["works"] if w in ev])]
    by_key = {n["decision"]: n for n in nodes}

    # ---- phase one: every sub-batch of every node, concurrently ----
    part_path = OUT / "partials.jsonl"
    done_parts = set()
    if part_path.exists():
        for l in open(part_path, encoding="utf-8"):
            if l.strip():
                r = json.loads(l)
                done_parts.add((r["decision"], r["chunk"]))
    jobs = []
    for n in nodes:
        works = [w for w in n["works"] if w in ev]
        for c, i in enumerate(range(0, len(works), SUB_BATCH)):
            if (n["decision"], c) not in done_parts:
                jobs.append((n, c, works[i:i + SUB_BATCH]))
    print(f"{len(nodes)} nodes, {len(jobs)} sub-batches to do "
          f"({len(done_parts)} already done)", flush=True)

    if jobs:
        pfh = open(part_path, "a", encoding="utf-8")
        plock = threading.Lock()

        def do_part(item):
            node, c, chunk = item
            stats = {"dropped": 0, "splits": 0}
            rows = level_one(node, chunk, ev, stats)
            with plock:
                pfh.write(json.dumps(
                    {"decision": node["decision"], "chunk": c,
                     "n": len(chunk), "rows": rows,
                     "dropped_ids": stats["dropped"], "splits": stats["splits"]},
                    ensure_ascii=False) + "\n")
                pfh.flush()

        run_pool(jobs, do_part, a.concurrency, "sub-batch")
        pfh.close()

    # ---- phase two: merge each node's partials ----
    parts = {}
    for l in open(part_path, encoding="utf-8"):
        if l.strip():
            r = json.loads(l)
            parts.setdefault(r["decision"], []).append(r)

    path = OUT / "nodes.jsonl"
    done = set()
    if path.exists():
        done = {json.loads(l)["decision"]
                for l in open(path, encoding="utf-8") if l.strip()}
    todo = [d for d in parts if d not in done and d in by_key]
    print(f"phase two: {len(todo)} nodes to merge", flush=True)
    if not todo:
        return
    fh = open(path, "a", encoding="utf-8")
    lock = threading.Lock()

    def do_node(decision):
        node = by_key[decision]
        chunks = sorted(parts[decision], key=lambda r: r["chunk"])
        works = [w for w in node["works"] if w in ev]
        stats = {"dropped": sum(c["dropped_ids"] for c in chunks),
                 "splits": sum(c["splits"] for c in chunks), "unmerged": 0}
        partials = [c["rows"] for c in chunks]
        if len(partials) == 1:
            rows, levels = partials[0], 1
        else:
            # Rows merge only within a field — an option never merges with a
            # pro or an open question — so each field is reduced on its own.
            # The answer to one request is then a ninth of the node's rows,
            # which is what lets a 680-work node's final merge fit the budget.
            rows, levels = [], 2
            for f in FIELDS:
                pf = [[r for r in p if r["field"] == f] for p in partials]
                pf = [p for p in pf if p]
                if pf:
                    rows += merge(node, pf, set(works), stats)
        stat, ev_stats = status_of(node, rows)
        rec = {"theme": node["theme"], "decision": node["decision"],
               "n_works": len(works), "sub_batches": len(chunks),
               "levels": levels, "status": stat, "status_evidence": ev_stats,
               "dropped_ids": stats["dropped"], "splits": stats["splits"],
               "unmerged": stats["unmerged"],
               "fields": {f: [r for r in rows if r["field"] == f] for f in FIELDS}}
        with lock:
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()

    run_pool(todo, do_node, a.concurrency, "merge")
    fh.close()


def cmd_report(a):
    recs = [json.loads(l) for l in open(OUT / "nodes.jsonl", encoding="utf-8")
            if l.strip()]
    recs.sort(key=lambda r: -r["n_works"])
    stat = Counter(r["status"] for r in recs)
    populated = Counter()
    for r in recs:
        for f in FIELDS:
            if r["fields"].get(f):
                populated[f] += 1

    lines = ["# Decision synthesis — one record per taxonomy node", "",
             f"Nodes synthesised: {len(recs)}  |  "
             f"two-level reduces: {sum(1 for r in recs if r['levels'] == 2)}  |  "
             f"invented ids dropped: {sum(r['dropped_ids'] for r in recs)}  |  "
             f"unmerged partial pairs: {sum(r.get('unmerged', 0) for r in recs)}", "",
             "Status is derived arithmetically from how the works distributed "
             "themselves across each node's options, not asserted by the model: "
             "thin below three works; settled when the leading option holds at "
             "least half; contested when the top two each hold at least a "
             "quarter; open otherwise.", "",
             "Status: " + ", ".join(f"{k} {v}" for k, v in stat.most_common()), "",
             "Nodes with each field populated: "
             + ", ".join(f"{f} {populated[f]}" for f in FIELDS), ""]

    by_theme = {}
    for r in recs:
        by_theme.setdefault(r["theme"], []).append(r)
    for theme, rs in sorted(by_theme.items(), key=lambda kv: -sum(x["n_works"] for x in kv[1])):
        lines.append(f"## {theme}")
        lines.append(f"*{len(rs)} decisions, {sum(r['n_works'] for r in rs)} work-attributions*")
        lines.append("")
        for r in rs[:12]:
            lines.append(f"### {r['decision']}")
            lines.append(f"*{r['n_works']} works — {r['status']}*")
            for f in FIELDS:
                for row in r["fields"].get(f, [])[:6]:
                    lines.append(f"- **{f}** — {row['text']} "
                                 f"({len(row['work_ids'])} works)")
            lines.append("")
    (OUT / "synthesis.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"nodes {len(recs)}, status {dict(stat)}")
    print(f"wrote {OUT / 'synthesis.md'}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("run", cmd_run), ("report", cmd_report)):
        s = sub.add_parser(name)
        s.set_defaults(fn=fn)
        s.add_argument("--concurrency", type=int, default=32)
    args = ap.parse_args()
    args.fn(args)
