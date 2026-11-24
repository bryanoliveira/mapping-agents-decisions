#!/usr/bin/env python3
"""Induce a hierarchical decision taxonomy from the pooled screening records.

The earlier category synthesis stage mapped decisions inside nine categories
that were fixed in advance by the screening brief. This one does not assume the
categories: it induces the decisions from the extracted text, merges them into
canonical questions, and only then groups those into abstract parents. The
result is two levels — a parent theme such as "multi-agent orchestration" over
specific decisions such as "how many agents does the system run".

Four staged passes, each one flat and resumable. The hierarchy is built ACROSS
passes rather than inside one nested schema, because grammar-constrained
decoding of an array-of-objects-of-arrays is pathologically slow: two batches
did not return in 25 minutes when that was tried in the earlier stage
(search/synthesize_categories.py, removed 2026-09-05, last at commit ca21eec).

  map        batches of records      -> (decision, option, work_ids) rows
  canon      batches of decisions    -> (raw decision -> canonical decision)
  parent     batches of canonicals   -> (canonical decision -> parent theme)
  consolidate  all parents           -> merged parent list, then re-assignment

    python3 search/build_taxonomy.py map
    python3 search/build_taxonomy.py canon
    python3 search/build_taxonomy.py parent
    python3 search/build_taxonomy.py consolidate
    python3 search/build_taxonomy.py report

No stage caps how many rows it may return. The model extracts as many decisions
and options as it finds, and convergence is produced by clustering rather than by
a ceiling: `canon` merges the phrasings that name the same decision, `parent`
clusters the merged decisions into top-level themes. `report` states how far
clustering reduced the raw phrasings, so a merge that did no work is visible as a
number rather than hidden. A truncated response is refused and rerun with a
larger token budget, because a lost answer is not a measured one.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import threading
import time
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path

STORE = Path(os.environ.get("SURVEY_STORE", Path.home() / ".survey-store"))
# Per-run output directory. The map stage resumes by batch INDEX, so a run over
# a different pool would treat the previous run's batch 0..N as already done and
# silently interleave two instruments' output in one file. The greedy run's 138
# batches live in taxonomy/; the screening5 run writes to taxonomy5/. Never point
# two configurations at one directory.
OUT = STORE / os.environ.get("TAXONOMY_OUT", "taxonomy5")
BASE = os.environ.get("SCREEN_BASE", "$LLM_ENDPOINT")
MODEL = os.environ.get("SCREEN_MODEL", "Qwen/Qwen3.8-27B-FP8")

# The screening pass the taxonomy is induced from. screening5 is the live one:
# the whole broad stage-2 population under the non-thinking configuration in
# pipeline/generation-config.md. screening3 and screening4 are SUPERSEDED — they
# were generated with greedy decoding, which Qwen's model card forbids for this
# model, and on the 2,103 records screening5 has re-screened so far they
# disagree in one direction only (56 admit->reject, 0 the other way), so the old
# passes under-rejected. They stay on disk for comparison, not for pooling.
#
# Overridable so the choice is visible in the job command rather than implied by
# a default: TAXONOMY_SOURCES=screening3,screening4 reproduces the old pool.
SOURCES = [STORE / name / "rows.jsonl"
           for name in os.environ.get("TAXONOMY_SOURCES", "screening5").split(",")
           if name.strip()]

MAP_BATCH = 25
CANON_BATCH = 60
PARENT_BATCH = 60
CONSOLIDATE_BATCH = 60

# These are input batch sizes — how many records or names go into one request —
# never limits on how much a request may return. No schema caps the number of
# rows an extraction produces: a ceiling that binds makes the instrument decide
# how many decisions the literature contains, which is exactly the defect that
# made an earlier run report "90 decisions" (nine categories each returning
# exactly its maxItems of 10) and that made 23 of 49 map batches return exactly
# 40 rows. The model extracts as many items as it finds; `canon` then merges the
# ones that are the same decision, and `parent` clusters the merged decisions
# into top-level themes. Convergence is done by clustering, not by a cap.
#
# The one refusal that stays is a truncated response (finish_reason == "length"),
# which is not a limit on the answer but a lost answer: raise max_tokens and rerun.


# --------------------------------------------------------------------------- #
# schemas — all flat

MAP_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["rows"],
    "properties": {"rows": {
        "type": "array",
        "items": {
            "type": "object", "additionalProperties": False,
            "required": ["decision", "option", "work_ids"],
            "properties": {
                "decision": {"type": "string", "maxLength": 160},
                "option": {"type": "string", "maxLength": 160},
                "work_ids": {"type": "string", "maxLength": 240},
            }}}},
}

CANON_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["rows"],
    "properties": {"rows": {
        "type": "array",
        "items": {
            "type": "object", "additionalProperties": False,
            "required": ["raw", "canonical"],
            "properties": {
                "raw": {"type": "string", "maxLength": 200},
                "canonical": {"type": "string", "maxLength": 160},
            }}}},
}

PARENT_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["rows"],
    "properties": {"rows": {
        "type": "array",
        "items": {
            "type": "object", "additionalProperties": False,
            "required": ["decision", "parent"],
            "properties": {
                "decision": {"type": "string", "maxLength": 200},
                "parent": {"type": "string", "maxLength": 80},
            }}}},
}

MERGE_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["rows"],
    "properties": {"rows": {
        "type": "array",
        "items": {
            "type": "object", "additionalProperties": False,
            "required": ["raw", "canonical"],
            "properties": {
                "raw": {"type": "string", "maxLength": 120},
                "canonical": {"type": "string", "maxLength": 80},
            }}}},
}


# --------------------------------------------------------------------------- #
# briefs

MAP_BRIEF = """You read extracted summaries of papers about how LLM-agent systems
are engineered.

