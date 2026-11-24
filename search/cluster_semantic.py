#!/usr/bin/env python3
"""Cluster the taxonomy by meaning, not by shared words.

The first taxonomy merged phrasings with a lexical rule: two decisions could
only merge if a batch happened to hold both, and batches were built by
content-word overlap. That is a proxy for meaning, and it left 455 near-
identical decision pairs among 1,579 nodes — "How should the system handle
errors and failures during execution?" beside "How should the agent handle
failures or errors during execution?". A rule keyed on words cannot merge two
sentences that share none.

This pass embeds every decision, groups them by cosine similarity, and then asks
the model to confirm each proposed group and name it. The embedding decides what
is worth comparing; the model decides whether it is really one question. Neither
alone is enough: embeddings cluster "how many agents" with "how are agents
coordinated" because they are topically close, and the model cannot compare
1,579 items pairwise.

Average linkage, not single. Single-link chains through intermediates: at cosine
0.84 its largest cluster held 159 decisions, at 0.83 it held 372, because A-B
and B-C drag in A-C. Average linkage requires a group to be coherent as a whole.

Embeddings run on CPU in a local venv (all-MiniLM-L6-v2, 384 dims, 30s for
1,579 items). No GPU, so this does not contend with vLLM on the GPU host.

    /tmp/embvenv/bin/python search/cluster_semantic.py propose --level decision
    python3 search/cluster_semantic.py confirm --level decision --concurrency 48
    python3 search/cluster_semantic.py apply --level decision
"""
from __future__ import annotations

import argparse
import json
import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

STORE = Path(os.environ.get("SURVEY_STORE", Path.home() / ".survey-store"))
TAX = STORE / os.environ.get("CLUSTER_TAXONOMY", "taxonomy5")
OUT = TAX / "semantic"
BASE = os.environ.get("SCREEN_BASE", "$LLM_ENDPOINT")
MODEL = os.environ.get("SCREEN_MODEL", "Qwen/Qwen3.8-27B-FP8")

EMB_MODEL = "all-MiniLM-L6-v2"
# Average-link distance. 0.20 (cosine 0.80) was chosen by reading the clusters
# it produces at each threshold: at 0.20 every large cluster is one question in
# many wordings, and the two largest hold 23 and 19 decisions rather than the
# runaway blob single linkage produced. Looser thresholds start merging distinct
# questions that share a topic.
DECISION_THR = 0.20
# Themes are short noun phrases, so their embeddings sit closer together than
# sentences do; the same distance would merge unrelated areas. Read the pairs
# before changing this.
THEME_THR = 0.35

CONFIRM_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["same_question", "canonical", "outliers"],
    "properties": {
        # Whether every phrasing in the group is the same question.
        "same_question": {"type": "boolean"},
        # The wording that should represent the group.
        "canonical": {"type": "string"},
        # Phrasings that do NOT belong, copied exactly. The model is not forced
        # to accept the group the embedding proposed.
        "outliers": {"type": "array", "items": {"type": "string"}},
    },
}

CONFIRM_BRIEF = """You are checking a proposed group of engineering-decision
questions from a survey of LLM-agent systems.

The group was proposed by a similarity measure, which can be wrong. Your job is
to say whether these lines really are ONE question a builder must answer, worded
differently.

- `same_question`: true only if they ask the same thing. Two questions about the
  same component are NOT the same question: "how many agents does the system
  use" and "how are those agents coordinated" are different decisions.
- `canonical`: the clearest wording for the group, phrased as a question a
  builder must answer. Keep it concrete.
- `outliers`: copy, exactly as given, any line that does not belong with the
  rest. If the group is a mix of two questions, put the minority in outliers.

Being strict is right. A group wrongly merged hides a real decision; a group
wrongly kept apart is only a duplicate."""

THEME_BRIEF = """You are checking a proposed group of THEME NAMES from a
taxonomy of LLM-agent engineering decisions.

A theme names an area of system design: "multi-agent orchestration", "memory and
context management", "evaluation and measurement". The group was proposed by a
similarity measure, which can be wrong.

- `same_question`: true only if these names denote the SAME area of system
  design and one name could replace them all. Two areas that are merely related
  are not the same area: "authorization and isolation" and "adversarial input"
  both concern security and are still different themes.
- `canonical`: the best single name for the group. It must be a short noun
  phrase naming an area, NEVER a question and never a sentence.
- `outliers`: copy, exactly as given, any name that denotes a different area.

Being strict is right. Merging two real areas hides a distinction the survey
exists to draw."""


