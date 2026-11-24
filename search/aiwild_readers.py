"""Attribute each targeted safety census reading record to the reader run
that wrote it, the way deep-dives/readers.json did for Stage 8.

For every record in $SURVEY_STORE/deep-dives/targeted/aiwild/reads/<shard>.jsonl,
the first 60 characters of `what_it_does` are located inside the
model_request_completed events of exactly one reader transcript; reader_model
is that transcript's configured model. Writes
deep-dives/targeted/aiwild/readers.json.

usage: python3 aiwild_readers.py <run_id> [<run_id> ...]
"""
import datetime as dt
import glob
import json
import os
import sys
from collections import Counter, defaultdict

SUB = os.path.expanduser("<agent-home>/subagents")
OUT = os.path.expanduser("$SURVEY_STORE/deep-dives/targeted/aiwild")


def transcript(run_id):
    paths = glob.glob(f"{SUB}/*/{run_id}/session.jsonl")
    if not paths:
        sys.exit(f"{run_id}: no session found")
    text, model = [], Counter()
    for line in open(paths[0], encoding="utf-8"):
        e = json.loads(line)
        if e.get("type") == "model_request_completed":
            text.append(line)
            m = e.get("model") or (e.get("request") or {}).get("model")
            if m:
                model[m] += 1
    if not model:  # fall back: any "model" key in the event stream
        for line in open(paths[0], encoding="utf-8"):
            e = json.loads(line)
            if isinstance(e.get("model"), str):
                model[e["model"]] += 1
    return "\n".join(text), (model.most_common(1)[0][0] if model else "unknown")


def main(run_ids):
    runs = {rid: transcript(rid) for rid in run_ids}
    records, unmatched, ambiguous = [], [], []
    for p in sorted(glob.glob(f"{OUT}/reads/*.jsonl")):
        shard = os.path.basename(p)[:-6]
        for line in open(p, encoding="utf-8"):
            if not line.strip():
                continue
            r = json.loads(line)
            needle = r["what_it_does"][:60]
            variants = {needle, json.dumps(needle)[1:-1], json.dumps(json.dumps(needle)[1:-1])[1:-1]}
            hits = [rid for rid, (txt, _) in runs.items() if any(v in txt for v in variants)]
            rec = {"id": r["id"], "question": r["question"], "shard": shard,
                   "reader_model": None, "reader_run": None}
            if len(hits) == 1:
                rec["reader_run"] = hits[0]
                rec["reader_model"] = runs[hits[0]][1]
            elif not hits:
                unmatched.append((shard, r["id"]))
            else:
                ambiguous.append((shard, r["id"], hits))
            records.append(rec)
    by_model = Counter(x["reader_model"] for x in records)
    by_question = defaultdict(Counter)
    for x in records:
        by_question[x["question"]][x["reader_model"]] += 1
    out = {
        "generated": dt.date.today().isoformat(),
        "method": ("Provenance record written by the coordinator. Each census reading record's "
                   "what_it_does text (first 60 characters) was located verbatim inside a "
                   "model_request_completed event of exactly one census reader subagent transcript "
                   "(<agent-home>/subagents/<chat>/<run>/session.jsonl); reader_model is that transcript's "
                   f"configured model. {len(records)} records attributed, {len(unmatched)} unmatched, "
                   f"{len(ambiguous)} ambiguous. Model names are the configured identifiers."),
        "records": records,
        "by_model": dict(by_model),
        "by_question": {q: dict(c) for q, c in sorted(by_question.items())},
        "runs": {rid: {"model": m, "shards": sorted({x["shard"] for x in records if x["reader_run"] == rid})}
                 for rid, (_, m) in runs.items()},
    }
    with open(f"{OUT}/readers.json", "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1, ensure_ascii=False)
        f.write("\n")
    print(f"{len(records)} records; by_model {dict(by_model)}; unmatched {unmatched}; ambiguous {ambiguous}")
    for rid, v in out["runs"].items():
        print(f"  {rid} {v['model']:16s} {v['shards']}")


if __name__ == "__main__":
    main(sys.argv[1:])