Induce the recurring ENGINEERING DECISIONS these works face, and for each
decision the competing OPTIONS the works actually take.

A decision is a question a builder must answer, phrased as a choice. Good: "how
is agent memory bounded as history grows". Bad: "memory is important". An option
is one concrete answer: "fixed token budget with recency eviction", not "an
efficient approach".

Rules:
- Report every decision you can see that at least TWO of these works address.
  Do not stop early and do not aim for a particular number.
- Every option carries the ids of the works that take it. Use the exact ids given.
- Never invent an id. If you cannot attribute an option, do not report it.
- Where works take opposing options on one decision, report both. Disagreement is
  the most valuable thing you can return.
- One row per (decision, option) pair; the same decision repeats across rows.
- work_ids is a comma-separated list, e.g. "W123, W456"."""

CANON_BRIEF = """You are merging duplicate phrasings of engineering decisions
from a survey of LLM-agent systems.

You get a list of decision questions induced from different batches of papers.
Many are the same question in different words.

For EVERY input line, return one row: `raw` exactly as given, and `canonical`,
the phrasing that should represent its group.

- Same question, different words -> the SAME canonical string, worded as a
  question a builder must answer.
- Genuinely different questions -> different canonical strings. Do not merge two
  decisions just because they concern the same component.
- A decision that stands alone is its own canonical: copy it, cleaned up.
- Keep canonical phrasings concrete. "how many agents does the system use" is
  right; "agent configuration" is too vague to be a decision.
- Return a row for every input line. Do not skip any."""

PARENT_BRIEF = """You are organising the engineering decisions from a survey of
LLM-agent systems into a two-level taxonomy.

You get specific decision questions. Assign each to an ABSTRACT PARENT THEME
naming the area of system design it belongs to.

- A parent theme is a short noun phrase: "multi-agent orchestration", "memory and
  context management", "tool interface design", "evaluation and measurement",
  "authorization and isolation", "failure handling and recovery".
- Reuse a parent theme across every decision that belongs to it. Consistent
  naming is the point — the same theme must be spelled identically each time.
- A theme should collect several decisions. If one decision does not fit any
  theme you have used, name a new one, but prefer an existing fit.
- Return one row for every decision given. Do not skip any."""

MERGE_BRIEF = """You are merging duplicate names for the same theme in a taxonomy
of LLM-agent engineering decisions.

