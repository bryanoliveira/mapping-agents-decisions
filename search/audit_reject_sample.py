#!/usr/bin/env python3
"""Draw a reproducible audit sample of anchor-gap rejects for manual review.

The anchor-gap population rejects at 22.1% against 6.0% on the facet corpus.
That is the expected direction — those records matched the anchor phrase but no
topical facet — but the size of the gap is a claim the method section will have
to defend, so it is audited rather than assumed.

    python3 search/audit_reject_sample.py 30 > evidence/screening5-reject-audit.md

Seeded, so the same sample is redrawn by the same command.
"""
from __future__ import annotations

import json
import os
import pathlib
import random
import sys

STORE = pathlib.Path(os.environ.get("SURVEY_STORE",
                                    pathlib.Path.home() / ".survey-store"))
N = int(sys.argv[1]) if len(sys.argv) > 1 else 30
SEED = 20260901

ROUTES = {
    "R-1": "Not an LLM agent",
    "R-2": "Agent is instrument, not object",
    "R-3": "No engineering decision",
    "R-4": "Nothing extractable",
    "R-5": "Not in English",
    "R-7": "Self-declared non-method",
    "R-8": "Corrupt record",
}


def main() -> None:
    # Source is read from the manifest, never inferred from "was it in an
    # earlier pass": 2,153 facet records were also new to screening5, so
    # "not previously screened" and "anchor-gap" are different sets.
    src, meta = {}, {}
    for line in open(STORE / "broad-manifest.jsonl"):
        r = json.loads(line)
        src[r["id"]] = r.get("source")
        meta[r["id"]] = r
    # The broad manifest carries titles but not always abstracts; the
    # anchor-gap manifest holds the full OpenAlex payload.
    for line in open(STORE / "anchor-gap" / "manifest.jsonl"):
        r = json.loads(line)
        meta[r["id"]] = {**meta.get(r["id"], {}), **r}

    gap_rejects = []
    for line in open(STORE / "screening5" / "rows.jsonl"):
        r = json.loads(line)
        if not r["keep"] and src.get(r["id"]) == "anchor-gap":
            gap_rejects.append(r)

    random.seed(SEED)
    sample = random.sample(gap_rejects, min(N, len(gap_rejects)))
    sample.sort(key=lambda r: (r.get("reject_route") or "", r["id"]))

    print("---")
    print("title: screening5 anchor-gap reject audit")
    print("tags: [survey, screening, evidence]")
    print("summary: Manual audit of a seeded sample of anchor-gap rejects, "
          "testing whether the 22.1% reject rate on that population is correct "
          "rather than over-strict.")
    print("---")
    print()
    print("# screening5 anchor-gap reject audit")
    print()
    print(f"Sample of {len(sample)} drawn with seed {SEED} from the "
          f"{len(gap_rejects):,} rejected records whose manifest source is "
          f"`anchor-gap` — the population that matched the anchor phrase but no "
          f"topical facet. Redraw with "
          f"`python3 search/audit_reject_sample.py {N}`.")
    print()
    print("Each entry gives the route the screener assigned, the rule that route "
          "names, and the abstract, so the judgement can be checked against the "
          "text it was made from.")
    print()

    for i, r in enumerate(sample, 1):
        m = meta.get(r["id"], {})
        route = r.get("reject_route") or "?"
        print(f"## {i}. `{r['id']}` — {route}: {ROUTES.get(route, '?')}")
        print()
        print(f"**Title.** {m.get('title') or '(no title in manifest)'}")
        print()
        if m.get("publication_date"):
            print(f"**Date.** {m['publication_date']}   "
                  f"**Cited by.** {m.get('cited_by_count', '?')}")
            print()
        if r.get("notes"):
            print(f"**Screener notes.** {r['notes']}")
            print()
        abstract = (m.get("abstract") or "").strip()
        if abstract:
            print(f"**Abstract.** {abstract[:900]}"
                  f"{'…' if len(abstract) > 900 else ''}")
        else:
            print("**Abstract.** (not in manifest)")
        print()
        print("**Verdict.** [pending]")
        print()


if __name__ == "__main__":
    main()
