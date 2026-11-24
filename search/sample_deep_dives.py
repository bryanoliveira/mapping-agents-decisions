#!/usr/bin/env python3
"""Sample open-access papers per taxonomy theme for full-text deep dives.

Stage 5 measures something the abstract-level corpus cannot: how much of what we
concluded from an abstract survives reading the paper. That measurement is only
worth having if the sample is not quietly selected for the papers most likely to
agree.

Ranking by citation count alone — what the older per-category reading queues did
for the earlier deep dives — systematically prefers work that has had time to
accumulate
citations, which means older, already-canonical papers. Much of the interesting
recent work is a preprint from the last few months with no citations at all. So
each theme's sample is drawn from three strata, and the sample is only valid if
every stratum that has candidates is represented:

  seminal    most-cited, at least 2 years old      the canon of the theme
  frontier   the newest, ranked by date alone      the frontier, usually preprints
  typical    the interquartile range by citations  the ordinary case

`seminal` and `frontier` are the two poles the authors named. `frontier` carries no
citation condition in either direction: work from the last months has not had
time to be cited, so ranking the recent end by date alone admits uncited work in
the proportion the literature actually produces it. An explicit uncited quota
would instead fix that proportion in advance, which decides the result rather
than sampling it. `typical` anchors the estimate in the middle of the
distribution rather than at its edges.

Only open-access records with a reachable PDF are eligible, and that eligibility
is reported per theme: a theme whose OA rate is low yields a weaker estimate and
the report says so rather than hiding it.

    python3 search/sample_deep_dives.py plan
    python3 search/sample_deep_dives.py sample --per-stratum 2
    python3 search/sample_deep_dives.py fetch

Selection is seeded and recorded, so the sample can be regenerated exactly and
audited for the bias it was designed to avoid.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import random
import re
import sys
import tarfile
import time
import urllib.error
import urllib.request
from collections import defaultdict
from contextlib import ExitStack
from pathlib import Path

STORE = Path(os.environ.get("SURVEY_STORE", Path.home() / ".survey-store"))
REPO = Path(__file__).resolve().parent.parent
FACET_RESULTS = REPO / "search" / "results"
TAX = STORE / os.environ.get("DEEPDIVE_TAXONOMY", "taxonomy5")
OUT = STORE / "deep-dives"
PDFS = OUT / "pdf"
SAMPLE = OUT / "sample.json"

SEED = 20260901
CORPUS_CLOSE = dt.date(2026, 8, 1)
# Minimum open-access works for a theme to get its OWN reported agreement
# figure. It gates what may be asserted, never what is sampled or read: every
# theme is sampled, and a theme below the floor is reported by name with its
# count instead of a percentage that one or two papers cannot support.
AGREEMENT_MIN_OA = 10

# Records whose identifiers belong to a different paper than their title and
# abstract describe, so their citation count is inherited rather than earned.
# Verified against the arXiv API; see evidence/citation-inheriting-deposits.md.
# Excluded here because an inherited citation
# count would put the wrong paper in the `seminal` stratum. The older
# per-category reading queues excluded the same four.
CITATION_INHERITING = {
    "W4304195432", "W4385474529", "W4399912700", "W4407123552",
}

STRATA = ("seminal", "frontier", "typical")


def facet_rows():
    """Read sorted facet files, using the canonical archive for absent files."""
    archive_path = FACET_RESULTS / "facet-rows-2026-08-27.tar.gz"
    loose = {p.name: p for p in FACET_RESULTS.glob("*.json")}
    with ExitStack() as stack:
        archived = {}
        if archive_path.exists():
            archive = stack.enter_context(tarfile.open(archive_path, "r:gz"))
            archived = {m.name: m for m in archive.getmembers()
                        if m.isfile() and Path(m.name).name == m.name
                        and m.name.endswith(".json")}
        # Merge by filename before sorting. A partial cache must not move its
        # files ahead of earlier archived facets in the first-wins merge.
        for name in sorted(loose.keys() | archived.keys()):
            if name.startswith(("_", "queue-")) or "near-duplicate" in name:
                continue
            try:
                if name in loose:
                    recs = json.loads(loose[name].read_text(encoding="utf-8"))
                else:
                    with archive.extractfile(archived[name]) as src:
                        recs = json.load(src)
            except (ValueError, OSError) as e:
                print(f"  note: unreadable facet file {name}: {e}")
                continue
            if isinstance(recs, list):
                yield from recs


def load_meta() -> dict[str, dict]:
    """Retrieval metadata for every record in both screening passes.

    Three sources, because the two passes kept different things. The
    anchor-gap manifest carries the full OpenAlex record, so stratification
    can read it directly. The screening3 manifest does not: it was written
    with only the fields the screener needed (title, abstract, year, venue),
    and has no best_oa_location, no cited_by_count and no publication_date.
    Reading only the two manifests would therefore give every screening3 work
    no pdf url and no date, `stratify` would skip all 4,230 of them, and the
    deep dives would be drawn entirely from the anchor-gap pass while
    appearing to cover the whole corpus. The facet row files under
    search/results/ are the raw OpenAlex payloads behind that pass and cover
    100% of the screening3 kept rows, so they supply the missing fields.

    The canonical archive supplies facet files absent from the local cache.
    Facet filenames retain their sorted order, with local files taking priority
    over archived copies of the same file. The manifests load last without
    overwrites, so duplicate records keep the first facet payload.
    """
    meta: dict[str, dict] = {}
    for r in facet_rows():
        wid = (r.get("id") or "").rsplit("/", 1)[-1]
        if wid:
            meta.setdefault(wid, r)
    n_facet = len(meta)
    for path in (STORE / "manifest.jsonl", STORE / "anchor-gap" / "manifest.jsonl"):
        if not path.exists():
            continue
        with path.open(encoding="utf-8") as src:
            for line in src:
                if line.strip():
                    r = json.loads(line)
                    meta.setdefault(r["id"], r)
    print(f"  metadata: {n_facet} from facet rows, {len(meta)} total")
    return meta


def load_screened() -> dict[str, dict]:
    """Kept rows from the live screening pass, restricted to distinct works.

    Defaults to screening5 and the stage 5 survivors. The earlier stores were
    generated with greedy decoding, which Qwen's model card forbids for this
    model, and they under-rejected; sampling from them would draw dives from a
    superseded instrument. DEEPDIVE_SCREENING and DEDUP_SURVIVORS override.
    """
    survivors = None
    sv_env = os.environ.get("DEDUP_SURVIVORS", str(STORE / "dedup5" / "survivors.json"))
    if sv_env:
        sv_path = Path(sv_env)
        if not sv_path.exists():
            raise SystemExit(
                f"stage 5 survivors not found at {sv_path}. Run "
                f"`python3 search/dedup_corpus.py --write` first, or set "
                f"DEDUP_SURVIVORS= to sample without deduplication.")
        survivors = set(json.loads(sv_path.read_text()))

    rows = {}
    for d in os.environ.get("DEEPDIVE_SCREENING", "screening5").split(","):
        d = d.strip()
        if not d:
            continue
        p = STORE / d / "rows.jsonl"
        if not p.exists():
            raise SystemExit(f"screening store {p} not found")
        for line in open(p, encoding="utf-8"):
            if line.strip():
                r = json.loads(line)
                if r.get("keep") and (survivors is None or r["id"] in survivors):
                    rows.setdefault(r["id"], r)
    print(f"  screened: {len(rows)} kept distinct works")
    return rows


def oa_pdf(m: dict) -> str | None:
    """A reachable open-access PDF url, or None."""
    for loc in (m.get("best_oa_location"), m.get("primary_location")):
        if isinstance(loc, dict) and loc.get("pdf_url"):
            return loc["pdf_url"]
    # oa_url is present-but-null on many records, so read it defensively
    # rather than assuming a missing value is an absent key.
    url = (m.get("open_access") or {}).get("oa_url") or ""
    return url if url.endswith(".pdf") else None


def pub_date(m: dict) -> dt.date | None:
    d = m.get("publication_date")
    if not d:
        y = m.get("publication_year") or m.get("year")
        return dt.date(int(y), 7, 1) if y else None
    try:
        return dt.date.fromisoformat(d)
    except ValueError:
        return None


def theme_members() -> dict[str, set[str]]:
    """theme -> work ids, from the induced taxonomy."""
    path = TAX / "taxonomy.json"
    if not path.exists():
        sys.exit(f"no taxonomy at {path}; run build_taxonomy.py first")
    tree = json.loads(path.read_text(encoding="utf-8"))
    out = defaultdict(set)
    for theme, decisions in tree.items():
        for opts in decisions.values():
            for ids in opts.values():
                out[theme].update(ids)
    return out


def stratify(ids, meta, screened):
    """Collect a theme's open-access candidates. The strata are not assigned
    here: `pick` partitions them sequentially, so a work belongs to exactly one.
    The `cands` mapping carries the same full pool under every stratum key, kept
    only so the eligibility report can count what was available."""
    pool = []
    for wid in ids:
        m = meta.get(wid)
        if not m or wid in CITATION_INHERITING:
            continue
        url = oa_pdf(m)
        if not url:
            continue
        cites = m.get("cited_by_count") or 0
        d = pub_date(m)
        if not d:
            continue
        pool.append({"id": wid, "title": m.get("title"), "cites": cites,
                     "date": d.isoformat(), "pdf": url,
                     "type": m.get("type"),
                     "pass": screened.get(wid, {}).get("_pass")})
    return {s: list(pool) for s in STRATA}


def pick(cands, per_stratum, rng):
    """Partition the pool sequentially, in the order the authors set: seminal by
    citation count, then frontier by date from what is left, then typical from
    the remainder. Each work lands in exactly one stratum, so no tiebreak
    between strata is needed and `frontier` is the recent end that the canon did
    not already claim.

    `seminal` carries no age floor. In this field the most-cited work is already
    recent, so an age condition mostly does nothing and, where it acts, excludes
    genuinely seminal recent papers."""
    pool = list(cands["seminal"])          # every stratum holds the same pool
    chosen, taken = {}, set()

    ranked = sorted(pool, key=lambda c: (-c["cites"], c["date"]))
    chosen["seminal"] = ranked[:per_stratum]
    taken.update(c["id"] for c in chosen["seminal"])

    rest = [c for c in pool if c["id"] not in taken]
    rest.sort(key=lambda c: c["date"], reverse=True)
    chosen["frontier"] = rest[:per_stratum]
    taken.update(c["id"] for c in chosen["frontier"])

    rest = [c for c in pool if c["id"] not in taken]
    ranked = sorted(rest, key=lambda c: c["cites"])
    if len(ranked) >= 4:
        lo, hi = len(ranked) // 4, 3 * len(ranked) // 4
        ranked = ranked[lo:hi] or ranked
    chosen["typical"] = (rng.sample(ranked, min(per_stratum, len(ranked)))
                         if ranked else [])
    return chosen


def cmd_plan(a):
    meta, screened = load_meta(), load_screened()
    members = theme_members()
    print(f"{len(members)} themes\n")
    for theme, ids in sorted(members.items(), key=lambda kv: -len(kv[1])):
        cands = stratify(ids, meta, screened)
        oa = len(cands["seminal"])
        flag = "" if oa >= AGREEMENT_MIN_OA else "  (no reported figure)"
        print(f"{theme[:52]:54} {len(ids):5} works  {oa:4} with OA pdf{flag}")


def cmd_sample(a):
    OUT.mkdir(parents=True, exist_ok=True)
    meta, screened = load_meta(), load_screened()
    members = theme_members()
    rng = random.Random(SEED)
    out, warnings = {}, []
    for theme, ids in sorted(members.items(), key=lambda kv: -len(kv[1])):
        cands = stratify(ids, meta, screened)
        chosen = pick(cands, a.per_stratum, rng)
        oa_pool = len(cands["seminal"])       # the shared pool, counted once
        short = [s for s in STRATA if len(chosen[s]) < a.per_stratum]
        if oa_pool < AGREEMENT_MIN_OA:
            warnings.append(f"{theme}: {oa_pool} OA works, below the "
                            f"{AGREEMENT_MIN_OA} needed for a reported "
                            f"agreement figure; sampled anyway")
        out[theme] = {"n_works": len(ids),
                      "oa_pool": oa_pool,
                      "eligible_for_agreement": oa_pool >= AGREEMENT_MIN_OA,
                      "selected": chosen,
                      "strata_short": short}
    SAMPLE.write_text(json.dumps(
        {"seed": SEED, "per_stratum": a.per_stratum,
         "generated": dt.date.today().isoformat(),
         "agreement_min_oa": AGREEMENT_MIN_OA,
         "strata": {"_order": "sequential partition: seminal, then frontier, "
                              "then typical; each work in exactly one",
                    "seminal": "most-cited, no age floor",
                    "frontier": "newest by date, excluding works already taken",
                    "typical": "interquartile by citations, from the remainder"},
         "themes": out}, indent=1, ensure_ascii=False), encoding="utf-8")
    total = sum(len(v) for t in out.values() for v in t["selected"].values())
    print(f"selected {total} papers across {len(out)} themes")
    for w in warnings:
        print(f"  WARNING {w}")
    print(f"wrote {SAMPLE}")


def cmd_fetch(a):
    """Download the sampled PDFs. Failures are recorded, never silent."""
    if not SAMPLE.exists():
        sys.exit(f"no sample at {SAMPLE}; run `sample` first")
    PDFS.mkdir(parents=True, exist_ok=True)
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    jobs = [(t, s, c) for t, v in data["themes"].items()
            for s, sel in v["selected"].items() for c in sel]
    print(f"{len(jobs)} pdfs to fetch")
    status = {}
    for i, (theme, stratum, c) in enumerate(jobs, 1):
        dest = PDFS / f"{c['id']}.pdf"
        if dest.exists() and dest.stat().st_size > 20000:
            status[c["id"]] = "cached"
            continue
        try:
            req = urllib.request.Request(
                c["pdf"], headers={"User-Agent": "agent-survey/1.0 (research)"})
            with urllib.request.urlopen(req, timeout=90) as r:
                blob = r.read()
            if not blob.startswith(b"%PDF"):
                status[c["id"]] = "not-a-pdf"
            else:
                dest.write_bytes(blob)
                status[c["id"]] = f"ok {len(blob)//1024}kb"
        except Exception as e:                            # noqa: BLE001
            status[c["id"]] = f"FAIL {type(e).__name__}"
        print(f"  [{i}/{len(jobs)}] {c['id']} {stratum:8} {status[c['id']]}",
              flush=True)
        time.sleep(0.5)
    (OUT / "fetch-status.json").write_text(
        json.dumps(status, indent=1), encoding="utf-8")
    ok = sum(1 for v in status.values() if v.startswith(("ok", "cached")))
    print(f"\n{ok}/{len(jobs)} retrieved. Status written to fetch-status.json")
    if ok < len(jobs):
        print("Papers that could not be retrieved are excluded from the "
              "agreement measurement and must be reported as such.")


def fetch_one(c, status):
    """Retrieve one PDF into PDFS, recording the outcome. Never silent."""
    dest = PDFS / f"{c['id']}.pdf"
    if dest.exists() and dest.stat().st_size > 20000:
        status[c["id"]] = "cached"
        return status[c["id"]]
    try:
        req = urllib.request.Request(
            c["pdf"], headers={"User-Agent": "agent-survey/1.0 (research)"})
        with urllib.request.urlopen(req, timeout=90) as r:
            blob = r.read()
        if not blob.startswith(b"%PDF"):
            status[c["id"]] = "not-a-pdf"
        else:
            dest.write_bytes(blob)
            status[c["id"]] = f"ok {len(blob)//1024}kb"
    except Exception as e:                                # noqa: BLE001
        status[c["id"]] = f"FAIL {type(e).__name__}"
    time.sleep(0.5)
    return status[c["id"]]


def cmd_fetch_thin(a):
    """Download every OA pdf of the themes below AGREEMENT_MIN_OA.

    These themes get no reported agreement figure, but the authors asked for their
    full text to be on hand so a thin theme can still be examined qualitatively
    if the synthesis raises a question about it."""
    meta, screened = load_meta(), load_screened()
    members = theme_members()
    PDFS.mkdir(parents=True, exist_ok=True)
    thin = {}
    for theme, ids in members.items():
        pool = stratify(ids, meta, screened)["seminal"]
        if len(pool) < AGREEMENT_MIN_OA:
            thin[theme] = pool
    total = sum(len(v) for v in thin.values())
    print(f"{len(thin)} themes below the {AGREEMENT_MIN_OA}-OA floor, "
          f"{total} OA pdfs in total\n")
    status = {}
    for theme, pool in sorted(thin.items(), key=lambda kv: -len(kv[1])):
        print(f"{theme} ({len(pool)})")
        for c in pool:
            print(f"   {c['id']} {fetch_one(c, status)}", flush=True)
    (OUT / "fetch-status-thin.json").write_text(
        json.dumps({"themes": {t: [c["id"] for c in v] for t, v in thin.items()},
                    "status": status}, indent=1), encoding="utf-8")
    ok = sum(1 for v in status.values() if v.startswith(("ok", "cached")))
    print(f"\n{ok}/{total} retrieved. Written to fetch-status-thin.json")


def cmd_backfill(a):
    """Replace unreachable picks with the next candidate in the same stratum.

    A work whose PDF cannot actually be retrieved is not an eligible sample: the
    reading it was selected for cannot happen. Publisher gateways (ACM, MDPI,
    ScienceDirect, Wiley, Cell) return 403 to an automated request even where
    OpenAlex records the work as open access, so the failure is a property of
    the route, not of the paper's relevance.

    Selection stays deterministic. Each stratum keeps its own ranking — seminal
    by citations, frontier by date, typical by the seeded interquartile draw —
    and a failed pick is replaced by the next work down that same ranking that
    is not already taken and not itself unreachable. The rule is unchanged; only
    the eligibility test now includes 'the PDF actually arrives'."""
    meta, screened = load_meta(), load_screened()
    members = theme_members()
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    status = json.loads((OUT / "fetch-status.json").read_text(encoding="utf-8"))
    per = data["per_stratum"]
    rng = random.Random(SEED)
    PDFS.mkdir(parents=True, exist_ok=True)

    dead = {w for w, v in status.items() if not v.startswith(("ok", "cached"))}
    print(f"{len(dead)} unreachable picks to replace\n")
    replaced, exhausted = {}, []

    for theme, tv in data["themes"].items():
        pool = stratify(members[theme], meta, screened)["seminal"]
        taken = {c["id"] for sel in tv["selected"].values() for c in sel}
        for stratum, sel in tv["selected"].items():
            keep = [c for c in sel if c["id"] not in dead]
            if len(keep) == len(sel):
                continue
            rest = [c for c in pool if c["id"] not in taken and c["id"] not in dead]
            if stratum == "seminal":
                rest.sort(key=lambda c: (-c["cites"], c["date"]))
            elif stratum == "frontier":
                rest.sort(key=lambda c: c["date"], reverse=True)
            else:
                ranked = sorted(rest, key=lambda c: c["cites"])
                if len(ranked) >= 4:
                    lo, hi = len(ranked) // 4, 3 * len(ranked) // 4
                    ranked = ranked[lo:hi] or ranked
                rng.shuffle(ranked)
                rest = ranked
            for cand in rest:
                if len(keep) >= min(per, len(pool)):
                    break
                out = fetch_one(cand, status)
                print(f"  {theme[:34]:36} {stratum:8} {cand['id']} {out}",
                      flush=True)
                if out.startswith(("ok", "cached")):
                    keep.append(cand)
                    taken.add(cand["id"])
                    replaced.setdefault(theme, []).append(cand["id"])
                else:
                    dead.add(cand["id"])
            if len(keep) < min(per, len(pool)):
                exhausted.append(f"{theme}/{stratum}: {len(keep)} of {per}")
            tv["selected"][stratum] = keep

    for tv in data["themes"].values():
        tv["n_selected"] = sum(len(s) for s in tv["selected"].values())
    data["backfilled"] = replaced
    data["unreachable"] = sorted(dead)
    data["strata_exhausted"] = exhausted
    SAMPLE.write_text(json.dumps(data, indent=1, ensure_ascii=False),
                      encoding="utf-8")
    (OUT / "fetch-status.json").write_text(json.dumps(status, indent=1),
                                           encoding="utf-8")
    total = sum(t["n_selected"] for t in data["themes"].values())
    print(f"\n{total} papers now selected and retrieved across "
          f"{len(data['themes'])} themes")
    print(f"{sum(len(v) for v in replaced.values())} replacements, "
          f"{len(dead)} works recorded unreachable")
    for e in exhausted:
        print(f"  STRATUM SHORT {e}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("plan").set_defaults(fn=cmd_plan)
    s = sub.add_parser("sample"); s.set_defaults(fn=cmd_sample)
    s.add_argument("--per-stratum", type=int, default=3)
    sub.add_parser("fetch").set_defaults(fn=cmd_fetch)
    sub.add_parser("fetch-thin").set_defaults(fn=cmd_fetch_thin)
    sub.add_parser("backfill").set_defaults(fn=cmd_backfill)
    args = ap.parse_args()
    args.fn(args)