You get a list of parent theme names collected from different batches. Some name
the same area in different words: "multi-agent orchestration" and "multi agent
coordination" are one theme.

For EVERY input line return one row: `raw` exactly as given, and `canonical`, the
best single name for its group.

- Same area, different words -> the SAME canonical name.
- Genuinely different areas -> different canonical names.
- Prefer the clearest and most standard phrasing as the canonical.
- Return a row for every input line. Do not skip any."""


# --------------------------------------------------------------------------- #
# plumbing

def call(brief: str, user: str, schema: dict, timeout: int = 3600,
         max_tokens: int = 4000, attempts: int = 3) -> dict:
    """One grammar-constrained completion, retried on transport failure.

    A batch that raises here is otherwise only logged and skipped, so a
    transient timeout silently removes those records from the taxonomy. The
    stage is resumable by batch index, but nothing re-drives a batch within a
    run, so retry here rather than relying on someone noticing the log.

    The timeout is deliberately long. A map response runs to ~3,200 tokens, and
    the GPU's aggregate throughput is shared across all in-flight requests, so
    per-request latency grows with concurrency: at 32 in flight a single batch
    needs well over the 900s this used to allow, and 13 of 35 batches failed on
    that alone. Concurrency is what keeps the GPU busy, so raise the patience
    rather than lower the parallelism.
    """
    body = {"model": MODEL,
            # Non-thinking mode at Qwen's recommended sampling parameters. The
            # model card forbids greedy decoding, which is what temperature 0
            # was. Same configuration as search/abstract_screening.py so every
            # stage of the pipeline is generated identically; see
            # pipeline/generation-config.md.
            "chat_template_kwargs": {"enable_thinking": False},
            "temperature": 0.7, "top_p": 0.8, "top_k": 20, "min_p": 0,
            "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": brief},
                         {"role": "user", "content": user}],
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": "tax", "schema": schema}}}
    req = urllib.request.Request(f"{BASE}/v1/chat/completions",
                                 data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    last = None
    for attempt in range(attempts):
        try:
            r = json.loads(urllib.request.urlopen(req, timeout=timeout).read())
            choice = r["choices"][0]
            # A length stop means the ceiling truncated the answer, which is the
            # same class of defect as a schema cap: the instrument decided the
            # size of the result. Refuse it rather than record a partial batch.
            if choice.get("finish_reason") == "length":
                raise ValueError(
                    f"truncated at max_tokens={max_tokens}; raise it")
            return json.loads(choice["message"]["content"])
        except ValueError:
            raise
        except Exception as e:                                # noqa: BLE001
            last = e
            if attempt < attempts - 1:
                time.sleep(5 * (attempt + 1))
    raise last


def load_pool() -> list[dict]:
    """Every kept, primary-evidence row, restricted to the stage 5 survivors.

    Stage 5 resolved the screened population to distinct works. Reading the
    screening rows without that filter would feed a duplicate pair to the
    taxonomy as two works and inflate the count of works taking an option,
    which is what the survey's evidence numbers are made of. Set
    DEDUP_SURVIVORS to a path, or to the empty string to skip the filter and
    reproduce the pre-dedup pool.
    """
    survivors = None
    sv_env = os.environ.get("DEDUP_SURVIVORS", str(STORE / "dedup5" / "survivors.json"))
    if sv_env:
        sv_path = Path(sv_env)
        if not sv_path.exists():
            raise SystemExit(
                f"stage 5 survivors not found at {sv_path}. Run "
                f"`python3 search/dedup_corpus.py --write` first, or set "
                f"DEDUP_SURVIVORS= to skip deduplication deliberately.")
        survivors = set(json.loads(sv_path.read_text()))
        print(f"  dedup: {len(survivors)} distinct works from {sv_path}")

    rows, seen = [], set()
    dropped = 0
    for path in SOURCES:
        if not path.exists():
            print(f"  note: {path} absent, skipping")
            continue
        n = 0
        for line in open(path, encoding="utf-8"):
            if not line.strip():
                continue
            r = json.loads(line)
            if not r.get("keep") or r.get("evidence_role") != "primary":
                continue
            if r["id"] in seen:
                continue
            if survivors is not None and r["id"] not in survivors:
                dropped += 1
                continue
            seen.add(r["id"])
            r["_pass"] = path.parent.name
            rows.append(r)
            n += 1
        print(f"  {path.parent.name}: {n} kept primary rows")
    if dropped:
        print(f"  dedup: {dropped} rows dropped as duplicates of a survivor")
    return rows


def render(r: dict) -> str:
    parts = [f"[{r['id']}]"]
    for field, label in (("mechanism", "mechanism"), ("takeaways", "takeaway"),
                         ("results", "result")):
        if r.get(field):
            parts.append(f"{label}: {r[field][:220]}")
    return " | ".join(parts)


def run_batches(todo, worker_fn, concurrency, label):
    """Run worker_fn over todo with `concurrency` threads, printing progress."""
    lock, idx, done = threading.Lock(), [0], [0]
    t0 = time.time()

    def worker():
        while True:
            with lock:
                if idx[0] >= len(todo):
                    return
                i = idx[0]
                idx[0] += 1
            try:
                worker_fn(todo[i])
            except Exception as e:                        # noqa: BLE001
                with lock:
                    print(f"  batch {i} failed: {type(e).__name__}: {e}",
                          flush=True)
            with lock:
                done[0] += 1
                if done[0] % 5 == 0 or done[0] == len(todo):
                    el = time.time() - t0
                    rate = done[0] / max(el, 1e-9)
                    print(f"  {label} {done[0]}/{len(todo)}  "
                          f"eta {(len(todo)-done[0])/max(rate,1e-9)/60:.0f} min",
                          flush=True)

    threads = [threading.Thread(target=worker, daemon=True)
               for _ in range(concurrency)]
    [t.start() for t in threads]
    [t.join() for t in threads]


def jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]


# --------------------------------------------------------------------------- #
# stages

def cmd_map(a):
    OUT.mkdir(parents=True, exist_ok=True)
    pool = load_pool()
    print(f"pooled kept primary rows: {len(pool)}")
    batches = [pool[i:i + MAP_BATCH] for i in range(0, len(pool), MAP_BATCH)]
    path = OUT / "map.jsonl"
    done = {r["batch"] for r in jsonl(path)}
    todo = [(i, b) for i, b in enumerate(batches) if i not in done]
    print(f"{len(batches)} batches, {len(todo)} to do")
    if not todo:
        return
    fh = open(path, "a", encoding="utf-8")
    lock = threading.Lock()

    def extract(batch):
        """One map request. Returns the validated rows for these records."""
        ids = {r["id"] for r in batch}
        # ~3,200 tokens is a typical map response and no schema caps the row
        # count, so this must clear it comfortably; too small a budget truncates
        # and `call` refuses the batch. max_model_len is 16,384 and the prompt is
        # ~2-3k tokens for 25 records, so 12,000 is the most that reliably fits.
        obj = call(MAP_BRIEF, "\n".join(render(r) for r in batch), MAP_SCHEMA,
                   max_tokens=12000)
        rows, dropped = [], 0
        for row in obj.get("rows", []):
            cited = [w.strip() for w in row["work_ids"].split(",") if w.strip()]
            good = [w for w in cited if w in ids]
            dropped += len(cited) - len(good)
            if good:
                rows.append({"decision": row["decision"].strip(),
                             "option": row["option"].strip(), "work_ids": good})
        return rows, dropped

    def do(item):
        i, batch = item
        try:
            rows, dropped = extract(batch)
            splits = 0
        except ValueError:
            # The batch produced more rows than 12,000 tokens can hold. The
            # budget cannot be raised — max_model_len is 16,384 and the prompt
            # takes 2-3k of it — so the batch is halved and each half asked
            # separately. Every record is still read exactly once in a context
            # holding only its own batch, and no row is discarded to fit a
            # ceiling: splitting changes how many records share a request, not
            # how much the model may say about them.
            if len(batch) == 1:
                raise
            rows, dropped, splits = [], 0, 1
            mid = len(batch) // 2
            for half in (batch[:mid], batch[mid:]):
                r, d = extract(half)
                rows.extend(r)
                dropped += d
        with lock:
            fh.write(json.dumps({"batch": i, "n": len(batch), "rows": rows,
                                 "dropped_ids": dropped, "splits": splits,
                                 }) + "\n")
            fh.flush()

    run_batches(todo, do, a.concurrency, "map")
    fh.close()


def cmd_canon(a):
    """Merge the raw decision phrasings into canonical questions."""
    raw = Counter()
    for rec in jsonl(OUT / "map.jsonl"):
        for row in rec["rows"]:
            raw[row["decision"]] += 1
    decisions = [d for d, _ in raw.most_common()]
    print(f"distinct raw decision phrasings: {len(decisions)}")

    path = OUT / "canon.jsonl"
    done = {r["batch"] for r in jsonl(path)}
    batches = [decisions[i:i + CANON_BATCH]
               for i in range(0, len(decisions), CANON_BATCH)]
    todo = [(i, b) for i, b in enumerate(batches) if i not in done]
    print(f"{len(batches)} batches, {len(todo)} to do")
    if not todo:
        return
    fh = open(path, "a", encoding="utf-8")
    lock = threading.Lock()

    def do(item):
        i, batch = item
        user = "\n".join(batch)
        obj = call(CANON_BRIEF, user, CANON_SCHEMA)
        with lock:
            fh.write(json.dumps({"batch": i, "n": len(batch),
                                 "rows": obj.get("rows", []),
                                 }) + "\n")
            fh.flush()

    run_batches(todo, do, a.concurrency, "canon")
    fh.close()


def _sig(s: str) -> set:
    """Content words of a decision phrasing, for grouping near-duplicates."""
    stop = {"how", "is", "are", "the", "a", "an", "of", "to", "and", "or", "in",
            "for", "be", "does", "do", "should", "what", "which", "its", "it",
            "as", "on", "with", "system", "agent", "agents", "agent's", "llm"}
    w = re.findall(r"[a-z]+", s.lower())
    return {x for x in w if x not in stop}


def _neighbour_order(items: list[str]) -> list[str]:
    """Order phrasings so lexically similar ones land in the same batch.

    canon merges only within a batch, and its batches are built in frequency
    order, so two wordings of one question usually never meet. Chaining each
    item to its nearest unused neighbour by content-word overlap puts them
    adjacent, which is what gives the second round anything to merge.
    """
    sigs = {s: _sig(s) for s in items}
    left, order = set(items), []
    cur = max(items, key=lambda s: len(sigs[s]))
    while True:
        left.discard(cur)
        order.append(cur)
        if not left:
            return order
        c = sigs[cur]
        cur = max(left, key=lambda s: (len(c & sigs[s]) / len(c | sigs[s])
                                       if (c | sigs[s]) else 0))


def cmd_canon2(a):
    """Second clustering round over the canonical decisions.

    The first round is limited by its own batching: it sees 60 phrasings at a
    time out of thousands, so identical questions in different batches survive
    as separate canonicals. This round reorders what round one produced so
    similar phrasings share a batch, and merges again. Its output composes with
    round one in canon_map(), so nothing is re-derived from the raw phrasings.
    """
    cmap = {}
    for rec in jsonl(OUT / "canon.jsonl"):
        for row in rec["rows"]:
            r, c = row.get("raw", "").strip(), row.get("canonical", "").strip()
            if r and c:
                cmap[r] = c
    decisions = sorted(set(cmap.values()))
    print(f"canonical decisions after round one: {len(decisions)}")
    decisions = _neighbour_order(decisions)

    path = OUT / "canon2.jsonl"
    done = {r["batch"] for r in jsonl(path)}
    batches = [decisions[i:i + CANON_BATCH]
               for i in range(0, len(decisions), CANON_BATCH)]
    todo = [(i, b) for i, b in enumerate(batches) if i not in done]
    print(f"{len(batches)} batches, {len(todo)} to do")
    if not todo:
        return
    fh = open(path, "a", encoding="utf-8")
    lock = threading.Lock()

    def do(item):
        i, batch = item
        obj = call(CANON_BRIEF, "\n".join(batch), CANON_SCHEMA)
        with lock:
            fh.write(json.dumps({"batch": i, "n": len(batch),
                                 "rows": obj.get("rows", []),
                                 }) + "\n")
            fh.flush()

    run_batches(todo, do, a.concurrency, "canon2")
    fh.close()


def canon_map() -> dict[str, str]:
    """raw decision -> canonical decision, from both clustering rounds."""
    m = {}
    for rec in jsonl(OUT / "canon.jsonl"):
        for row in rec["rows"]:
            r, c = row.get("raw", "").strip(), row.get("canonical", "").strip()
            if r and c:
                m[r] = c
    second = {}
    for rec in jsonl(OUT / "canon2.jsonl"):
        for row in rec["rows"]:
            r, c = row.get("raw", "").strip(), row.get("canonical", "").strip()
            if r and c:
                second[r] = c
    return {r: second.get(c, c) for r, c in m.items()}


def cmd_parent(a):
    """Assign each canonical decision to an abstract parent theme."""
    cmap = canon_map()
    canon = sorted(set(cmap.values()))
    print(f"canonical decisions: {len(canon)}")

    path = OUT / "parent.jsonl"
    done = {r["batch"] for r in jsonl(path)}
    batches = [canon[i:i + PARENT_BATCH] for i in range(0, len(canon), PARENT_BATCH)]
    todo = [(i, b) for i, b in enumerate(batches) if i not in done]
    print(f"{len(batches)} batches, {len(todo)} to do")
    if not todo:
        return
    fh = open(path, "a", encoding="utf-8")
    lock = threading.Lock()

    def do(item):
        i, batch = item
        obj = call(PARENT_BRIEF, "\n".join(batch), PARENT_SCHEMA)
        with lock:
            fh.write(json.dumps({"batch": i, "n": len(batch),
                                 "rows": obj.get("rows", []),
                                 }) + "\n")
            fh.flush()

    run_batches(todo, do, a.concurrency, "parent")
    fh.close()


def cmd_consolidate(a):
    """Merge parent theme names that differ only in wording.

    Iterated to a fixed point. One pass merges only within its chunk, so with
    122 names in chunks of 60 the first pass left 52 themes still holding pairs
    like "Planning and Reasoning" and "reasoning and planning architecture" that
    never shared a chunk. Passes repeat until the surviving names fit in a
    single chunk — where every name is compared against every other — or until a
    pass merges nothing.
    """
    themes = Counter()
    for rec in jsonl(OUT / "parent.jsonl"):
        for row in rec["rows"]:
            if row.get("parent"):
                themes[row["parent"].strip()] += 1
    names = [t for t, _ in themes.most_common()]
    print(f"distinct parent theme names before merge: {len(names)}")
    if not names:
        return

    merged, rounds = {}, 0
    while True:
        rounds += 1
        step = {}
        for i in range(0, len(names), CONSOLIDATE_BATCH):
            chunk = names[i:i + CONSOLIDATE_BATCH]
            obj = call(MERGE_BRIEF, "\n".join(chunk), MERGE_SCHEMA)
            for row in obj.get("rows", []):
                r, c = row.get("raw", "").strip(), row.get("canonical", "").strip()
                if r and c:
                    step[r] = c
        # Compose this round onto the mapping built so far, then carry the
        # survivors into the next round.
        merged = ({r: step.get(c, c) for r, c in merged.items()} if merged
                  else step)
        for r, c in step.items():
            merged.setdefault(r, c)
        survivors = sorted(set(merged.values()))
        print(f"  round {rounds}: {len(names)} names -> {len(survivors)} themes")
        if len(survivors) == len(names) or len(names) <= CONSOLIDATE_BATCH:
            names = survivors
            break
        names = survivors

    (OUT / "theme-merge.json").write_text(
        json.dumps(merged, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"distinct themes after merge: {len(set(merged.values()))}")
    print(f"wrote {OUT / 'theme-merge.json'}")


def cmd_report(a):
    """Assemble the taxonomy and check no stage was shaped by its own limits."""
    OUT.mkdir(parents=True, exist_ok=True)
    cmap = canon_map()
    tmerge = {}
    p = OUT / "theme-merge.json"
    if p.exists():
        tmerge = json.loads(p.read_text(encoding="utf-8"))

    parent_of = {}
    for rec in jsonl(OUT / "parent.jsonl"):
        for row in rec["rows"]:
            d, par = row.get("decision", "").strip(), row.get("parent", "").strip()
            if d and par:
                parent_of[d] = tmerge.get(par, par)

    # decision -> options -> work ids, over the canonical decisions
    tree = defaultdict(lambda: defaultdict(lambda: defaultdict(set)))
    works_per_decision = defaultdict(set)
    for rec in jsonl(OUT / "map.jsonl"):
        for row in rec["rows"]:
            canon = cmap.get(row["decision"], row["decision"])
            theme = parent_of.get(canon, "UNASSIGNED")
            tree[theme][canon][row["option"]].update(row["work_ids"])
            works_per_decision[canon].update(row["work_ids"])

    # Instrument check: extraction is uncapped, so the count below is a
    # measurement. What can still bind is convergence — if clustering leaves as
    # many canonical decisions as there were raw phrasings, the merge did no
    # work and the tree is a list. Reported, not silently accepted.
    raw_phrasings = {row["decision"].strip()
                     for rec in jsonl(OUT / "map.jsonl") for row in rec["rows"]
                     if row.get("decision")}
    n_canon = sum(len(v) for v in tree.values())

    lines = ["# Induced hierarchical decision taxonomy", ""]
    lines.append(f"Themes: {len(tree)}  |  canonical decisions: "
                 f"{sum(len(v) for v in tree.values())}  |  "
                 f"attributed works: {len(set().union(*works_per_decision.values())) if works_per_decision else 0}")
    lines.append("")
    lines.append(f"Extraction was uncapped: no schema limited how many rows a "
                 f"batch could return, so these counts are measurements. "
                 f"Clustering reduced {len(raw_phrasings)} raw decision "
                 f"phrasings to {n_canon} canonical decisions "
                 f"({100 * (1 - n_canon / max(len(raw_phrasings), 1)):.0f}% merged).")
    lines.append("")

    order = sorted(tree.items(),
                   key=lambda kv: -sum(len(w) for d in kv[1].values()
                                       for w in d.values()))
    for theme, decisions in order:
        nworks = len(set().union(*[w for d in decisions.values()
                                   for w in d.values()]) or set())
        lines.append(f"## {theme}")
        lines.append(f"*{len(decisions)} decisions, {nworks} works*")
        lines.append("")
        for dec, opts in sorted(decisions.items(),
                                key=lambda kv: -len(works_per_decision[kv[0]])):
            lines.append(f"### {dec}")
            lines.append(f"*{len(works_per_decision[dec])} works, "
                         f"{len(opts)} options*")
            for opt, ids in sorted(opts.items(), key=lambda kv: -len(kv[1])):
                lines.append(f"- **{opt}** — {len(ids)} works")
            lines.append("")

    path = OUT / "taxonomy.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    json_path = OUT / "taxonomy.json"
    json_path.write_text(json.dumps(
        {t: {d: {o: sorted(w) for o, w in opts.items()}
             for d, opts in decs.items()} for t, decs in tree.items()},
        indent=1, ensure_ascii=False), encoding="utf-8")

    print(f"themes {len(tree)}, decisions {sum(len(v) for v in tree.values())}")
    print(f"raw phrasings {len(raw_phrasings)} -> canonical {n_canon}")
    print(f"wrote {path}\nwrote {json_path}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("map", cmd_map), ("canon", cmd_canon),
                     ("canon2", cmd_canon2),
                     ("parent", cmd_parent), ("consolidate", cmd_consolidate),
                     ("report", cmd_report)):
        s = sub.add_parser(name)
        s.set_defaults(fn=fn)
        s.add_argument("--concurrency", type=int, default=32)
    args = ap.parse_args()
    args.fn(args)