def call(brief: str, user: str, schema: dict, max_tokens: int = 2000,
         timeout: int = 1800, attempts: int = 3) -> dict:
    body = {"model": MODEL,
            # Same non-thinking configuration as every other stage; see
            # pipeline/generation-config.md.
            "chat_template_kwargs": {"enable_thinking": False},
            "temperature": 0.7, "top_p": 0.8, "top_k": 20, "min_p": 0,
            "max_tokens": max_tokens,
            "messages": [{"role": "system", "content": brief},
                         {"role": "user", "content": user}],
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": "conf", "schema": schema}}}
    req = urllib.request.Request(f"{BASE}/v1/chat/completions",
                                 data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    last = None
    for attempt in range(attempts):
        try:
            r = json.loads(urllib.request.urlopen(req, timeout=timeout).read())
            choice = r["choices"][0]
            if choice.get("finish_reason") == "length":
                raise ValueError(f"truncated at max_tokens={max_tokens}")
            return json.loads(choice["message"]["content"])
        except ValueError:
            raise
        except urllib.error.HTTPError as e:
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
                    print(f"  {label} failed: {type(e).__name__}: {e}", flush=True)
            with lock:
                n = idx[0]
                if n % 25 == 0:
                    el = time.time() - t0
                    print(f"  {label} {n}/{len(todo)}  "
                          f"eta {el / n * (len(todo) - n) / 60:.0f} min", flush=True)

    ts = [threading.Thread(target=worker, daemon=True) for _ in range(concurrency)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    print(f"{label} done in {time.time() - t0:.0f}s", flush=True)


def load_taxonomy() -> dict:
    return json.loads((TAX / "taxonomy.json").read_text(encoding="utf-8"))


def items(level: str) -> list[tuple[str, int]]:
    """The strings to cluster, with the works behind each."""
    tax = load_taxonomy()
    if level == "theme":
        out = []
        for th, decs in tax.items():
            w = set()
            for opts in decs.values():
                for ids in opts.values():
                    w.update(ids)
            out.append((th, len(w)))
        return out
    out = []
    for decs in tax.values():
        for d, opts in decs.items():
            w = set()
            for ids in opts.values():
                w.update(ids)
            out.append((d, len(w)))
    return out


def cmd_propose(a):
    """Embed and group. Run with the venv interpreter that has torch."""
    from sentence_transformers import SentenceTransformer
    from sklearn.cluster import AgglomerativeClustering
    import numpy as np

    OUT.mkdir(parents=True, exist_ok=True)
    data = items(a.level)
    texts = [t for t, _ in data]
    print(f"{a.level}: embedding {len(texts)} items on cpu", flush=True)
    model = SentenceTransformer(EMB_MODEL)
    emb = model.encode(texts, batch_size=64, normalize_embeddings=True,
                       show_progress_bar=False)
    thr = a.threshold or (THEME_THR if a.level == "theme" else DECISION_THR)
    labels = AgglomerativeClustering(
        n_clusters=None, distance_threshold=thr,
        metric="cosine", linkage="average").fit(emb).labels_

    groups = {}
    for i, lab in enumerate(labels):
        groups.setdefault(int(lab), []).append(i)
    multi = {k: v for k, v in groups.items() if len(v) > 1}
    print(f"{len(groups)} groups at distance {thr} "
          f"({len(multi)} with more than one member, "
          f"{len(groups) - len(multi)} singletons)", flush=True)

    path = OUT / f"proposed-{a.level}.json"
    path.write_text(json.dumps(
        {"level": a.level, "threshold": thr, "model": EMB_MODEL,
         "groups": [[texts[i] for i in idx] for idx in multi.values()],
         "singletons": [texts[idx[0]] for idx in groups.values() if len(idx) == 1]},
        indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {path}", flush=True)


def cmd_confirm(a):
    """Ask the model to confirm each proposed group and name it."""
    proposed = json.loads((OUT / f"proposed-{a.level}.json").read_text(encoding="utf-8"))
    groups = proposed["groups"]
    path = OUT / f"confirmed-{a.level}.jsonl"
    done = set()
    if path.exists():
        done = {json.loads(l)["group"] for l in open(path, encoding="utf-8") if l.strip()}
    todo = [(i, g) for i, g in enumerate(groups) if i not in done]
    print(f"{len(groups)} groups, {len(todo)} to confirm", flush=True)
    if not todo:
        return
    fh = open(path, "a", encoding="utf-8")
    lock, idx, t0 = threading.Lock(), [0], time.time()

    def worker():
        while True:
            with lock:
                if idx[0] >= len(todo):
                    return
                i, group = todo[idx[0]]
                idx[0] += 1
            try:
                brief = THEME_BRIEF if a.level == "theme" else CONFIRM_BRIEF
                obj = call(brief, "\n".join(group), CONFIRM_SCHEMA)
            except Exception as e:                              # noqa: BLE001
                with lock:
                    print(f"  group {i} failed: {type(e).__name__}: {e}", flush=True)
                continue
            with lock:
                fh.write(json.dumps(
                    {"group": i, "members": group,
                     "same_question": bool(obj.get("same_question")),
                     "canonical": obj.get("canonical", "").strip(),
                     "outliers": [o.strip() for o in obj.get("outliers", [])]},
                    ensure_ascii=False) + "\n")
                fh.flush()
                n = idx[0]
                if n % 25 == 0:
                    el = time.time() - t0
                    print(f"  confirm {n}/{len(todo)}  "
                          f"eta {el / n * (len(todo) - n) / 60:.0f} min", flush=True)

    ts = [threading.Thread(target=worker, daemon=True) for _ in range(a.concurrency)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    fh.close()


def cmd_apply(a):
    """Build the merge map from the confirmed groups and rewrite the taxonomy.

    Each round appends its map to merge-<level>-rounds.jsonl. The rounds are the
    record of how the tree was built: taxonomy.json is regenerated by
    build_taxonomy.py report from the lexical canon, so without a replayable
    log a later report silently reverts every semantic merge. cmd_replay
    reapplies the whole log to a freshly reported tree.
    """
    recs = [json.loads(l) for l in
            open(OUT / f"confirmed-{a.level}.jsonl", encoding="utf-8") if l.strip()]
    merge, kept, rejected = {}, 0, 0
    for r in recs:
        if not r["same_question"] or not r["canonical"]:
            rejected += 1
            continue
        outliers = set(r["outliers"])
        members = [m for m in r["members"] if m not in outliers]
        if len(members) < 2:
            rejected += 1
            continue
        kept += 1
        for m in members:
            merge[m] = r["canonical"]
    print(f"{len(recs)} groups judged: {kept} confirmed, {rejected} rejected "
          f"(the model declined to merge them)")
    print(f"{len(merge)} phrasings map onto {len(set(merge.values()))} canonicals")

    tax = load_taxonomy()
    new, before, after = apply_merge(tax, merge, a.level)
    print(f"{a.level}s {before} -> {after}")

    (TAX / "taxonomy.json").write_text(
        json.dumps(new, indent=1, ensure_ascii=False), encoding="utf-8")
    with open(OUT / f"merge-{a.level}-rounds.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps({"level": a.level, "merge": merge},
                            ensure_ascii=False) + "\n")
    (OUT / f"merge-{a.level}.json").write_text(
        json.dumps(merge, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"rewrote {TAX / 'taxonomy.json'}")


def apply_merge(tax: dict, merge: dict, level: str):
    """Fold merged phrasings together, unioning the work ids behind them."""
    if level == "theme":
        new = {}
        for th, decs in tax.items():
            key = merge.get(th, th)
            dst = new.setdefault(key, {})
            for d, opts in decs.items():
                od = dst.setdefault(d, {})
                for o, ids in opts.items():
                    od[o] = sorted(set(od.get(o, [])) | set(ids))
        return new, len(tax), len(new)
    new = {}
    for th, decs in tax.items():
        dst = new.setdefault(th, {})
        for d, opts in decs.items():
            key = merge.get(d, d)
            od = dst.setdefault(key, {})
            for o, ids in opts.items():
                od[o] = sorted(set(od.get(o, [])) | set(ids))
    return new, sum(len(v) for v in tax.values()), sum(len(v) for v in new.values())


def cmd_replay(a):
    """Reapply every recorded merge round to the current taxonomy.json.

    Run this after build_taxonomy.py report, which rebuilds taxonomy.json from
    the lexical canon and therefore drops the semantic merges.
    """
    tax = load_taxonomy()
    total = 0
    for level in ("decision", "theme"):
        path = OUT / f"merge-{level}-rounds.jsonl"
        if not path.exists():
            continue
        for i, line in enumerate(open(path, encoding="utf-8")):
            if not line.strip():
                continue
            merge = json.loads(line)["merge"]
            tax, before, after = apply_merge(tax, merge, level)
            print(f"  {level} round {i + 1}: {before} -> {after}")
            total += 1
    (TAX / "taxonomy.json").write_text(
        json.dumps(tax, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"replayed {total} rounds; themes {len(tax)}, "
          f"decisions {sum(len(v) for v in tax.values())}")
    # Cross-theme copies are a property of the map stage, not of a round, so
    # they come back with every report and must be folded again here.
    cmd_dedupe_themes(a)


def cmd_dedupe_themes(a):
    """Give each decision string exactly one theme.

    The clustering passes merge within a theme, so a decision the map stage
    filed under several themes survives as several nodes. 65 strings were split
    across 156 nodes — "How are the agent's behaviors, prompts, or policies
    trained or optimised?" appeared under seven themes at once. Each copy holds
    only part of the evidence, so a reduce over them answers the same question
    several times from partial work sets, and the node count overstates how many
    distinct decisions the corpus contains.

    The surviving theme is the one whose copy cites the most works, so the node
    keeps the home where the evidence actually concentrated. All copies' options
    and ids are unioned into it.
    """
    tax = load_taxonomy()
    homes: dict[str, list[tuple[int, str]]] = {}
    for th, decs in tax.items():
        for d, opts in decs.items():
            ids = set()
            for v in opts.values():
                ids.update(v)
            homes.setdefault(d, []).append((len(ids), th))

    moved = 0
    new: dict[str, dict] = {th: {} for th in tax}
    for d, places in homes.items():
        keep = max(places)[1]
        if len(places) > 1:
            moved += 1
        merged: dict[str, list] = {}
        for _, th in places:
            for o, ids in tax[th][d].items():
                merged[o] = sorted(set(merged.get(o, [])) | set(ids))
        new[keep][d] = merged

    new = {th: decs for th, decs in new.items() if decs}
    before = sum(len(v) for v in tax.values())
    after = sum(len(v) for v in new.values())
    print(f"{moved} decision strings appeared under more than one theme")
    print(f"nodes {before} -> {after}; themes {len(tax)} -> {len(new)}")
    (TAX / "taxonomy.json").write_text(
        json.dumps(new, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"rewrote {TAX / 'taxonomy.json'}")


OPTION_BRIEF = """You are grouping the OPTIONS that papers chose when answering
one engineering decision in an LLM-agent system.

Each line is one paper's wording of an approach. Many lines describe the SAME
approach in different words. Your job is to group the wordings that name the
same approach, and to keep genuinely different approaches apart.

Return a list of groups. Each group has:
- `canonical`: a short, concrete name for the approach, in the vocabulary the
  lines use. Not a category label like "memory approaches".
- `members`: every input line belonging to it, copied EXACTLY as given.

Rules:
- A line belongs to exactly one group. Do not invent lines.
- Group by the mechanism chosen, not by the topic. "Fixed token budget with
  recency eviction" and "hierarchical memory with retrieval scoring" are both
  about bounding memory and are DIFFERENT approaches.
- A line naming one distinctive approach stays in its own group of one.
- Prefer more groups over merging two mechanisms a builder would pick between."""

OPTION_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["groups"],
    "properties": {
        "groups": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["canonical", "members"],
                "properties": {
                    "canonical": {"type": "string"},
                    "members": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
    },
}


def cmd_options(a):
    """Cluster the option strings inside each decision.

    Decisions were clustered; the options under them were not. The largest node
    holds 933 works across 792 option strings, so nearly every paper contributed
    its own wording of "a multi-agent system with specialised roles". A share
    computed over those strings measures vocabulary, not what the field does,
    and an export listing them is unreadable.

    Embeddings alone cannot do this. Options are long descriptive sentences that
    all sit close together in embedding space: on the 792-option node, cosine
    thresholds from 0.15 to 0.35 merged 792 to 750, while a threshold loose
    enough to merge the real duplicates (0.45) also merged "shared memory across
    agents" with "dual-memory separating state from context" — different choices
    a builder picks between. So the embedding only orders the list, putting
    near-duplicates next to each other, and the model does the grouping.

    Clustering is per decision, never across the tree: two decisions may each
    have a "single agent" option answering different questions.
    """
    from sentence_transformers import SentenceTransformer
    import numpy as np

    tax = load_taxonomy()
    todo = [(th, d) for th, ds in tax.items() for d, o in ds.items()
            if len(o) >= a.min_options]
    print(f"clustering options in {len(todo)} decisions "
          f"(>= {a.min_options} options)", flush=True)
    if not todo:
        return

    emb_model = SentenceTransformer(EMB_MODEL)
    path = OUT / "options.jsonl"
    OUT.mkdir(parents=True, exist_ok=True)
    done = set()
    if path.exists():
        for l in open(path, encoding="utf-8"):
            if l.strip():
                r = json.loads(l)
                done.add((r["theme"], r["decision"], r["batch"]))

    # One job is one batch of options from one decision, so a huge node does not
    # serialise behind a single worker.
    jobs = []
    for th, d in todo:
        texts = list(tax[th][d])
        emb = emb_model.encode(texts, batch_size=128, normalize_embeddings=True,
                               show_progress_bar=False)
        # Order by similarity so near-duplicates land in the same batch: a batch
        # can only merge what it can see, which is the defect that made the
        # first decision-level pass miss twenty wordings of one question.
        order = _neighbour_order(emb)
        ordered = [texts[i] for i in order]
        for b, i in enumerate(range(0, len(ordered), a.batch)):
            if (th, d, b) not in done:
                jobs.append((th, d, b, ordered[i:i + a.batch]))
    print(f"{len(jobs)} option batches to judge ({len(done)} already done)",
          flush=True)
    if not jobs:
        return

    fh = open(path, "a", encoding="utf-8")
    lock = threading.Lock()

    def do_batch(item):
        th, d, b, chunk = item
        user = f"DECISION: {d}\n\nOPTIONS:\n" + "\n".join(chunk)
        obj = call(OPTION_BRIEF, user, OPTION_SCHEMA, max_tokens=6000)
        allowed = set(chunk)
        groups = []
        for g in obj.get("groups", []):
            members = [m for m in g.get("members", []) if m in allowed]
            if members and g.get("canonical"):
                groups.append({"canonical": g["canonical"].strip(),
                               "members": members})
        with lock:
            fh.write(json.dumps({"theme": th, "decision": d, "batch": b,
                                 "input": chunk, "groups": groups},
                                ensure_ascii=False) + "\n")
            fh.flush()

    run_pool(jobs, do_batch, a.concurrency, "options")
    fh.close()


def cmd_options_apply(a):
    """Fold the judged option groups back into taxonomy.json."""
    path = OUT / "options.jsonl"
    recs = [json.loads(l) for l in open(path, encoding="utf-8") if l.strip()]
    tax = load_taxonomy()
    merge: dict[tuple, dict] = {}
    for r in recs:
        key = (r["theme"], r["decision"])
        m = merge.setdefault(key, {})
        for g in r["groups"]:
            for mem in g["members"]:
                m[mem] = g["canonical"]

    before = after = 0
    for (th, d), m in merge.items():
        if th not in tax or d not in tax[th]:
            continue
        opts = tax[th][d]
        before += len(opts)
        new: dict[str, list] = {}
        for opt, ids in opts.items():
            key = m.get(opt, opt)
            new[key] = sorted(set(new.get(key, [])) | set(ids))
        after += len(new)
        tax[th][d] = new

    total = sum(len(o) for ds in tax.values() for o in ds.values())
    print(f"{len(recs)} batches judged over {len(merge)} decisions")
    print(f"options in clustered decisions: {before} -> {after}")
    print(f"total option strings across tree: {total}")
    (TAX / "taxonomy.json").write_text(
        json.dumps(tax, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"rewrote {TAX / 'taxonomy.json'}")


SUBTHEME_BRIEF = """You are organising the research questions inside one theme
of a survey of LLM-agent engineering decisions.

Each line is a question a builder must answer, drawn from the literature. Group
them into SUBTHEMES: the smaller areas a reader would study one at a time.

Return a list of subthemes. Each has:
- `name`: a short noun phrase naming the area, in the vocabulary of the field.
  Never a question. Examples of the right shape: "context window budgeting",
  "inter-agent communication protocols", "tool failure recovery".
- `questions`: every input line belonging to it, copied EXACTLY as given.

Rules:
- A question belongs to exactly one subtheme. Do not invent questions.
- Aim for subthemes a reader could read as a unit: several questions each, not
  one subtheme per question and not one subtheme holding everything.
- Group by what the question is ABOUT, not by its wording.
- A question that fits nothing else may stand in a subtheme of its own."""

SUBTHEME_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["subthemes"],
    "properties": {
        "subthemes": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "questions"],
                "properties": {
                    "name": {"type": "string"},
                    "questions": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
    },
}

SUBTHEME_MERGE_BRIEF = """You are consolidating the subtheme names proposed for
one theme of a survey of LLM-agent engineering decisions.

Different batches named their areas independently, so the same area may appear
under several names ("memory bounding", "context window limits"). Merge those.

Return the final list of subthemes. Each has:
- `name`: the clearest short noun phrase for the area. Never a question.
- `questions`: every proposed name that maps onto it, copied EXACTLY as given.

Keep genuinely different areas apart. Merging two areas a reader would study
separately loses a distinction the survey exists to draw."""

# A theme with few decisions is already readable as a list, and splitting it
# would produce subthemes of one question each.
MIN_DECISIONS_FOR_SUBTHEMES = 8


def cmd_subthemes(a):
    """Induce a subtheme level between themes and decisions.

    A theme holding 180 research questions cannot be studied: the reader has no
    unit between "Safety, Security, and Compliance" and one question about
    sandbox escape. This groups each theme's questions into the smaller areas a
    reader would read one at a time, giving theme -> subtheme -> decision ->
    option -> works.

    The layer is written to subthemes.json rather than nested into
    taxonomy.json, so every script that already reads the flat tree keeps
    working and the hierarchy is an addition rather than a migration.

    Per theme, in two passes: batches of questions are grouped and named, then
    the names those batches proposed are consolidated, because two batches
    naming the same area independently is the same defect that produced 52
    themes at the top level.
    """
    from sentence_transformers import SentenceTransformer

    tax = load_taxonomy()
    emb_model = SentenceTransformer(EMB_MODEL)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "subthemes-raw.jsonl"
    done = set()
    if path.exists():
        for l in open(path, encoding="utf-8"):
            if l.strip():
                r = json.loads(l)
                done.add((r["theme"], r["batch"]))

    jobs = []
    for th, decs in tax.items():
        if len(decs) < MIN_DECISIONS_FOR_SUBTHEMES:
            continue
        texts = list(decs)
        emb = emb_model.encode(texts, batch_size=128, normalize_embeddings=True,
                               show_progress_bar=False)
        ordered = [texts[i] for i in _neighbour_order(emb)]
        for b, i in enumerate(range(0, len(ordered), a.batch)):
            if (th, b) not in done:
                jobs.append((th, b, ordered[i:i + a.batch]))
    print(f"{len(jobs)} subtheme batches to induce ({len(done)} done)", flush=True)
    if not jobs:
        return

    fh = open(path, "a", encoding="utf-8")
    lock = threading.Lock()

    def do_batch(item):
        th, b, chunk = item
        user = f"THEME: {th}\n\nRESEARCH QUESTIONS:\n" + "\n".join(chunk)
        obj = call(SUBTHEME_BRIEF, user, SUBTHEME_SCHEMA, max_tokens=6000)
        allowed = set(chunk)
        subs = []
        for s in obj.get("subthemes", []):
            qs = [q for q in s.get("questions", []) if q in allowed]
            if qs and s.get("name"):
                subs.append({"name": s["name"].strip(), "questions": qs})
        with lock:
            fh.write(json.dumps({"theme": th, "batch": b, "subthemes": subs},
                                ensure_ascii=False) + "\n")
            fh.flush()

    run_pool(jobs, do_batch, a.concurrency, "subtheme")
    fh.close()


def cmd_subthemes_merge(a):
    """Consolidate each theme's proposed subtheme names, then write the tree."""
    raw = [json.loads(l) for l in
           open(OUT / "subthemes-raw.jsonl", encoding="utf-8") if l.strip()]
    tax = load_taxonomy()

    by_theme: dict[str, dict[str, list]] = {}
    for r in raw:
        t = by_theme.setdefault(r["theme"], {})
        for s in r["subthemes"]:
            t.setdefault(s["name"], []).extend(s["questions"])

    todo = [(th, names) for th, names in by_theme.items() if len(names) > 1]
    print(f"{len(by_theme)} themes, {len(todo)} needing name consolidation",
          flush=True)
    merged_names: dict[str, dict] = {}
    lock = threading.Lock()

    def do_theme(item):
        th, names = item
        user = f"THEME: {th}\n\nPROPOSED SUBTHEME NAMES:\n" + "\n".join(names)
        obj = call(SUBTHEME_MERGE_BRIEF, user, SUBTHEME_SCHEMA, max_tokens=4000)
        allowed = set(names)
        mapping = {}
        for s in obj.get("subthemes", []):
            for n in s.get("questions", []):
                if n in allowed and s.get("name"):
                    mapping[n] = s["name"].strip()
        with lock:
            merged_names[th] = mapping

    if todo:
        run_pool(todo, do_theme, a.concurrency, "consolidate")

    tree, stats = {}, []
    for th, decs in tax.items():
        names = by_theme.get(th, {})
        mapping = merged_names.get(th, {})
        placed: dict[str, list] = {}
        seen = set()
        for name, questions in names.items():
            final = mapping.get(name, name)
            for q in questions:
                if q in decs and q not in seen:
                    seen.add(q)
                    placed.setdefault(final, []).append(q)
        # A theme too small to split, or a question no batch placed, keeps a
        # home: the tree must account for every decision in taxonomy.json. Name
        # that home "Other <theme>" rather than the theme itself, so a reader
        # can see it is the unsorted remainder and not a real area.
        leftover = [d for d in decs if d not in seen]
        if leftover:
            home = th if not placed else f"Other — {th}"
            placed.setdefault(home, []).extend(leftover)
        tree[th] = {k: sorted(v) for k, v in sorted(placed.items())}
        stats.append((len(decs), len(tree[th]), th))

    total_subs = sum(len(v) for v in tree.values())
    total_decs = sum(len(q) for v in tree.values() for q in v.values())
    flat = sum(len(d) for d in tax.values())
    print(f"themes {len(tree)}, subthemes {total_subs}, "
          f"decisions placed {total_decs} of {flat}")
    assert total_decs == flat, "every decision must appear exactly once"
    (TAX / "subthemes.json").write_text(
        json.dumps(tree, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"wrote {TAX / 'subthemes.json'}")
    for nd, ns, th in sorted(stats, reverse=True)[:10]:
        print(f"  {nd:4} decisions -> {ns:3} subthemes — {th}")


def _neighbour_order(emb):
    """Greedy nearest-neighbour walk, so similar items sit next to each other."""
    import numpy as np
    n = len(emb)
    S = emb @ emb.T
    np.fill_diagonal(S, -2)
    seen = [False] * n
    cur = 0
    seen[0] = True
    order = [0]
    for _ in range(n - 1):
        row = S[cur].copy()
        row[[i for i in range(n) if seen[i]]] = -2
        cur = int(row.argmax())
        seen[cur] = True
        order.append(cur)
    return order


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in (("propose", cmd_propose), ("confirm", cmd_confirm),
                     ("apply", cmd_apply), ("replay", cmd_replay),
                     ("dedupe-themes", cmd_dedupe_themes),
                     ("options", cmd_options),
                     ("options-apply", cmd_options_apply),
                     ("subthemes", cmd_subthemes),
                     ("subthemes-merge", cmd_subthemes_merge)):
        s = sub.add_parser(name)
        s.set_defaults(fn=fn)
        s.add_argument("--level", choices=("decision", "theme"), default="decision")
        s.add_argument("--concurrency", type=int, default=48)
        s.add_argument("--threshold", type=float, default=None)
        s.add_argument("--min-options", type=int, default=8)
        s.add_argument("--batch", type=int, default=40)
    args = ap.parse_args()
    args.fn(args)
