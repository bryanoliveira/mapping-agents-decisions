#!/usr/bin/env python3
"""Stage 9 — the fact table.

Every quantity the paper may quote is an evidence object with an id, and each
one recomputes from a cold cache — the store as it sits on disk — by a single
command. No LLM call, no network, no write to the store.

    python3 search/facts.py --write            # regenerate evidence/facts.json
    python3 search/facts.py --check            # recompute and check every fact
    python3 search/facts.py --check F-047      # check one fact
    python3 search/facts.py --list             # ids, claims and areas

`evidence/facts.json` is a projection of the evidence layer and is never
hand-edited: `--write` is the only thing that may change it, and `--check`
fails if the file and the store disagree.

Each entry carries the fields agreed in `pipeline/plan.md` (Stage 9): id,
claim, value, denominator, unit, source, derivation, recompute,
accounting_unit and license.

`accounting_unit` stops a count being carried between units. The live units are
the store's own stages — retrieval, screening5, dedup5, taxonomy5,
synthesis-nodes5, deep-dives — and a statement combining two of them is not a
fact. `license` records the reading depth the value rests on, so a claim cannot
be silently upgraded from abstract depth to full text.

Ids are assigned from reserved blocks, so a family of per-theme facts keeps its
ids as long as the theme set is unchanged (the taxonomy is final). New facts are
appended inside their block rather than inserted, so existing ids do not move.
Blocks: F-001 retrieval; F-050 screening5; F-120 dedup5; F-140/F-180 taxonomy5;
F-220 synthesis-nodes5 (F-242–F-246 the settled margin and the fragmented
most-row node); F-280/F-380/F-420 deep-dives (F-306/F-307 the below-floor
comparisons); F-460 reader provenance; F-470 corpus by publication year (F-480/
F-481 the 2025–2026 share); F-500–F-899 declared full-text quotations
(evidence/read-quotes.json, the one evidence file the paper writer edits);
F-1001–F-2141 works placed per decision and F-2201–F-3341 merged option rows per
decision, indexed by the decision id D-0001…D-1141 (groups.json traversal order,
see evidence/decisions.json, which also carries each decision's leading options
verbatim with their work counts, so the paper names an option only as the node
holds it); F-900–F-989 the targeted safety census (totals, then per
question) and F-3400–F-3527 its per-decision counts, in the order of
search/aiwild_targeted.py QUESTIONS, computed by search/aiwild_report.py;
F-3528–F-3529 the census reader-model split from readers.json by_model
(same pattern as F-461–F-463 for Stage 8); F-3530–F-3532 the failed sealed
placement checks at D-0507, D-0508 and D-0547 under the census's third
question; F-3533–F-3534 the classified measured-versus-asserted statement
totals under the two census themes (the denominators of F-998/F-999 and
F-339/F-319); F-3535–F-3539 safety-scoped recency, thin-work, and explicit
first-stage-theme-file-plus-census reading-union facts; F-3540–F-3548 the core
and combined safety option-row totals, combined open-access-metadata pool,
safety-only first-stage reading and reader-model totals, and the core
first-stage-theme-file-plus-census reading union; F-3549–F-3554 the
safety-facing works by publication year; F-3555–F-3556 the overlap of the two
safety reading programs and the partial first-stage reading records;
F-3600–F-3699 the decision-map camera-ready responses to the venue reviews (status
threshold sensitivity, the screening record/work gap, field-wise agreement,
anchor-set recall, the model validation sample).

The store is read through these files only:

    anchor-gap/{fetch-state.json,funnel.json,manifest.jsonl}
    broad-manifest.jsonl
    screening5/{rows.jsonl,quarantine.jsonl}
    camera-ready-validation/fieldwise/out-*.jsonl
    dedup5/{survivors.json,clusters.json}
    taxonomy5/{taxonomy.json,subthemes.json,groups.json}
    synthesis-nodes5/nodes.jsonl
    deep-dives/*  (through search/stage8_report.py, which only reads)
    deep-dives/readers.json, deep-dives/reads/*.jsonl
    deep-dives/targeted/aiwild/*  (through search/aiwild_report.py, which only reads)
    repo: search/results/*.json, evidence/read-quotes.json

`search/build_taxonomy.py report` is NOT a recompute — it rewrites the taxonomy
and reverts the semantic merges — and is never called here.
"""

from __future__ import annotations

import argparse
import importlib.util
import io
import json
import os
import re as _re
import statistics
import sys
from collections import Counter, defaultdict
from contextlib import redirect_stdout
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STORE = Path(os.environ.get("SURVEY_STORE", Path.home() / ".survey-store"))
FACTS = REPO / "evidence" / "facts.json"
DECISIONS = REPO / "evidence" / "decisions.json"


def require_store() -> None:
    """Name the cause when the store is not where SURVEY_STORE says."""
    if not (STORE / "taxonomy5" / "taxonomy.json").is_file():
        sys.exit(f"evidence store not found at {STORE}: export SURVEY_STORE=<path to the store> "
                 f"(in the review package, the data folder) and rerun")

# Reading-depth licenses. A fact never carries more than the depth that produced it.
L_MECH = "mechanical: a count over retrieval and store records; no reading claim"
L_ABS = "abstract-depth: a position exists in the corpus and how common it is"
L_FULL = ("full-text: a measured result, a comparison, or a claim about what "
          "works, from an end-to-end read")

# The nine screening categories. Named, never lettered, wherever a fact is quoted.
CATEGORY_NAMES = {
    "A1": "authorization, identity and isolation",
    "A2": "adversarial input and supply chain",
    "B": "durable execution and recovery",
    "C": "multi-agent coordination",
    "D": "evaluation, and what a result supports",
    "E": "operations, observability and governance",
    "F": "memory, retrieval and context",
    "G": "tool surface and planning structure",
    "H": "humans around the agent",
}

REJECT_ROUTES = {
    "R-1": "not an LLM agent",
    "R-2": "the agent is an instrument, not the object of study",
    "R-3": "no engineering decision",
    "R-4": "nothing extractable",
    "R-5": "not in English",
    "R-7": "self-declared non-method",
    "R-8": "corrupt record: title and abstract describe different works",
}

SYNTH_FIELDS = ("option", "pros_cons", "convergence", "divergence",
                "open_questions", "low_hanging", "hard_vs_easy",
                "measured_vs_asserted")


def slug(theme: str) -> str:
    return theme.lower().replace(",", "").replace(" ", "-")


def n(x: int) -> str:
    return f"{x:,}"


# --------------------------------------------------------------------------
# store readers, each loaded once


class Store:
    def __init__(self) -> None:
        require_store()
        self._cache: dict[str, object] = {}

    def _get(self, key, fn):
        if key not in self._cache:
            self._cache[key] = fn()
        return self._cache[key]

    def _json(self, rel: str):
        return self._get(rel, lambda: json.loads((STORE / rel).read_text(encoding="utf-8")))

    def _jsonl(self, rel: str):
        return self._get(rel, lambda: [json.loads(l) for l in
                                       (STORE / rel).open(encoding="utf-8") if l.strip()])

    # retrieval
    def fetch_state(self):
        return self._json("anchor-gap/fetch-state.json")

    def anchor_counts(self) -> dict[str, int]:
        """The anchor query measured alone on 2026-09-01, one row per filter
        combination (repo:search/measurements/openalex-counts-2026-09-01.tsv)."""
        def load():
            out = {}
            path = REPO / "search" / "measurements" / "openalex-counts-2026-09-01.tsv"
            for line in path.read_text(encoding="utf-8").splitlines()[1:]:
                if line.strip():
                    cells = line.split("\t")
                    out[cells[0]] = int(cells[2])
            return out
        return self._get("anchor_counts", load)

    def manifest_records(self) -> list[dict]:
        """Every retrieved record with the fields deduplication clusters on."""
        return self._jsonl("broad-manifest.jsonl")

    def work_clusters(self, records: list[dict]) -> int:
        """Distinct works among `records` under dedup_corpus.cluster (DOI,
        normalized title, abstract prefix) -- the same clustering that produced
        dedup5/survivors.json, imported so the two cannot drift."""
        def load():
            spec = importlib.util.spec_from_file_location(
                "_dedup", REPO / "search" / "dedup_corpus.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod
        return len(self._get("dedup_mod", load).cluster(records))

    def gap_funnel(self):
        return self._json("anchor-gap/funnel.json")

    def gap_manifest_n(self):
        return self._get("gap_n", lambda: sum(
            1 for l in (STORE / "anchor-gap/manifest.jsonl").open(encoding="utf-8") if l.strip()))

    def facet_summary(self):
        return self._get("facet_summary", lambda: json.loads(
            (REPO / "search" / "results" / "_summary-2026-08-27.json").read_text(encoding="utf-8")))

    def manifest_source(self) -> dict[str, str]:
        def load():
            out = {}
            for line in (STORE / "broad-manifest.jsonl").open(encoding="utf-8"):
                if line.strip():
                    r = json.loads(line)
                    out[r["id"]] = r["source"]
            return out
        return self._get("man_src", load)

    def mechanical_filter(self) -> dict[str, str]:
        """The M-1/M-2 filter, read from the screener's own definition so the
        two cannot drift, and applied to the manifest this module reads.
        Importing the module runs no request and writes nothing;
        `mechanical_filter()` only reads duplicate-groups.json and the titles
        of the records it is given."""
        def load():
            spec = importlib.util.spec_from_file_location(
                "_ascr", REPO / "search" / "abstract_screening.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod.mechanical_filter(self.manifest_records())
        return self._get("mech", load)

    # screening
    def rows(self):
        return self._jsonl("screening5/rows.jsonl")

    def kept(self):
        return self._get("kept", lambda: [r for r in self.rows() if r["keep"]])

    def quarantine(self):
        return self._jsonl("screening5/quarantine.jsonl")

    # corpus
    def survivors(self):
        return self._get("surv", lambda: set(self._json("dedup5/survivors.json")))

    def clusters(self):
        return self._json("dedup5/clusters.json")

    # taxonomy
    def taxonomy(self):
        return self._json("taxonomy5/taxonomy.json")

    def subthemes(self):
        return self._json("taxonomy5/subthemes.json")

    def groups(self):
        return self._json("taxonomy5/groups.json")

    def theme_works(self) -> dict[str, set[str]]:
        def load():
            out = {}
            for theme, decisions in self.taxonomy().items():
                ids: set[str] = set()
                for options in decisions.values():
                    for works in options.values():
                        ids.update(works)
                out[theme] = ids
            return out
        return self._get("theme_works", load)

    # synthesis
    def nodes(self):
        return self._jsonl("synthesis-nodes5/nodes.jsonl")

    def decisions(self) -> list[dict]:
        """The 1,141 decisions in groups.json traversal order (theme, subtheme,
        group, decision, in file order), joined to their synthesis node.  The
        index i (1-based) is the decision id D-{i:04d} the paper cites by."""
        def load():
            tax = self.taxonomy()
            by_key = {(r["theme"], r["decision"]): r for r in self.nodes()}
            out = []
            for theme, subs in self.groups().items():
                for sub, grps in subs.items():
                    for grp, decs in grps.items():
                        for d in decs:
                            works = set()
                            for ws in tax[theme][d].values():
                                works.update(ws)
                            node = by_key[(theme, d)]
                            out.append({"id": f"D-{len(out) + 1:04d}", "theme": theme,
                                        "subtheme": sub, "group": grp, "decision": d,
                                        "labels": sorted(tax[theme][d]),
                                        "works": sorted(works), "node": node})
            return out
        return self._get("decisions", load)

    def publication_years(self) -> Counter:
        """Publication year of every corpus survivor, from broad-manifest.jsonl."""
        def load():
            surv = set(self.survivors())
            years: Counter = Counter()
            with (STORE / "broad-manifest.jsonl").open(encoding="utf-8") as fh:
                for line in fh:
                    r = json.loads(line)
                    if r["id"] in surv:
                        years[(r.get("publication_date") or "")[:4] or "unknown"] += 1
            return years
        return self._get("years", load)

    def titles(self) -> dict[str, str]:
        """Title of every manifest work, from broad-manifest.jsonl."""
        def load():
            with (STORE / "broad-manifest.jsonl").open(encoding="utf-8") as fh:
                return {r["id"]: r.get("title") or "" for r in map(json.loads, fh)}
        return self._get("titles", load)

    # deep dives
    def readers(self):
        return self._json("deep-dives/readers.json")

    def reader_records(self) -> list[dict]:
        """One reader-provenance record per (id, theme) reading.

        readers.json holds a record per line of deep-dives/reads/*.jsonl, and one
        of those files carries a correction line that supersedes an earlier line
        for the same work (it fixed a copied stratum). The reading is one
        reading, so the superseding record wins here and the total is the number
        of sampled readings, not the number of lines written.
        """
        def load():
            reads = {}
            for p in sorted((STORE / "deep-dives" / "reads").glob("*.jsonl")):
                for line in p.open(encoding="utf-8"):
                    if line.strip():
                        r = json.loads(line)
                        reads[(p.stem, r["id"])] = r    # the last line wins
            keep = {}
            for rec in self.readers()["records"]:
                key = (rec["id"], rec["theme"])
                surviving = reads.get((slug(rec["theme"]), rec["id"]))
                if key not in keep or (surviving is not None
                                       and rec["stratum"] == surviving.get("stratum")):
                    keep[key] = rec
            return list(keep.values())
        return self._get("reader_records", load)

    def reads_by_work(self) -> dict[str, dict]:
        def load():
            out = {}
            for p in sorted((STORE / "deep-dives" / "reads").glob("*.jsonl")):
                for line in p.open(encoding="utf-8"):
                    if line.strip():
                        r = json.loads(line)
                        out[r["id"]] = r       # a correction line supersedes its original
            return out
        return self._get("reads", load)

    def targeted_reads(self, set_name: str) -> list[dict]:
        """Every reading record of a targeted set (deep-dives/targeted/<set>/reads/*.jsonl).
        A work read under two questions has two records; a quotation is looked
        for in each."""
        def load():
            out = []
            for p in sorted((STORE / "deep-dives" / "targeted" / set_name / "reads").glob("*.jsonl")):
                out += [json.loads(l) for l in p.open(encoding="utf-8") if l.strip()]
            return out
        return self._get(f"targeted:{set_name}", load)

    def read_quotes(self) -> list[dict]:
        p = REPO / "evidence" / "read-quotes.json"
        if not p.exists():
            return []
        return self._get("read_quotes", lambda: json.loads(p.read_text(encoding="utf-8")))

    def stage8(self):
        def load():
            spec = importlib.util.spec_from_file_location(
                "_s8", REPO / "search" / "stage8_report.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod.figures()
        return self._get("stage8", load)

    def aiwild(self):
        """The targeted safety census figures (search/aiwild_report.py, which
        only reads deep-dives/targeted/aiwild/)."""
        def load():
            spec = importlib.util.spec_from_file_location(
                "_aiwild", REPO / "search" / "aiwild_report.py")
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod.figures()
        return self._get("aiwild", load)


# --------------------------------------------------------------------------
# fact construction


def fact(fid, claim, value, unit, source, derivation, accounting_unit, license_,
         denominator=None):
    return {
        "id": fid,
        "claim": claim,
        "value": value,
        "denominator": denominator,
        "unit": unit,
        "source": source,
        "derivation": derivation,
        "recompute": f"python3 search/facts.py --check {fid}",
        "accounting_unit": accounting_unit,
        "license": license_,
    }


def ratio(num: int, den: int) -> float:
    return round(num / den, 3)


def build(s: Store) -> list[dict]:
    out: list[dict] = []
    add = out.append

    # ---------------------------------------------------------------- funnel
    # accounting unit: retrieval — records fetched from OpenAlex, before
    # deduplication. One anchor query defines the population; the 42 sub-query
    # rows and the sweep of the remaining anchor records are how the download was
    # batched, so F-003..F-016 count download batches, never a second population.
    fs = s.fetch_state()
    gf = s.gap_funnel()
    summary = s.facet_summary()
    src = s.manifest_source()
    mech = s.mechanical_filter()
    anchor = s.anchor_counts()
    facet_hits = sum(r["hits"] for r in summary)
    facet_expected = sum(r["expected"] for r in summary)
    manifest_facet = sum(1 for v in src.values() if v == "facet")
    manifest_gap = sum(1 for v in src.values() if v == "anchor-gap")
    manifest_total = len(src)

    add(fact("F-001",
             f"The anchor query returns {n(fs['total'])} records under the academic "
             f"filter and the publication window; this is the population the pipeline "
             f"fetched in full",
             fs["total"], "records", "anchor-gap/fetch-state.json",
             "total", "retrieval", L_MECH))
    add(fact("F-002",
             f"Every one of those {n(fs['seen'])} records was fetched, over "
             f"{fs['page']} pages",
             fs["seen"], "records", "anchor-gap/fetch-state.json",
             "seen", "retrieval", L_MECH, denominator=fs["total"]))
    add(fact("F-003",
             f"{n(gf['fetched_gap_records'])} anchor records were downloaded by the final "
             f"sweep, after the sub-query batches",
             gf["fetched_gap_records"], "records", "anchor-gap/funnel.json",
             "fetched_gap_records", "retrieval", L_MECH))
    add(fact("F-004",
             f"{n(gf['drops']['self duplicate'])} of the sweep's records "
             f"were duplicates within that batch",
             gf["drops"]["self duplicate"], "records", "anchor-gap/funnel.json",
             "drops['self duplicate']", "retrieval", L_MECH,
             denominator=gf["fetched_gap_records"]))
    add(fact("F-005",
             f"{gf['drops']['already screened (title)']} of the sweep's records "
             f"duplicated an earlier batch's record under the same title",
             gf["drops"]["already screened (title)"], "records", "anchor-gap/funnel.json",
             "drops['already screened (title)']", "retrieval", L_MECH,
             denominator=gf["fetched_gap_records"]))
    add(fact("F-006",
             f"{gf['drops']['no usable abstract']} of the sweep's records carried no "
             f"usable abstract",
             gf["drops"]["no usable abstract"], "records", "anchor-gap/funnel.json",
             "drops['no usable abstract']", "retrieval", L_MECH,
             denominator=gf["fetched_gap_records"]))
    add(fact("F-007",
             f"The mechanical filters left {n(gf['to_screen'])} of the sweep's records",
             gf["to_screen"], "records", "anchor-gap/funnel.json",
             "to_screen = fetched_gap_records - total_dropped", "retrieval", L_MECH,
             denominator=gf["fetched_gap_records"]))
    add(fact("F-008",
             f"The sweep's manifest holds {n(s.gap_manifest_n())} records: the "
             f"{n(gf['to_screen'])} that survived the filters plus the 5 works recovered "
             f"from the norm_title fix",
             s.gap_manifest_n(), "records", "anchor-gap/manifest.jsonl",
             "line count", "retrieval", L_MECH))
    add(fact("F-009",
             f"The download ran {len(summary)} sub-query batches and every one is complete",
             sum(1 for r in summary if r["complete"]), "rows",
             "repo:search/results/_summary-2026-08-27.json",
             "count(complete=true)", "retrieval", L_MECH, denominator=len(summary)))
    add(fact("F-010",
             f"The {len(summary)} sub-query batches measure {n(facet_expected)} hits in the "
             f"live index before the academic filter",
             facet_expected, "hits", "repo:search/results/_summary-2026-08-27.json",
             "sum(expected)", "retrieval", L_MECH))
    add(fact("F-011",
             f"{n(facet_hits)} records were fetched by the sub-query batches, with no batch "
             f"truncated",
             facet_hits, "records", "repo:search/results/_summary-2026-08-27.json",
             "sum(hits) == sum(fetched)", "retrieval", L_MECH,
             denominator=facet_expected))
    add(fact("F-012",
             f"The sub-query batches contribute {n(manifest_facet)} distinct record ids to "
             f"the retrieved manifest",
             manifest_facet, "records", "broad-manifest.jsonl",
             "count(source='facet')", "retrieval", L_MECH))
    add(fact("F-013",
             f"The final sweep contributes {n(manifest_gap)} distinct record ids to the "
             f"retrieved manifest",
             manifest_gap, "records", "broad-manifest.jsonl",
             "count(source='anchor-gap')", "retrieval", L_MECH))
    add(fact("F-014",
             f"The retrieved manifest holds {n(manifest_total)} records, each id once",
             manifest_total, "records", "broad-manifest.jsonl",
             "distinct ids over both download batches",
             "retrieval", L_MECH))
    add(fact("F-015",
             f"{len(mech)} records were removed by the mechanical filter: near-identical "
             f"titles plus non-research records excluded by a title rule",
             len(mech), "records", "duplicate-groups.json + broad-manifest.jsonl + "
             "search/abstract_screening.py",
             "len(mechanical_filter(manifest records)): M-1 duplicates and M-2 white "
             "papers, whose title has a segment opening with 'white paper' (segments "
             "split on ' - ', ': ' and a spaced en or em dash)",
             "retrieval", L_MECH, denominator=manifest_total))
    add(fact("F-016",
             f"{n(manifest_total - len(mech))} records were presented to the screener",
             manifest_total - len(mech), "records",
             "broad-manifest.jsonl + duplicate-groups.json",
             "manifest ids minus the mechanical filter", "retrieval", L_MECH,
             denominator=manifest_total))
    add(fact("F-017",
             f"The anchor query matches {n(anchor['ANCHOR-WINDOW'])} OpenAlex records over "
             f"the publication window, before the academic filter",
             anchor["ANCHOR-WINDOW"], "records",
             "repo:search/measurements/openalex-counts-2026-09-01.tsv",
             "count(ANCHOR-WINDOW): anchor + from_publication_date:2017-01-01,"
             "to_publication_date:2026-08-01, measured live 2026-09-01",
             "retrieval", L_MECH))
    add(fact("F-018",
             f"The academic filter removes {n(anchor['ANCHOR-WINDOW'] - fs['total'])} of "
             f"those records: non-academic types, paratext and records without an abstract",
             anchor["ANCHOR-WINDOW"] - fs["total"], "records",
             "repo:search/measurements/openalex-counts-2026-09-01.tsv + anchor-gap/fetch-state.json",
             f"ANCHOR-WINDOW {anchor['ANCHOR-WINDOW']} minus fetch-state total {fs['total']}; "
             f"a funnel transition, both operands named",
             "retrieval", L_MECH, denominator=anchor["ANCHOR-WINDOW"]))

    # ------------------------------------------------------------- screening
    rows = s.rows()
    kept = s.kept()
    rejected = len(rows) - len(kept)
    quar = s.quarantine()
    by_channel = Counter(src.get(r["id"], "unknown") for r in rows)
    rej_channel = Counter(src.get(r["id"], "unknown") for r in rows if not r["keep"])

    add(fact("F-050",
             f"{n(len(rows))} records were screened by one instrument at one configuration",
             len(rows), "records", "screening5/rows.jsonl",
             "line count; ids are distinct", "screening5", L_ABS))
    add(fact("F-051",
             f"{n(len(kept))} of {n(len(rows))} screened records were admitted",
             len(kept), "records", "screening5/rows.jsonl",
             "count(keep=true)", "screening5", L_ABS, denominator=len(rows)))
    add(fact("F-052",
             f"{n(rejected)} of {n(len(rows))} screened records were rejected",
             rejected, "records", "screening5/rows.jsonl",
             "count(keep=false)", "screening5", L_ABS, denominator=len(rows)))
    add(fact("F-053",
             f"The record-level screening reject rate is {ratio(rejected, len(rows)):.1%}",
             ratio(rejected, len(rows)), "ratio", "screening5/rows.jsonl",
             f"count(keep=false) {rejected} / count(*) {len(rows)}", "screening5", L_ABS,
             denominator=len(rows)))
    add(fact("F-054",
             f"{len(quar)} records could not be screened: the validator refused every "
             f"response for them",
             len(quar), "records", "screening5/quarantine.jsonl",
             "line count", "screening5", L_ABS, denominator=len(rows) + len(quar)))
    add(fact("F-055",
             f"{n(by_channel['facet'])} of the screened records were downloaded by the "
             f"sub-query batches",
             by_channel["facet"], "records", "screening5/rows.jsonl + broad-manifest.jsonl",
             "count by the manifest's own source field", "screening5", L_ABS,
             denominator=len(rows)))
    add(fact("F-056",
             f"{n(rej_channel['facet'])} of the {n(by_channel['facet'])} records from the "
             f"sub-query batches were rejected",
             rej_channel["facet"], "records", "screening5/rows.jsonl + broad-manifest.jsonl",
             "count(keep=false, source='facet')", "screening5", L_ABS,
             denominator=by_channel["facet"]))
    add(fact("F-057",
             f"The reject rate over the sub-query batches is "
             f"{ratio(rej_channel['facet'], by_channel['facet']):.1%}",
             ratio(rej_channel["facet"], by_channel["facet"]), "ratio",
             "screening5/rows.jsonl + broad-manifest.jsonl",
             f"{rej_channel['facet']} rejected / {by_channel['facet']} screened, source='facet'",
             "screening5", L_ABS, denominator=by_channel["facet"]))
    add(fact("F-058",
             f"{n(by_channel['anchor-gap'])} of the screened records were downloaded by the "
             f"final sweep",
             by_channel["anchor-gap"], "records",
             "screening5/rows.jsonl + broad-manifest.jsonl",
             "count by the manifest's own source field", "screening5", L_ABS,
             denominator=len(rows)))
    add(fact("F-059",
             f"{n(rej_channel['anchor-gap'])} of the {n(by_channel['anchor-gap'])} records "
             f"from the final sweep were rejected",
             rej_channel["anchor-gap"], "records",
             "screening5/rows.jsonl + broad-manifest.jsonl",
             "count(keep=false, source='anchor-gap')", "screening5", L_ABS,
             denominator=by_channel["anchor-gap"]))
    add(fact("F-060",
             f"The reject rate over the final sweep's records is "
             f"{ratio(rej_channel['anchor-gap'], by_channel['anchor-gap']):.1%}",
             ratio(rej_channel["anchor-gap"], by_channel["anchor-gap"]), "ratio",
             "screening5/rows.jsonl + broad-manifest.jsonl",
             f"{rej_channel['anchor-gap']} rejected / {by_channel['anchor-gap']} screened, "
             f"source='anchor-gap'", "screening5", L_ABS,
             denominator=by_channel["anchor-gap"]))

    primary = sum(1 for r in kept if r["evidence_role"] == "primary")
    mean_cats = round(sum(len(r["categories"]) for r in kept) / len(kept), 3)
    add(fact("F-061",
             f"{n(primary)} of the {n(len(kept))} admitted works carry the primary evidence "
             f"role rather than related-work",
             primary, "works", "screening5/rows.jsonl",
             "count(keep=true, evidence_role='primary')", "screening5", L_ABS,
             denominator=len(kept)))
    add(fact("F-062",
             f"An admitted work names {mean_cats} of the nine screening categories on average",
             mean_cats, "categories per work", "screening5/rows.jsonl",
             "sum(len(categories)) / count(keep=true); the labelling is multi-label",
             "screening5", L_ABS, denominator=len(kept)))

    cats = Counter(c for r in kept for c in r["categories"])
    for i, key in enumerate(sorted(CATEGORY_NAMES)):
        add(fact(f"F-{63 + i:03d}",
                 f"{n(cats[key])} of the {n(len(kept))} admitted works touch "
                 f"{CATEGORY_NAMES[key]}",
                 cats[key], "works", "screening5/rows.jsonl",
                 f"count(keep=true and '{key}' in categories); multi-label, so the nine "
                 f"counts do not sum to the corpus", "screening5", L_ABS,
                 denominator=len(kept)))

    evaluating = [r for r in kept if r["has_evaluation"]]
    add(fact("F-072",
             f"{n(len(evaluating))} of the {n(len(kept))} admitted works report an evaluation "
             f"in the abstract",
             len(evaluating), "works", "screening5/rows.jsonl",
             "count(keep=true, has_evaluation=true)", "screening5", L_ABS,
             denominator=len(kept)))
    ctrl = Counter(c for r in evaluating for c in r["controls"])
    for i, key in enumerate(sorted(ctrl)):
        add(fact(f"F-{73 + i:03d}",
                 f"{n(ctrl[key])} of the {n(len(evaluating))} evaluating works name the "
                 f"{key.replace('-', ' ')} control",
                 ctrl[key], "works", "screening5/rows.jsonl",
                 f"count('{key}' in controls) over keep=true, has_evaluation=true; "
                 f"a work may name several", "screening5", L_ABS,
                 denominator=len(evaluating)))
    no_ctrl = sum(1 for r in evaluating if not r["controls"])
    no_base = sum(1 for r in evaluating if not r["base_models"])
    add(fact("F-080",
             f"{n(no_ctrl)} of the {n(len(evaluating))} evaluating works name no control at all",
             no_ctrl, "works", "screening5/rows.jsonl",
             "count(controls == []) over keep=true, has_evaluation=true; this describes "
             "abstracts, not what the work ran", "screening5", L_ABS,
             denominator=len(evaluating)))
    add(fact("F-081",
             f"The share of evaluating works naming no control is "
             f"{ratio(no_ctrl, len(evaluating)):.1%}",
             ratio(no_ctrl, len(evaluating)), "ratio", "screening5/rows.jsonl",
             f"{no_ctrl} with no control / {len(evaluating)} evaluating works",
             "screening5", L_ABS, denominator=len(evaluating)))
    add(fact("F-082",
             f"{n(no_base)} of the {n(len(evaluating))} evaluating works name no base model",
             no_base, "works", "screening5/rows.jsonl",
             "count(base_models == []) over keep=true, has_evaluation=true",
             "screening5", L_ABS, denominator=len(evaluating)))
    add(fact("F-083",
             f"The share of evaluating works naming no base model is "
             f"{ratio(no_base, len(evaluating)):.1%}",
             ratio(no_base, len(evaluating)), "ratio", "screening5/rows.jsonl",
             f"{no_base} naming no base model / {len(evaluating)} evaluating works",
             "screening5", L_ABS, denominator=len(evaluating)))

    routes = Counter(r["reject_route"] for r in rows if not r["keep"])
    for i, key in enumerate(sorted(routes)):
        add(fact(f"F-{84 + i:03d}",
                 f"{n(routes[key])} of the {n(rejected)} rejections were routed as "
                 f"{REJECT_ROUTES.get(key, key)}",
                 routes[key], "works", "screening5/rows.jsonl",
                 f"count(reject_route='{key}')", "screening5", L_ABS,
                 denominator=rejected))

    ctx = Counter(r["context"] for r in kept)
    for i, key in enumerate(sorted(ctx)):
        add(fact(f"F-{95 + i:03d}",
                 f"{n(ctx[key])} of the {n(len(kept))} admitted works are set in a "
                 f"{key.replace('-', ' ')} context",
                 ctx[key], "works", "screening5/rows.jsonl",
                 f"count(context='{key}') over keep=true; one context per work",
                 "screening5", L_ABS, denominator=len(kept)))

    # ---------------------------------------------------------------- corpus
    # accounting unit: dedup5 — distinct works. Deduplication clusters records on
    # DOI, normalized title and abstract prefix (dedup_corpus.cluster); every count
    # here is a count of clusters, so it is the same whichever record of a cluster
    # is read, and the funnel reads: to screen -> screened -> admitted -> primary.
    surv = s.survivors()
    clusters = s.clusters()
    prim_surv = sum(1 for r in kept if r["id"] in surv and r["evidence_role"] == "primary")
    manifest_records = s.manifest_records()
    screened_ids = {r["id"] for r in rows}
    to_screen = [r for r in manifest_records if r["id"] not in mech]
    works_to_screen = s.work_clusters(to_screen)
    works_screened = s.work_clusters([r for r in to_screen if r["id"] in screened_ids])
    works_rejected = works_screened - len(surv)
    add(fact("F-120",
             f"{n(len(surv))} distinct works were admitted by screening",
             len(surv), "works", "dedup5/survivors.json",
             f"len(survivors) {len(surv)}: one work per cluster with an admitted record, "
             f"clustered on work id, DOI, normalized title and abstract prefix",
             "dedup5", L_ABS))
    add(fact("F-121",
             f"{len(clusters)} clusters held more than one admitted record of the same paper",
             len(clusters), "clusters", "dedup5/clusters.json",
             "len(clusters)", "dedup5", L_MECH))
    add(fact("F-122",
             f"{n(len(kept) - len(surv))} admitted records were a second record of a work "
             f"already admitted",
             len(kept) - len(surv), "records",
             "dedup5/survivors.json + screening5/rows.jsonl",
             f"count(keep=true) {len(kept)} minus len(survivors) {len(surv)}; a funnel "
             f"transition, both operands named", "dedup5", L_MECH,
             denominator=len(kept)))
    add(fact("F-123",
             f"{n(prim_surv)} of the {n(len(surv))} distinct works carry the primary "
             f"evidence role — the pool the taxonomy is induced over",
             prim_surv, "works", "dedup5/survivors.json + screening5/rows.jsonl",
             "count(evidence_role='primary') restricted to the survivors", "dedup5",
             L_ABS, denominator=len(surv)))
    # The related-work stratum of the admitted corpus: the works whose evidence
    # role is related-work rather than primary. The Related Work section of both
    # papers draws on this stratum, so its size and shape are facts.
    rel = [r for r in kept if r["id"] in surv and r["evidence_role"] == "related-work"]
    rel_eval = sum(1 for r in rel if r.get("has_evaluation"))
    rel_safety = sum(1 for r in rel if set(r.get("categories") or []) & {"A1", "A2"})
    rel_cats = Counter(t for r in rel for t in (r.get("categories") or []))
    add(fact("F-130",
             f"{n(len(rel))} of the {n(len(surv))} admitted works carry the "
             f"related-work evidence role",
             len(rel), "works", "dedup5/survivors.json + screening5/rows.jsonl",
             "count(evidence_role='related-work') restricted to the survivors",
             "dedup5", L_ABS, denominator=len(surv)))
    add(fact("F-131",
             f"{n(rel_eval)} of the {n(len(rel))} related-work works report an evaluation",
             rel_eval, "works", "dedup5/survivors.json + screening5/rows.jsonl",
             "count(has_evaluation=true) among the related-work survivors",
             "dedup5", L_ABS, denominator=len(rel)))
    add(fact("F-132",
             f"{n(rel_safety)} of the {n(len(rel))} related-work works touch the safety "
             f"categories {CATEGORY_NAMES['A1']} or {CATEGORY_NAMES['A2']}",
             rel_safety, "works", "dedup5/survivors.json + screening5/rows.jsonl",
             "count of related-work survivors whose categories include A1 or A2",
             "dedup5", L_ABS, denominator=len(rel)))
    for i, tag in enumerate(sorted(CATEGORY_NAMES)):
        add(fact(f"F-{151 + i:03d}",
                 f"{n(rel_cats[tag])} of the {n(len(rel))} related-work works were tagged "
                 f"{CATEGORY_NAMES[tag]}",
                 rel_cats[tag], "works", "dedup5/survivors.json + screening5/rows.jsonl",
                 f"count of related-work survivors whose categories include {tag}",
                 "dedup5", L_ABS, denominator=len(rel)))
    add(fact("F-124",
             f"Deduplication leaves {n(works_to_screen)} distinct works to screen",
             works_to_screen, "works",
             "broad-manifest.jsonl + duplicate-groups.json + search/dedup_corpus.py",
             "len(cluster(manifest records minus mechanical_filter(manifest records))) "
             "on DOI, normalized title and abstract prefix", "dedup5", L_MECH))
    add(fact("F-125",
             f"{n(works_screened)} distinct works were screened",
             works_screened, "works",
             "broad-manifest.jsonl + screening5/rows.jsonl + search/dedup_corpus.py",
             "len(cluster(records with a screening row))", "dedup5", L_ABS,
             denominator=works_to_screen))
    add(fact("F-126",
             f"{n(works_rejected)} of the {n(works_screened)} screened works were rejected",
             works_rejected, "works",
             "broad-manifest.jsonl + screening5/rows.jsonl + dedup5/survivors.json",
             f"works screened {works_screened} minus works admitted {len(surv)}; a funnel "
             f"transition, both operands named", "dedup5", L_ABS,
             denominator=works_screened))
    add(fact("F-127",
             f"The screening reject rate over distinct works is "
             f"{ratio(works_rejected, works_screened):.1%}",
             ratio(works_rejected, works_screened), "ratio",
             "broad-manifest.jsonl + screening5/rows.jsonl + dedup5/survivors.json",
             f"{works_rejected} rejected / {works_screened} screened works", "dedup5", L_ABS,
             denominator=works_screened))
    add(fact("F-128",
             f"{sum(1 for v in mech.values() if not v.startswith('M-1'))} non-research "
             f"records (white papers) were excluded by a title rule before screening",
             sum(1 for v in mech.values() if not v.startswith("M-1")), "records",
             "broad-manifest.jsonl + search/abstract_screening.py",
             "count of manifest records whose title has a segment opening with 'white "
             "paper' (case-insensitive, an optional hyphen or space inside the word); "
             "the title is split into segments on ' - ', ': ' and a spaced en or em dash",
             "dedup5", L_MECH))
    add(fact("F-129",
             f"{works_to_screen - works_screened} of the {n(works_to_screen)} works to screen "
             f"returned no valid verdict and stayed out of the corpus",
             works_to_screen - works_screened, "works",
             "broad-manifest.jsonl + screening5/quarantine.jsonl + search/dedup_corpus.py",
             f"works to screen {works_to_screen} minus works screened {works_screened}; a "
             f"funnel transition, both operands named", "dedup5", L_ABS,
             denominator=works_to_screen))

    # -------------------------------------------------------------- taxonomy
    tax = s.taxonomy()
    subs = s.subthemes()
    grps = s.groups()
    n_sub = sum(len(v) for v in subs.values())
    n_grp = sum(len(groups) for theme in grps.values() for groups in theme.values())
    n_dec = sum(len(v) for v in tax.values())
    options = sum(len(opts) for decs in tax.values() for opts in decs.values())
    cited = set()
    per_dec = []
    for decs in tax.values():
        for opts in decs.values():
            ids = set()
            for works in opts.values():
                ids.update(works)
            per_dec.append(len(ids))
            cited.update(ids)
    tw = s.theme_works()

    add(fact("F-140",
             f"The taxonomy has {len(tax)} themes at its most abstract level",
             len(tax), "themes", "taxonomy5/taxonomy.json",
             "len(taxonomy)", "taxonomy5", L_ABS))
    add(fact("F-141",
             f"The {len(tax)} themes divide into {n_sub} subthemes",
             n_sub, "subthemes", "taxonomy5/subthemes.json",
             "sum(len(subthemes[theme]))", "taxonomy5", L_ABS))
    add(fact("F-142",
             f"The subthemes divide into {n_grp} decision groups",
             n_grp, "groups", "taxonomy5/groups.json",
             "sum(len(groups[theme][subtheme]))", "taxonomy5", L_ABS))
    add(fact("F-143",
             f"The taxonomy's leaves are {n(n_dec)} distinct decisions a builder faces",
             n_dec, "decisions", "taxonomy5/taxonomy.json",
             "sum(len(decisions) per theme)", "taxonomy5", L_ABS))
    add(fact("F-144",
             f"{n(len(cited))} distinct works are cited at one or more decisions",
             len(cited), "works", "taxonomy5/taxonomy.json + dedup5/survivors.json",
             f"distinct work ids over every option list ({len(cited)}) against the "
             f"{len(surv)} deduplicated works offered to induction; a funnel transition, "
             f"both operands named", "taxonomy5", L_ABS, denominator=len(surv)))
    add(fact("F-145",
             f"{ratio(len(cited), len(surv)):.1%} of the corpus is placed at a decision",
             ratio(len(cited), len(surv)), "ratio",
             "taxonomy5/taxonomy.json + dedup5/survivors.json",
             f"{len(cited)} works cited / {len(surv)} distinct works", "taxonomy5", L_ABS,
             denominator=len(surv)))
    add(fact("F-146",
             f"The taxonomy records {n(options)} option labels across its {n(n_dec)} decisions",
             options, "option labels", "taxonomy5/taxonomy.json",
             "sum(len(options) per decision)", "taxonomy5", L_ABS, denominator=n_dec))
    add(fact("F-147",
             f"A decision is addressed by a median of {int(statistics.median(per_dec))} works",
             int(statistics.median(per_dec)), "works", "taxonomy5/taxonomy.json",
             "median over decisions of the distinct work ids under it", "taxonomy5", L_ABS))
    add(fact("F-148",
             f"The most heavily addressed decision draws {n(max(per_dec))} works",
             max(per_dec), "works", "taxonomy5/taxonomy.json",
             "max over decisions of the distinct work ids under it", "taxonomy5", L_ABS))
    add(fact("F-149",
             f"Summed over decisions, the taxonomy makes {n(sum(per_dec))} work-to-decision "
             f"placements",
             sum(per_dec), "placements", "taxonomy5/taxonomy.json",
             "sum over decisions of the distinct work ids under it; a work placed at two "
             "decisions counts twice", "taxonomy5", L_ABS))
    largest = max(tw, key=lambda t: len(tw[t]))
    add(fact("F-150",
             f"The largest theme, {largest}, holds {n(len(tw[largest]))} works",
             len(tw[largest]), "works", "taxonomy5/taxonomy.json",
             "max over themes of the distinct work ids under it", "taxonomy5", L_ABS,
             denominator=len(cited)))

    for i, theme in enumerate(sorted(tax)):
        add(fact(f"F-{180 + i:03d}",
                 f"{n(len(tw[theme]))} works are placed under {theme}",
                 len(tw[theme]), "works", "taxonomy5/taxonomy.json",
                 f"distinct work ids under the theme {theme!r}", "taxonomy5", L_ABS,
                 denominator=len(cited)))

    # ------------------------------------------------------------- synthesis
    # Stage 7 completed on 2026-09-03: the store holds all 1,141 nodes. Eleven
    # nodes (all with >= 150 works) kept partial pairs unmerged, so their option
    # row counts exceed the literature's distinct positions; F-226 and F-229 are
    # row counts and say so in their claims.
    nodes = s.nodes()
    status = Counter(r["status"] for r in nodes)
    opt_counts = [len(r["fields"]["option"]) for r in nodes]
    empty = [r for r in nodes if not any(r["fields"].values())]
    unmerged_nodes = [r for r in nodes if r["unmerged"]]
    synth_cited = set()
    for r in nodes:
        for rowset in r["fields"].values():
            for row in rowset:
                synth_cited.update(row["work_ids"])

    add(fact("F-220",
             f"{n(len(nodes))} of the {n(n_dec)} decisions have a synthesis node",
             len(nodes), "nodes",
             "synthesis-nodes5/nodes.jsonl + taxonomy5/taxonomy.json",
             f"line count {len(nodes)} against the taxonomy's {n_dec} decisions; a funnel "
             f"transition, both operands named", "synthesis-nodes5", L_ABS,
             denominator=n_dec))
    for i, st in enumerate(("settled", "contested", "open", "thin")):
        add(fact(f"F-{221 + i:03d}",
                 f"{n(status[st])} of the {n(len(nodes))} synthesized decisions are {st}",
                 status[st], "decisions", "synthesis-nodes5/nodes.jsonl",
                 f"count(status='{st}')", "synthesis-nodes5", L_ABS,
                 denominator=len(nodes)))
    add(fact("F-225",
             f"{len(empty)} synthesized decisions drew no rows in any field",
             len(empty), "decisions", "synthesis-nodes5/nodes.jsonl",
             "count(nodes whose eight field lists are all empty)", "synthesis-nodes5",
             L_ABS, denominator=len(nodes)))
    add(fact("F-226",
             f"The synthesis holds {n(sum(opt_counts))} option rows across the "
             f"{n(len(nodes))} decisions; in the {len(unmerged_nodes)} decisions with "
             f"unmerged partial pairs a row is not one distinct position",
             sum(opt_counts), "options", "synthesis-nodes5/nodes.jsonl",
             "sum(len(fields['option']))", "synthesis-nodes5", L_ABS,
             denominator=len(nodes)))
    add(fact("F-227",
             f"A decision draws a median of {int(statistics.median(opt_counts))} distinct "
             f"options from the literature",
             int(statistics.median(opt_counts)), "options",
             "synthesis-nodes5/nodes.jsonl",
             "median(len(fields['option'])) over nodes", "synthesis-nodes5", L_ABS))
    add(fact("F-228",
             f"{sum(1 for c in opt_counts if c == 1)} decisions draw exactly one option — "
             f"the literature proposes a single answer",
             sum(1 for c in opt_counts if c == 1), "decisions",
             "synthesis-nodes5/nodes.jsonl",
             "count(len(fields['option']) == 1)", "synthesis-nodes5", L_ABS,
             denominator=len(nodes)))
    one_option = [r for r in nodes if len(r["fields"]["option"]) == 1]
    add(fact("F-315",
             f"{sum(1 for r in one_option if r['status'] == 'thin')} of the "
             f"{len(one_option)} single-option decisions are thin, resting on one or two "
             f"works, so the single option is the only one those works supplied",
             sum(1 for r in one_option if r["status"] == "thin"), "decisions",
             "synthesis-nodes5/nodes.jsonl",
             "count(status == 'thin') among nodes with len(fields['option']) == 1",
             "synthesis-nodes5", L_ABS, denominator=len(one_option)))
    add(fact("F-229",
             f"The longest option list belongs to one decision with {max(opt_counts)} "
             f"option rows; that node kept partial pairs unmerged, so the count is rows, "
             f"not distinct positions",
             max(opt_counts), "options", "synthesis-nodes5/nodes.jsonl",
             "max(len(fields['option'])) over nodes", "synthesis-nodes5", L_ABS))
    add(fact("F-238",
             f"{len(unmerged_nodes)} of the {n(len(nodes))} synthesized decisions kept at "
             f"least one pair of partial syntheses unmerged because the merged answer "
             f"would not fit the request budget",
             len(unmerged_nodes), "decisions", "synthesis-nodes5/nodes.jsonl",
             "count(unmerged > 0)", "synthesis-nodes5", L_ABS,
             denominator=len(nodes)))
    add(fact("F-239",
             f"{sum(r['unmerged'] for r in nodes)} partial pairs stayed unmerged across "
             f"the synthesis",
             sum(r["unmerged"] for r in nodes), "pairs", "synthesis-nodes5/nodes.jsonl",
             "sum(unmerged) over nodes", "synthesis-nodes5", L_ABS))
    # The status rule tests settled (top share >= 0.5) before contested (top two
    # shares >= 0.25 each), so "settled" spans a margin the paper must disclose:
    # F-242/F-243 count the settled decisions near and at the threshold. F-244–F-246
    # describe the one decision whose 'open' status is fragmentation, not a live
    # argument: the most-row node (F-229) and its top share, splits and unmerged pairs.
    settled_nodes = [r for r in nodes if r["status"] == "settled"]
    add(fact("F-242",
             f"{len([r for r in settled_nodes if r['status_evidence']['top_option_share'] < 0.6])} "
             f"of the {n(len(settled_nodes))} settled decisions have a leading option below "
             f"60% of their works",
             len([r for r in settled_nodes if r["status_evidence"]["top_option_share"] < 0.6]),
             "decisions", "synthesis-nodes5/nodes.jsonl",
             "count(status == 'settled' and status_evidence.top_option_share < 0.6)",
             "synthesis-nodes5", L_ABS, denominator=len(settled_nodes)))
    add(fact("F-243",
             f"{len([r for r in settled_nodes if r['status_evidence']['top_option_share'] == 0.5])} "
             f"of the {n(len(settled_nodes))} settled decisions sit exactly at the 50% "
             f"threshold",
             len([r for r in settled_nodes if r["status_evidence"]["top_option_share"] == 0.5]),
             "decisions", "synthesis-nodes5/nodes.jsonl",
             "count(status == 'settled' and status_evidence.top_option_share == 0.5)",
             "synthesis-nodes5", L_ABS, denominator=len(settled_nodes)))
    widest = max(nodes, key=lambda r: len(r["fields"]["option"]))
    add(fact("F-244",
             f"The decision with the most option rows has a leading option held by "
             f"{widest['status_evidence']['top_option_share']:.1%} of its works",
             round(widest["status_evidence"]["top_option_share"], 3), "ratio",
             "synthesis-nodes5/nodes.jsonl",
             "status_evidence.top_option_share of argmax(len(fields['option']))",
             "synthesis-nodes5", L_ABS))
    add(fact("F-245",
             f"That decision was synthesized in {widest['splits']} splits over "
             f"{widest['sub_batches']} sub-batches",
             widest["splits"], "splits", "synthesis-nodes5/nodes.jsonl",
             "splits of argmax(len(fields['option']))", "synthesis-nodes5", L_ABS))
    add(fact("F-246",
             f"That decision kept {widest['unmerged']} partial pairs unmerged",
             widest["unmerged"], "pairs", "synthesis-nodes5/nodes.jsonl",
             "unmerged of argmax(len(fields['option']))", "synthesis-nodes5", L_ABS))
    # F-721: how sensitive the status is to the option representation. The rule
    # above (status_of in synthesize_nodes.py) runs over the merged option rows;
    # running the same thresholds over the taxonomy's own option labels for the
    # same works gives a second status per node. Thin nodes are excluded because
    # their status is a work count, not a share.
    def _status_over_labels(opts: dict) -> str:
        works: set = set()
        for ws in opts.values():
            works.update(ws)
        shares = sorted((len(set(ws)) for ws in opts.values()), reverse=True)
        f1 = shares[0] / len(works) if works and shares else 0.0
        f2 = shares[1] / len(works) if works and len(shares) > 1 else 0.0
        return ("settled" if f1 >= 0.5 else
                "contested" if f1 >= 0.25 and f2 >= 0.25 else "open")
    non_thin = [r for r in nodes if r["status"] != "thin"]
    status_agree = sum(
        1 for r in non_thin
        if _status_over_labels(tax[r["theme"]][r["decision"]]) == r["status"])
    add(fact("F-721",
             f"For {n(status_agree)} of the {n(len(non_thin))} non-thin decisions "
             f"({ratio(status_agree, len(non_thin)):.1%}), the status computed over the "
             f"merged option rows agrees with the status computed over the taxonomy's "
             f"own option labels",
             status_agree, "decisions", "synthesis-nodes5/nodes.jsonl + taxonomy5/taxonomy.json",
             "count over non-thin nodes of status == status_of-thresholds (settled top "
             "share >= 0.5; contested top two >= 0.25; else open) applied to the "
             "taxonomy option labels' distinct work ids for the same decision",
             "synthesis-nodes5", L_ABS, denominator=len(non_thin)))
    add(fact("F-723",
             f"{n(len(non_thin))} of the {n(len(nodes))} decisions are non-thin, placed by "
             f"three or more works",
             len(non_thin), "decisions", "synthesis-nodes5/nodes.jsonl",
             "count(status != 'thin'); the denominator of F-721", "synthesis-nodes5", L_ABS,
             denominator=len(nodes)))
    for i, f in enumerate(SYNTH_FIELDS):
        add(fact(f"F-{230 + i:03d}",
                 f"The synthesis records {n(sum(len(r['fields'][f]) for r in nodes))} "
                 f"{f.replace('_', ' ')} statements, each attributed to work ids",
                 sum(len(r["fields"][f]) for r in nodes), "statements",
                 "synthesis-nodes5/nodes.jsonl",
                 f"sum(len(fields['{f}'])) over nodes", "synthesis-nodes5", L_ABS,
                 denominator=len(nodes)))
    add(fact("F-240",
             f"{n(len(synth_cited))} distinct works are cited by at least one synthesis "
             f"statement",
             len(synth_cited), "works",
             "synthesis-nodes5/nodes.jsonl + taxonomy5/taxonomy.json",
             f"distinct work_ids over every field row ({len(synth_cited)}) against the "
             f"{len(cited)} works the taxonomy places; a funnel transition, both operands "
             f"named", "synthesis-nodes5", L_ABS, denominator=len(cited)))
    add(fact("F-241",
             f"The synthesized decisions span all {len(set(r['theme'] for r in nodes))} themes",
             len(set(r["theme"] for r in nodes)), "themes",
             "synthesis-nodes5/nodes.jsonl",
             "distinct theme values", "synthesis-nodes5", L_ABS, denominator=len(tax)))

    # ------------------------------------------------------------ deep dives
    f8 = s.stage8()
    t8 = f8["totals"]
    themes8 = f8["themes"]
    floor = f8["agreement_min_oa"]
    # A work sampled under two themes is two readings of one work: both units are
    # true and they are not interchangeable, so each is its own fact.
    sample = json.loads((STORE / "deep-dives" / "sample.json").read_text(encoding="utf-8"))
    distinct_read = len(set(w["id"] for t in sample["themes"].values()
                            for lst in t["selected"].values() for w in lst))
    fetch_status = json.loads(
        (STORE / "deep-dives" / "fetch-status.json").read_text(encoding="utf-8"))
    unreachable = sum(1 for v in fetch_status.values()
                      if not v.startswith(("ok", "cached")))
    elig = [r for r in themes8.values() if r["eligible"] and r["compared"]]
    below = [r for r in themes8.values() if not r["eligible"]]
    below_c = {k: sum(r[k] for r in below)
               for k in ("compared", "agree", "overclaimed", "undersold")}
    strata = {}
    for st in ("seminal", "frontier", "typical"):
        strata[st] = (sum(r["by_stratum"][st]["n"] for r in themes8.values()),
                      sum(r["by_stratum"][st]["agree"] for r in themes8.values()))
    abstract_origin = 0
    disagreements = 0
    for th in themes8:
        p = STORE / "deep-dives" / "compare" / f"{slug(th)}.jsonl"
        if not p.exists():
            continue
        for line in p.open(encoding="utf-8"):
            if not line.strip():
                continue
            c = json.loads(line)
            if c.get("agrees"):
                continue
            disagreements += 1
            if "abstract" in (c.get("where") or "").lower():
                abstract_origin += 1

    add(fact("F-280",
             f"{t8['sampled']} theme-work readings were sampled, up to "
             f"{sample.get('per_stratum', 3)} works per theme per stratum",
             t8["sampled"], "readings", "deep-dives/sample.json",
             "sum(len(selected[stratum])) over themes", "deep-dives", L_FULL))
    multi = Counter(w["id"] for t in sample["themes"].values()
                    for lst in t["selected"].values() for w in lst)
    n_multi = sum(1 for c in multi.values() if c > 1)
    add(fact("F-281",
             f"Those {t8['sampled']} readings cover {distinct_read} distinct papers; "
             f"{n_multi} papers were sampled under more than one theme and read once "
             f"for each",
             distinct_read, "papers", "deep-dives/sample.json",
             "distinct ids over the selections", "deep-dives", L_FULL,
             denominator=t8["sampled"]))
    add(fact("F-308",
             f"{n_multi} of the {distinct_read} distinct papers were sampled under more "
             f"than one theme",
             n_multi, "papers", "deep-dives/sample.json",
             "count of ids selected under two or more themes", "deep-dives", L_MECH,
             denominator=distinct_read))
    add(fact("F-282",
             f"{t8['read']} of the {t8['sampled']} sampled readings were completed and "
             f"{t8['compared']} were compared against the sealed abstract extraction",
             t8["compared"], "readings", "deep-dives/reads/*.jsonl + compare/*.jsonl",
             "count of sampled ids carrying both a reading and a comparison record",
             "deep-dives", L_FULL, denominator=t8["sampled"]))
    add(fact("F-283",
             f"{t8['agree']} of the {t8['compared']} compared readings agree with the "
             f"abstract-level extraction",
             t8["agree"], "readings", "deep-dives/compare/*.jsonl",
             "count(agrees=true)", "deep-dives", L_FULL, denominator=t8["compared"]))
    add(fact("F-284",
             f"Agreement over all {t8['compared']} compared readings is "
             f"{ratio(t8['agree'], t8['compared']):.1%}",
             ratio(t8["agree"], t8["compared"]), "ratio", "deep-dives/compare/*.jsonl",
             f"{t8['agree']} agreeing / {t8['compared']} compared; this pools themes "
             f"below the {floor}-work open-access floor, so the theme-eligible figure "
             f"F-289 is the one a per-theme claim rests on",
             "deep-dives", L_FULL, denominator=t8["compared"]))
    add(fact("F-285",
             f"{t8['disagree']} of the {t8['compared']} compared readings disagree",
             t8["disagree"], "readings", "deep-dives/compare/*.jsonl",
             "count(agrees=false)", "deep-dives", L_FULL, denominator=t8["compared"]))
    add(fact("F-286",
             f"{t8['overclaimed']} of the {t8['disagree']} disagreements run in the "
             f"overclaimed direction: the abstract-level extraction asserts more than "
             f"the body supports",
             t8["overclaimed"], "readings", "deep-dives/compare/*.jsonl",
             "count(direction='overclaimed')", "deep-dives", L_FULL,
             denominator=t8["disagree"]))
    add(fact("F-287",
             f"{t8['undersold']} of the {t8['disagree']} disagreements run in the "
             f"undersold direction: the body holds a result the abstract-level "
             f"extraction lacks",
             t8["undersold"], "readings", "deep-dives/compare/*.jsonl",
             "count(direction='undersold')", "deep-dives", L_FULL,
             denominator=t8["disagree"]))
    add(fact("F-288",
             f"{t8['material']} of the {t8['disagree']} disagreements are material and "
             f"{t8['minor']} are minor",
             t8["material"], "readings", "deep-dives/compare/*.jsonl",
             "count(severity='material')", "deep-dives", L_FULL,
             denominator=t8["disagree"]))
    add(fact("F-289",
             f"Pooled over the {t8['eligible_themes']} themes whose open-access pool "
             f"reaches {floor} works, agreement is "
             f"{t8['pooled_agreement_eligible']:.1%}",
             t8["pooled_agreement_eligible"], "ratio",
             "deep-dives/compare/*.jsonl + deep-dives/sample.json",
             f"{sum(r['agree'] for r in elig)} agreeing / "
             f"{sum(r['compared'] for r in elig)} compared, over eligible themes only",
             "deep-dives", L_FULL, denominator=sum(r["compared"] for r in elig)))
    add(fact("F-309",
             f"{sum(r['agree'] for r in elig)} of the {sum(r['compared'] for r in elig)} "
             f"readings in the eligible themes agree with the abstract-level extraction",
             sum(r["agree"] for r in elig), "readings",
             "deep-dives/compare/*.jsonl + deep-dives/sample.json",
             "count(agrees=true) over themes with oa_pool >= floor", "deep-dives", L_FULL,
             denominator=sum(r["compared"] for r in elig)))
    add(fact("F-310",
             f"The eligible themes hold {sum(r['compared'] for r in elig)} of the "
             f"{t8['compared']} compared readings",
             sum(r["compared"] for r in elig), "readings",
             "deep-dives/compare/*.jsonl + deep-dives/sample.json",
             "sum(compared) over themes with oa_pool >= floor", "deep-dives", L_FULL,
             denominator=t8["compared"]))
    add(fact("F-290",
             f"{t8['eligible_themes']} of the {len(themes8)} themes have an open-access "
             f"pool of at least {floor} works and so carry a reported percentage",
             t8["eligible_themes"], "themes", "deep-dives/sample.json",
             f"count(oa_pool >= {floor})", "deep-dives", L_FULL,
             denominator=len(themes8)))
    add(fact("F-291",
             f"{len(below)} themes fall below the floor and are reported as counts only",
             len(below), "themes", "deep-dives/sample.json",
             f"count(oa_pool < {floor})", "deep-dives", L_FULL, denominator=len(themes8)))
    add(fact("F-292",
             f"{sum(1 for r in themes8.values() if r['oa_pool'] == 0)} themes have no "
             f"open-access work at all and are reported as a coverage limit",
             sum(1 for r in themes8.values() if r["oa_pool"] == 0), "themes",
             "deep-dives/sample.json", "count(oa_pool == 0)", "deep-dives", L_FULL,
             denominator=len(themes8)))
    add(fact("F-722",
             f"The open-access reporting floor is {floor} works per theme: a theme's "
             f"agreement is reported as a percentage only when its open-access pool "
             f"reaches it",
             floor, "works", "deep-dives/sample.json",
             "the agreement_min_oa constant of the sampling rule, read from sample.json",
             "deep-dives", L_MECH))
    add(fact("F-293",
             f"The below-floor themes contribute {below_c['agree']} agreements over "
             f"{below_c['compared']} comparisons, reported without a percentage",
             below_c["agree"], "readings", "deep-dives/compare/*.jsonl",
             f"sum(agree) over themes with oa_pool < {floor}", "deep-dives", L_FULL,
             denominator=below_c["compared"]))
    add(fact("F-294",
             f"The below-floor themes contribute {below_c['overclaimed']} overclaimed and "
             f"{below_c['undersold']} undersold readings",
             below_c["overclaimed"], "readings", "deep-dives/compare/*.jsonl",
             f"sum(overclaimed) over themes with oa_pool < {floor}", "deep-dives",
             L_FULL, denominator=below_c["compared"]))
    add(fact("F-306",
             f"The below-floor themes contribute {below_c['compared']} compared readings",
             below_c["compared"], "readings", "deep-dives/compare/*.jsonl",
             f"sum(compared) over themes with oa_pool < {floor}", "deep-dives", L_FULL,
             denominator=t8["compared"]))
    add(fact("F-307",
             f"The below-floor themes contribute {below_c['undersold']} undersold readings",
             below_c["undersold"], "readings", "deep-dives/compare/*.jsonl",
             f"sum(undersold) over themes with oa_pool < {floor}", "deep-dives", L_FULL,
             denominator=below_c["compared"]))
    for i, st in enumerate(("seminal", "frontier", "typical")):
        cnt, agr = strata[st]
        add(fact(f"F-{303 + i:03d}",
                 f"{cnt} of the {t8['compared']} compared readings are in the {st} stratum",
                 cnt, "readings", "deep-dives/compare/*.jsonl + deep-dives/sample.json",
                 f"count(stratum='{st}') over compared readings", "deep-dives", L_FULL,
                 denominator=t8["compared"]))
        add(fact(f"F-{295 + i:03d}",
                 f"{agr} of the {cnt} {st} readings agree with the abstract-level "
                 f"extraction",
                 agr, "readings", "deep-dives/compare/*.jsonl + deep-dives/sample.json",
                 f"count(agrees=true, stratum='{st}')", "deep-dives", L_FULL,
                 denominator=cnt))
        add(fact(f"F-{298 + i:03d}",
                 f"The {st} stratum agrees {ratio(agr, cnt):.1%} of the time",
                 ratio(agr, cnt), "ratio",
                 "deep-dives/compare/*.jsonl + deep-dives/sample.json",
                 f"{agr} agreeing / {cnt} compared in the {st} stratum", "deep-dives",
                 L_FULL, denominator=cnt))
    add(fact("F-301",
             f"{abstract_origin} of the {disagreements} disagreements are traced in the "
             f"reader's own words to the paper's abstract rather than to the extraction "
             f"misreading it",
             abstract_origin, "readings", "deep-dives/compare/*.jsonl",
             "count of disagreement records whose `where` field mentions the abstract "
             "(case-insensitive)", "deep-dives", L_FULL, denominator=disagreements))
    backfilled = sum(len(v) for v in sample.get("backfilled", {}).values())
    add(fact("F-302",
             f"{unreachable} sampled works could not be retrieved by an automated "
             f"open-access request; {backfilled} were replaced by the next candidate in "
             f"the same stratum and {unreachable - backfilled} could not be, because the "
             f"theme's open-access pool held no further candidate",
             unreachable, "works", "deep-dives/fetch-status.json",
             "count of statuses that are neither 'ok' nor 'cached'", "deep-dives",
             L_MECH, denominator=len(fetch_status)))
    add(fact("F-316",
             f"{len(fetch_status)} distinct sampled works were attempted through automated "
             f"open-access retrieval",
             len(fetch_status), "works", "deep-dives/fetch-status.json",
             "count of entries in the fetch-status record", "deep-dives", L_MECH))
    add(fact("F-311",
             f"{backfilled} of the {unreachable} unreachable sampled works were replaced "
             f"by the next eligible candidate in the same stratum",
             backfilled, "works", "deep-dives/sample.json",
             "sum(len(backfilled[theme])) over themes", "deep-dives", L_MECH,
             denominator=unreachable))
    add(fact("F-312",
             f"{unreachable - backfilled} of the {unreachable} unreachable sampled works "
             f"were not replaced because the theme's open-access pool was exhausted",
             unreachable - backfilled, "works",
             "deep-dives/fetch-status.json + deep-dives/sample.json",
             "unreachable minus backfilled", "deep-dives", L_MECH,
             denominator=unreachable))
    orch = STORE / "deep-dives" / "reads" / "agent-control-flow-and-orchestration.jsonl"
    n_orch = sum(1 for ln in orch.open(encoding="utf-8") if ln.strip()) if orch.exists() else 0
    add(fact("F-313",
             f"{n_orch} full-text readings were made under the theme Agent Control Flow "
             f"and Orchestration",
             n_orch, "readings", "deep-dives/reads/agent-control-flow-and-orchestration.jsonl",
             "count of reading records in the theme file", "deep-dives", L_FULL,
             denominator=t8["read"]))
    # Budget matching in the read comparisons: a reading that held token, dollar or
    # latency budget equal across arms would say so in its setup or evidence fields.
    budget_re = _re.compile(r"budget|cost[- ]matched|compute[- ]matched|token[- ]matched|"
                            r"latency[- ]matched|matched (?:compute|cost|token)|"
                            r"equal (?:token|cost|compute)", _re.I)
    orch_recs = [json.loads(ln) for ln in orch.open(encoding="utf-8") if ln.strip()] if orch.exists() else []
    budget_matched = sum(1 for r in orch_recs if budget_re.search(json.dumps(r, ensure_ascii=False)))
    add(fact("F-314",
             f"{budget_matched} of the {n_orch} full-text readings under Agent Control Flow "
             f"and Orchestration report holding token, dollar or latency budget equal "
             f"across the arms they compare",
             budget_matched, "readings", "deep-dives/reads/agent-control-flow-and-orchestration.jsonl",
             "count of reading records in the theme file whose text matches a budget- or "
             "cost-matching term (case-insensitive)", "deep-dives", L_FULL,
             denominator=n_orch))

    for i, theme in enumerate(sorted(themes8)):
        r = themes8[theme]
        add(fact(f"F-{340 + i:03d}",
                 f"{n(r['oa_pool'])} of the {n(r['n_works'])} works under {theme} have a "
                 f"reachable open-access full text",
                 r["oa_pool"], "works", "deep-dives/sample.json",
                 f"oa_pool for the theme {theme!r}", "deep-dives", L_MECH,
                 denominator=r["n_works"]))
    for i, theme in enumerate(sorted(themes8)):
        r = themes8[theme]
        add(fact(f"F-{380 + i:03d}",
                 f"Under {theme}, {r['agree']} of {r['compared']} full-text readings "
                 f"agree with the abstract-level extraction",
                 r["agree"], "readings", "deep-dives/compare/*.jsonl",
                 f"count(agrees=true) / count(compared) for the theme {theme!r}",
                 "deep-dives", L_FULL, denominator=r["compared"]))
    for i, theme in enumerate(sorted(themes8)):
        r = themes8[theme]
        if r["agreement"] is None:
            continue          # below the open-access floor: counts only, no percentage
        add(fact(f"F-{420 + i:03d}",
                 f"Agreement under {theme} is {r['agreement']:.1%}",
                 r["agreement"], "ratio", "deep-dives/compare/*.jsonl",
                 f"{r['agree']} agreeing / {r['compared']} compared; reported because "
                 f"the theme's open-access pool ({r['oa_pool']}) reaches the floor of "
                 f"{floor}", "deep-dives", L_FULL, denominator=r["compared"]))

    # ------------------------------------------------- reader provenance (Stage 8)
    # deep-dives/readers.json attributes each reading record to the reader model
    # that wrote it (a transcript-level record; see its "method"). One of its
    # records is a superseded correction, so the facts count readings, not lines.
    reader_records = s.reader_records()
    by_model = Counter(r["reader_model"] for r in reader_records)
    add(fact("F-460",
             f"{len(by_model)} distinct reader models produced the {len(reader_records)} "
             f"Stage 8 readings",
             len(by_model), "models", "deep-dives/readers.json + deep-dives/reads/*.jsonl",
             "distinct reader_model over one record per (id, theme), the superseding "
             "reads line winning", "deep-dives", L_MECH,
             denominator=len(reader_records)))
    for i, (model, cnt) in enumerate(sorted(by_model.items(), key=lambda kv: (-kv[1], kv[0]))):
        add(fact(f"F-{461 + i:03d}",
                 f"{cnt} of the {len(reader_records)} readings were made by "
                 f"the reader model {model}",
                 cnt, "readings", "deep-dives/readers.json + deep-dives/reads/*.jsonl",
                 f"count(reader_model == {model!r}) over one record per (id, theme)",
                 "deep-dives", L_MECH, denominator=len(reader_records)))
    # How the reader models were spread over the themes: most themes were read
    # by one model end to end, a few by two.
    models_per_theme = defaultdict(set)
    for r in reader_records:
        models_per_theme[r["theme"]].add(r["reader_model"])
    n_themes_read = len(models_per_theme)
    single = sum(1 for v in models_per_theme.values() if len(v) == 1)
    mixed = sum(1 for v in models_per_theme.values() if len(v) == 2)
    add(fact("F-482",
             f"{single} of the {n_themes_read} themes read in full were read by a "
             f"single reader model",
             single, "themes", "deep-dives/readers.json + deep-dives/reads/*.jsonl",
             "count of themes with exactly 1 distinct reader_model over one record "
             "per (id, theme)", "deep-dives", L_MECH, denominator=n_themes_read))
    add(fact("F-483",
             f"{mixed} of the {n_themes_read} themes read in full were read by two "
             f"reader models",
             mixed, "themes", "deep-dives/readers.json + deep-dives/reads/*.jsonl",
             "count of themes with exactly 2 distinct reader_models over one record "
             "per (id, theme)", "deep-dives", L_MECH, denominator=n_themes_read))
    for i, theme in enumerate(sorted(t for t, v in models_per_theme.items() if len(v) > 1)):
        split = Counter(r["reader_model"] for r in reader_records if r["theme"] == theme)
        parts = ", ".join(f"{m} {n}" for m, n in sorted(split.items(), key=lambda kv: (-kv[1], kv[0])))
        add(fact(f"F-{484 + i:03d}",
                 f"The {sum(split.values())} readings under {theme} were split between "
                 f"two reader models ({parts})",
                 sum(split.values()), "readings",
                 "deep-dives/readers.json + deep-dives/reads/*.jsonl",
                 f"reader_model counts for the theme {theme!r} over one record per "
                 f"(id, theme)", "deep-dives", L_MECH,
                 denominator=len(reader_records)))
    # Agreement by reader model: compare records joined to readers.json on
    # (id, theme). One model per paper, so the spread is confounded with the
    # papers each model drew; it is reported as a spread, never as a ranking.
    who = {(r["id"], r["theme"]): r["reader_model"] for r in reader_records}
    by_reader = {}
    for th in themes8:
        p = STORE / "deep-dives" / "compare" / f"{slug(th)}.jsonl"
        if not p.exists():
            continue
        for line in p.open(encoding="utf-8"):
            if not line.strip():
                continue
            c = json.loads(line)
            m = who.get((c["id"], c["theme"]))
            if m is None:
                continue
            a, k = by_reader.get(m, (0, 0))
            by_reader[m] = (a + (1 if c.get("agrees") else 0), k + 1)
    for i, (model, (agr, cnt)) in enumerate(sorted(by_reader.items(),
                                                   key=lambda kv: (-kv[1][1], kv[0]))):
        add(fact(f"F-{464 + i:03d}",
                 f"Readings by {model} agree with the abstract-level extraction in "
                 f"{agr} of {cnt} cases ({ratio(agr, cnt):.1%})",
                 ratio(agr, cnt), "ratio", "deep-dives/compare/*.jsonl + deep-dives/readers.json",
                 f"{agr} agreeing / {cnt} compared among records whose reader_model is "
                 f"{model!r}; one model per paper, so the rate is confounded with the "
                 f"papers drawn", "deep-dives", L_FULL, denominator=cnt))
    # The compared-reading count behind each rate, printable beside it. It can differ
    # from the reader's record count (F-461..F-463): a superseded reading record is
    # kept in the store but has no comparison record.
    for i, (model, (agr, cnt)) in enumerate(sorted(by_reader.items(),
                                                   key=lambda kv: (-kv[1][1], kv[0]))):
        add(fact(f"F-{467 + i:03d}",
                 f"{cnt} compared readings were made by {model}",
                 cnt, "readings", "deep-dives/compare/*.jsonl + deep-dives/readers.json",
                 f"count of comparison records whose reading's reader_model is {model!r}",
                 "deep-dives", L_MECH))

    # ------------------------------------------- corpus by publication year
    years = s.publication_years()
    for i, year in enumerate(sorted(y for y in years if y != "unknown")):
        add(fact(f"F-{470 + i:03d}",
                 f"{n(years[year])} of the {n(sum(years.values()))} corpus works were "
                 f"published in {year}",
                 years[year], "works", "broad-manifest.jsonl + dedup5/survivors.json",
                 f"count(publication_date[:4] == {year!r}) over survivors", "dedup5",
                 L_MECH, denominator=sum(years.values())))
    recent = sum(v for y, v in years.items() if y != "unknown" and y >= "2025")
    add(fact("F-480",
             f"{n(recent)} of the {n(sum(years.values()))} corpus works were published in "
             f"2025 or 2026",
             recent, "works", "broad-manifest.jsonl + dedup5/survivors.json",
             "count(publication_date[:4] >= '2025') over survivors", "dedup5", L_MECH,
             denominator=sum(years.values())))
    add(fact("F-481",
             f"{ratio(recent, sum(years.values())):.1%} of the corpus works were "
             f"published in 2025 or 2026",
             ratio(recent, sum(years.values())), "ratio",
             "broad-manifest.jsonl + dedup5/survivors.json",
             "F-480 / corpus works", "dedup5", L_MECH))

    # --------------------------------------- declared full-text quotations
    # evidence/read-quotes.json is the one evidence file the paper writer edits:
    # each entry names a read work, a field of its reading record and the exact
    # substring quoted.  The fact holds the quote; --check fails it unless the
    # substring still appears verbatim in that field.
    reads = s.reads_by_work()
    titles = s.titles()
    for q in s.read_quotes():
        # A quote names the set its reading record belongs to: the stage-8 theme
        # samples by default, or a targeted set ("set": "aiwild"), whose records
        # live under deep-dives/targeted/<set>/reads/. A position field is
        # addressed as positions[<decision id>].<key>.
        tset = q.get("set")
        if tset:
            recs = [r for r in s.targeted_reads(tset) if r["id"] == q["work"]]
            rec = recs[0] if recs else None
            src_dir = f"deep-dives/targeted/{tset}/reads/*.jsonl"
        else:
            recs = [reads[q["work"]]] if q["work"] in reads else []
            rec = recs[0] if recs else None
            src_dir = "deep-dives/reads/*.jsonl"

        def field_of(r: dict, field: str) -> str:
            m = _re.fullmatch(r"positions\[(D-\d{4})\]\.(\w+)", field)
            if m:
                return " ".join(str(p.get(m.group(2), "")) for p in r.get("positions", [])
                                if p.get("decision_id") == m.group(1))
            return str(r.get(field, ""))

        present = any(q["quote"] in field_of(r, q["field"]) for r in recs)
        add(fact(q["id"],
                 f"{q['work']} ({titles.get(q['work']) or 'untitled' if rec else 'not a read work'}): "
                 f"{q.get('claim') or q['quote']}",
                 q["quote"] if present else None, "quotation",
                 f"{src_dir} [{q['work']}].{q['field']}",
                 f"verbatim substring of the reading record's {q['field']} field"
                 + ("" if present else " -- NOT FOUND in the record"),
                 f"targeted/{tset}" if tset else "deep-dives", L_FULL))

    # ------------------------------------------------- per-decision (Stage 7)
    # One pair of facts per decision, indexed by the decision id D-{i:04d}:
    # F-{1000+i} works placed there (taxonomy5, abstract depth) and F-{2200+i}
    # merged option rows in its synthesis node (a row count: in the 11 nodes
    # with unmerged partial pairs a row is not one distinct position).
    for i, d in enumerate(s.decisions(), start=1):
        node = d["node"]
        add(fact(f"F-{1000 + i}",
                 f"{n(len(d['works']))} works are placed at {d['id']} "
                 f"({d['theme']}: {d['decision']})",
                 len(d["works"]), "works", "taxonomy5/taxonomy.json + taxonomy5/groups.json",
                 f"distinct work ids under the decision {d['id']} in groups.json order",
                 "taxonomy5", L_ABS, denominator=len(cited)))
        add(fact(f"F-{2200 + i}",
                 f"The synthesis node of {d['id']} holds {len(node['fields']['option'])} "
                 f"merged option rows and is {node['status']}"
                 + (" (unmerged partial pairs: a row is not one distinct position)"
                    if node["unmerged"] else ""),
                 len(node["fields"]["option"]), "option rows",
                 "synthesis-nodes5/nodes.jsonl",
                 f"len(fields.option) for the node of {d['id']}; status = {node['status']}",
                 "synthesis-nodes5", L_ABS))

    # ------------------------------------------------- the safety part of the map
    # Status counts for the safety themes: F-320..F-339.
    # Abstract-depth measurement rates for the safety-facing screening categories:
    # F-990..F-999 (works, over the admitted distinct works).
    SAFETY_THEMES = ("Safety, Security, and Compliance", "Human Oversight and Interaction",
                     "Output Validation and Safety")
    decs_all = s.decisions()
    for ti, theme in enumerate(SAFETY_THEMES):
        td = [d for d in decs_all if d["theme"] == theme]
        works_t = set().union(*(set(d["works"]) for d in td)) if td else set()
        base = 320 + 5 * ti
        add(fact(f"F-{base}", f"{theme} holds {len(td)} decisions",
                 len(td), "decisions", "taxonomy5/groups.json",
                 f"count(decisions under the theme {theme!r})", "taxonomy5", L_ABS,
                 denominator=len(decs_all)))
        for k, st in enumerate(("settled", "contested", "open", "thin")):
            cnt = sum(1 for d in td if d["node"]["status"] == st)
            add(fact(f"F-{base + 1 + k}",
                     f"{cnt} of the {len(td)} decisions under {theme} are {st}",
                     cnt, "decisions", "synthesis-nodes5/nodes.jsonl",
                     f"count(status == {st!r}) among the theme's decisions", "synthesis-nodes5",
                     L_ABS, denominator=len(td)))
    safety_dec = [d for d in decs_all if d["theme"] in SAFETY_THEMES]
    safety_works = set().union(*(set(d["works"]) for d in safety_dec))
    add(fact("F-335", f"The three safety-facing themes together hold {len(safety_dec)} decisions",
             len(safety_dec), "decisions", "taxonomy5/groups.json",
             "count(decisions under Safety, Security, and Compliance; Human Oversight and "
             "Interaction; Output Validation and Safety)", "taxonomy5", L_ABS,
             denominator=len(decs_all)))
    add(fact("F-336", f"{n(len(safety_works))} distinct works are placed under the three "
             f"safety-facing themes", len(safety_works), "works", "taxonomy5/taxonomy.json",
             "distinct work ids under the three themes", "taxonomy5", L_ABS))
    ssc = [d for d in decs_all if d["theme"] == SAFETY_THEMES[0]]
    ssc_settled_works = set().union(*(set(d["works"]) for d in ssc if d["node"]["status"] == "settled")) if ssc else set()
    add(fact("F-337", f"{len(ssc_settled_works)} distinct works carry the settled decisions of "
             f"Safety, Security, and Compliance", len(ssc_settled_works), "works",
             "taxonomy5/taxonomy.json + synthesis-nodes5/nodes.jsonl",
             "distinct work ids under the theme's settled decisions", "taxonomy5", L_ABS))
    ssc_open = sorted((d for d in ssc if d["node"]["status"] == "open"),
                      key=lambda d: -len(d["works"]))
    add(fact("F-338", f"The three largest open decisions of Safety, Security, and Compliance "
             f"together carry {len(set().union(*(set(d['works']) for d in ssc_open[:3])))} "
             f"distinct works",
             len(set().union(*(set(d["works"]) for d in ssc_open[:3]))), "works",
             "taxonomy5/taxonomy.json + synthesis-nodes5/nodes.jsonl",
             "distinct work ids under the three open decisions with most works", "taxonomy5",
             L_ABS))
    # Screening-level measurement rates over distinct admitted works, by category.
    surv_ids = s.survivors()
    kept_w = [r for r in s.kept() if r["id"] in surv_ids]
    ev_all = [r for r in kept_w if r["has_evaluation"]]
    ctrl_all = [r for r in ev_all if r["controls"]]
    add(fact("F-990", f"{n(len(ctrl_all))} of the {n(len(kept_w))} admitted distinct works report "
             f"an evaluation with a named control in the abstract",
             len(ctrl_all), "works", "screening5/rows.jsonl + dedup5/survivors.json",
             "count(has_evaluation and controls != []) over the survivors' records",
             "screening5", L_ABS, denominator=len(kept_w)))
    add(fact("F-991", f"The share of admitted distinct works reporting a controlled evaluation "
             f"in the abstract is {ratio(len(ctrl_all), len(kept_w)):.1%}",
             ratio(len(ctrl_all), len(kept_w)), "ratio",
             "screening5/rows.jsonl + dedup5/survivors.json",
             f"{len(ctrl_all)} / {len(kept_w)}", "screening5", L_ABS, denominator=len(kept_w)))
    for k, key in enumerate(("A1", "H", "A2")):
        cw = [r for r in kept_w if key in r["categories"]]
        cc = [r for r in cw if r["has_evaluation"] and r["controls"]]
        add(fact(f"F-{992 + 2 * k}",
                 f"{n(len(cc))} of the {n(len(cw))} admitted distinct works touching "
                 f"{CATEGORY_NAMES[key]} report an evaluation with a named control in the abstract",
                 len(cc), "works", "screening5/rows.jsonl + dedup5/survivors.json",
                 f"count(has_evaluation and controls != []) among survivors with '{key}' in "
                 f"categories", "screening5", L_ABS, denominator=len(cw)))
        add(fact(f"F-{993 + 2 * k}",
                 f"The share of works touching {CATEGORY_NAMES[key]} that report a controlled "
                 f"evaluation in the abstract is {ratio(len(cc), len(cw)):.1%}",
                 ratio(len(cc), len(cw)), "ratio",
                 "screening5/rows.jsonl + dedup5/survivors.json",
                 f"{len(cc)} / {len(cw)}", "screening5", L_ABS, denominator=len(cw)))
    # The evidence-statement classes restricted to the safety-facing themes.
    def mva_theme(theme: str) -> Counter:
        rows_t = [r for x in s.nodes() if x["theme"] == theme
                  for r in x["fields"].get("measured_vs_asserted", [])]
        c = Counter()
        for r in rows_t:
            t = r["text"].lower()
            hits = [k for k, phrase in (("with", "measured with a control"),
                                        ("without", "measured without a control"),
                                        ("asserted", "asserted"))
                    if (phrase in t if k != "asserted" else _re.search(r"\basserted\b", t))]
            c[hits[0] if len(hits) == 1 else "mixed"] += 1
        c["total"] = len(rows_t)
        return c
    for k, theme in enumerate(SAFETY_THEMES[:2]):
        c = mva_theme(theme)
        classified = c["with"] + c["without"] + c["asserted"]
        # F-998/F-999 for Safety, Security, and Compliance; F-339 and F-319 hold
        # Human Oversight and Interaction. F-3533/F-3534 (appended at the end
        # of build()) carry the classified totals themselves as fact ids so the
        # body can print them.
        ids = ("F-998", "F-999") if k == 0 else ("F-339", "F-319")
        add(fact(ids[0], f"{n(c['with'])} of the {n(classified)} classified measured-versus-"
                 f"asserted statements under {theme} record the position as measured with a control",
                 c["with"], "statements", "synthesis-nodes5/nodes.jsonl (fields.measured_vs_asserted)",
                 f"rows under the theme whose text carries only 'measured with a control'; "
                 f"{c['mixed']} mixed rows excluded", "synthesis-nodes5", L_ABS,
                 denominator=classified))
        add(fact(ids[1], f"{n(c['asserted'])} of the {n(classified)} classified measured-versus-"
                 f"asserted statements under {theme} record the position as asserted",
                 c["asserted"], "statements", "synthesis-nodes5/nodes.jsonl (fields.measured_vs_asserted)",
                 f"rows under the theme whose text carries only 'asserted'; {c['mixed']} mixed "
                 f"rows excluded", "synthesis-nodes5", L_ABS, denominator=classified))

    # ------------------------------------------------- targeted safety census
    # A question-driven full-text census over the safety part of the decision
    # map: four questions, sixteen decisions, every reachable open-access work
    # carrying one of them read end to end under evidence/aiwild-census-protocol.md.
    # Figures come from search/aiwild_report.py, which only reads
    # deep-dives/targeted/aiwild/. Totals F-900..F-928; per question
    # F-930+10q (pool and evidence) and F-970+5q (comparison); per decision
    # F-3400+8j in QUESTIONS order. A count over what the reading records found
    # is full-text licensed; a pool size is mechanical; the works carrying a
    # decision is an abstract-depth count.
    aw = s.aiwild()
    T = aw["totals"]
    AW_SRC = "deep-dives/targeted/aiwild/{manifests,reads,compare}/*"
    U_AW = "targeted/aiwild"

    def awf(fid, claim, value, unit, derivation, lic, den=None):
        add(fact(fid, claim, value, unit, AW_SRC, derivation, U_AW, lic, denominator=den))

    awf("F-900", f"{n(T['carrying_works'])} distinct works carry at least one of the "
        f"{T['decisions']} decisions the census examines, under each question's option scope",
        T["carrying_works"], "works",
        "union over the census decisions of the works under the options in scope "
        "(every option; the leading merged option; the options about humans)", L_ABS)
    awf("F-901", f"The census examines {T['decisions']} decisions",
        T["decisions"], "decisions", "len of the decision ids across QUESTIONS", L_MECH)
    awf("F-902", f"The census asks {T['questions']} questions",
        T["questions"], "questions", "len(QUESTIONS)", L_MECH)
    awf("F-903", f"{T['oa_works']} of the {n(T['carrying_works'])} carrying works have an "
        f"open-access full text on record",
        T["oa_works"], "works", "distinct works across the four manifests, readable and "
        "unreachable together", L_MECH, T["carrying_works"])
    awf("F-904", f"{T['readable_works']} of the {T['oa_works']} open-access works were fetched "
        f"and readable", T["readable_works"], "works",
        "distinct works listed in manifests/*.json works", L_MECH, T["oa_works"])
    awf("F-905", f"{T['unreadable_works']} of the {T['oa_works']} open-access works could not "
        f"be fetched", T["unreadable_works"], "works",
        "distinct works listed in manifests/*.json unreadable", L_MECH, T["oa_works"])
    awf("F-906", f"{T['read_works']} works were read in full for the census",
        T["read_works"], "works", "distinct work ids across reads/*.jsonl", L_MECH)
    awf("F-907", f"The census holds {T['records']} reading records; a work in two questions "
        f"is read once per question", T["records"], "readings",
        "reading records across reads/*.jsonl", L_MECH)
    awf("F-908", f"The reading records take {T['positions']} positions on the census decisions",
        T["positions"], "positions",
        "positions whose decision the manifest lists for that work in that question", L_FULL)
    awf("F-909", f"{T['evidence']['measured-with-control']} of the {T['positions']} positions "
        f"are measured against a control", T["evidence"]["measured-with-control"], "positions",
        "count(evidence == measured-with-control)", L_FULL, T["positions"])
    awf("F-910", f"{T['evidence']['measured-no-control']} of the {T['positions']} positions "
        f"are measured without a control", T["evidence"]["measured-no-control"], "positions",
        "count(evidence == measured-no-control)", L_FULL, T["positions"])
    awf("F-911", f"{T['evidence']['asserted']} of the {T['positions']} positions are asserted, "
        f"with no measurement", T["evidence"]["asserted"], "positions",
        "count(evidence == asserted)", L_FULL, T["positions"])
    awf("F-912", f"The share of positions measured against a control is "
        f"{ratio(T['evidence']['measured-with-control'], T['positions']):.1%}",
        ratio(T["evidence"]["measured-with-control"], T["positions"]), "ratio",
        f"{T['evidence']['measured-with-control']} / {T['positions']}", L_FULL, T["positions"])
    awf("F-913", f"{T['cost_any']} of the {T['positions']} positions report what the safety "
        f"mechanism costs in utility, latency, tokens or dollars", T["cost_any"], "positions",
        "count(cost_reported != none)", L_FULL, T["positions"])
    for k, key in enumerate(("utility", "latency", "tokens-or-dollars", "none")):
        awf(f"F-{914 + k}", f"{T['cost'][key]} of the {T['positions']} positions report "
            + ("no cost at all" if key == "none" else f"a cost in {key.replace('-', ' ')}"),
            T["cost"][key], "positions", f"count(cost_reported == {key})", L_FULL, T["positions"])
    awf("F-918", f"The share of positions reporting a cost is "
        f"{ratio(T['cost_any'], T['positions']):.1%}", ratio(T["cost_any"], T["positions"]),
        "ratio", f"{T['cost_any']} / {T['positions']}", L_FULL, T["positions"])
    awf("F-919", f"In {T['placement_holds']} of the {T['compared']} comparisons the full text "
        f"supports the work's placement on the map", T["placement_holds"], "readings",
        "count(placement_holds == true) over compare/*.jsonl", L_FULL, T["compared"])
    awf("F-920", f"In {T['placement_fails']} of the {T['compared']} comparisons the full text "
        f"does not support the placement", T["placement_fails"], "readings",
        "count(placement_holds == false)", L_FULL, T["compared"])
    awf("F-921", f"In {T['screening_holds']} of the {T['compared']} comparisons the abstract-"
        f"level evidence class holds against the full text", T["screening_holds"], "readings",
        "count(screening_evidence_holds == true)", L_FULL, T["compared"])
    awf("F-922", f"In {T['screening_fails']} of the {T['compared']} comparisons the abstract-"
        f"level evidence class does not hold", T["screening_fails"], "readings",
        "count(screening_evidence_holds == false)", L_FULL, T["compared"])
    awf("F-923", f"{T['direction']['undersold']} of the {T['screening_fails']} evidence-class "
        f"disagreements undersold the work: the full text measures more than the abstract said",
        T["direction"]["undersold"], "readings",
        "direction stated in the comparison note of a failing record", L_FULL, T["screening_fails"])
    awf("F-924", f"{T['direction']['overclaimed']} of the {T['screening_fails']} evidence-class "
        f"disagreements overclaimed: the abstract promised more than the full text measures",
        T["direction"]["overclaimed"], "readings",
        "direction stated in the comparison note of a failing record", L_FULL, T["screening_fails"])
    awf("F-925", f"The share of comparisons where the abstract-level evidence class holds is "
        f"{ratio(T['screening_holds'], T['compared']):.1%}",
        ratio(T["screening_holds"], T["compared"]), "ratio",
        f"{T['screening_holds']} / {T['compared']}", L_FULL, T["compared"])
    awf("F-926", f"{T['preprint_works']} of the {T['read_works']} works read are preprints",
        T["preprint_works"], "works",
        "peer_review_observed names a preprint server", L_FULL, T["read_works"])
    awf("F-927", f"The census readings were written by {T['reader_models']} distinct reader models",
        T["reader_models"], "models", "deep-dives/targeted/aiwild/readers.json by_model", L_MECH)
    awf("F-928", f"{T['extra_positions']} position on a decision outside its question was kept "
        f"in the record and not counted" if T["extra_positions"] == 1 else
        f"{T['extra_positions']} positions on decisions outside their question were kept in "
        f"the record and not counted", T["extra_positions"], "positions",
        "positions whose decision the manifest does not list for that work", L_MECH)
    awf("F-929", f"The share of comparisons where the placement holds is "
        f"{ratio(T['placement_holds'], T['compared']):.1%}",
        ratio(T["placement_holds"], T["compared"]), "ratio",
        f"{T['placement_holds']} / {T['compared']}", L_FULL, T["compared"])

    for qi, (q, b) in enumerate(aw["questions"].items()):
        base, base2 = 930 + 10 * qi, 970 + 5 * qi
        tag = f"under {q} ({b['title'].rstrip('?')})"
        awf(f"F-{base}", f"{b['works_carrying']} distinct works carry a decision {tag}",
            b["works_carrying"], "works", f"manifests/{q}.json n_works_carrying", L_ABS)
        awf(f"F-{base + 1}", f"{b['oa']} of the {b['works_carrying']} works {tag} have an "
            f"open-access full text", b["oa"], "works", f"manifests/{q}.json n_oa", L_MECH,
            b["works_carrying"])
        awf(f"F-{base + 2}", f"{b['readable']} of the {b['oa']} open-access works {tag} were "
            f"readable", b["readable"], "works", f"manifests/{q}.json n_readable", L_MECH, b["oa"])
        awf(f"F-{base + 3}", f"{len(b['unreadable'])} of the {b['oa']} open-access works {tag} "
            f"could not be fetched", len(b["unreadable"]), "works",
            f"manifests/{q}.json unreadable", L_MECH, b["oa"])
        awf(f"F-{base + 4}", f"{b['read_works']} works were read in full {tag}",
            b["read_works"], "works", f"distinct ids in reads/{q}*.jsonl", L_MECH)
        awf(f"F-{base + 5}", f"The readings {tag} take {b['positions']} positions",
            b["positions"], "positions", "positions on the manifest's decisions", L_FULL)
        awf(f"F-{base + 6}", f"{b['evidence']['measured-with-control']} of the {b['positions']} "
            f"positions {tag} are measured against a control",
            b["evidence"]["measured-with-control"], "positions",
            "count(evidence == measured-with-control)", L_FULL, b["positions"])
        awf(f"F-{base + 7}", f"{b['evidence']['measured-no-control']} of the {b['positions']} "
            f"positions {tag} are measured without a control",
            b["evidence"]["measured-no-control"], "positions",
            "count(evidence == measured-no-control)", L_FULL, b["positions"])
        awf(f"F-{base + 8}", f"{b['evidence']['asserted']} of the {b['positions']} positions "
            f"{tag} are asserted", b["evidence"]["asserted"], "positions",
            "count(evidence == asserted)", L_FULL, b["positions"])
        awf(f"F-{base + 9}", f"{b['cost_any']} of the {b['positions']} positions {tag} report "
            f"a cost", b["cost_any"], "positions", "count(cost_reported != none)", L_FULL,
            b["positions"])
        awf(f"F-{base2}", f"In {b['placement_holds']} of the {b['compared']} comparisons {tag} "
            f"the placement holds", b["placement_holds"], "readings",
            "count(placement_holds == true)", L_FULL, b["compared"])
        awf(f"F-{base2 + 1}", f"In {b['screening_holds']} of the {b['compared']} comparisons "
            f"{tag} the abstract-level evidence class holds", b["screening_holds"], "readings",
            "count(screening_evidence_holds == true)", L_FULL, b["compared"])
        awf(f"F-{base2 + 2}", f"{b['direction']['undersold']} of the {b['screening_fails']} "
            f"evidence-class disagreements {tag} undersold the work",
            b["direction"]["undersold"], "readings", "direction in the comparison note", L_FULL,
            b["screening_fails"])
        awf(f"F-{base2 + 3}", f"{b['direction']['overclaimed']} of the {b['screening_fails']} "
            f"evidence-class disagreements {tag} overclaimed",
            b["direction"]["overclaimed"], "readings", "direction in the comparison note", L_FULL,
            b["screening_fails"])
        awf(f"F-{base2 + 4}", f"The census holds {b['records']} reading records {tag}",
            b["records"], "readings", f"records in reads/{q}*.jsonl", L_MECH)

    for j, (did, d) in enumerate(aw["decisions"].items()):
        base = 3400 + 8 * j
        where = f"at {did} under {d['question']}"
        awf(f"F-{base}", f"{d['works_carrying']} works carry {did} ({d['decision']}) under the "
            f"question's option scope", d["works_carrying"], "works",
            f"works under the options in scope ({d['mode']}) for {did}", L_ABS)
        awf(f"F-{base + 1}", f"{d['oa']} of the {d['works_carrying']} works {where} have an "
            f"open-access full text", d["oa"], "works", "readable + unreachable in the manifest",
            L_MECH, d["works_carrying"])
        awf(f"F-{base + 2}", f"{d['readable']} of the {d['oa']} open-access works {where} were "
            f"readable", d["readable"], "works", "manifest works listing the decision", L_MECH,
            d["oa"])
        awf(f"F-{base + 3}", f"{d['read']} positions were read in full {where}", d["read"],
            "positions", "positions on the decision across the question's reading records",
            L_FULL)
        awf(f"F-{base + 4}", f"{d['evidence']['measured-with-control']} of the {d['read']} "
            f"positions {where} are measured against a control",
            d["evidence"]["measured-with-control"], "positions",
            "count(evidence == measured-with-control)", L_FULL, d["read"])
        awf(f"F-{base + 5}", f"{d['evidence']['measured-no-control']} of the {d['read']} "
            f"positions {where} are measured without a control",
            d["evidence"]["measured-no-control"], "positions",
            "count(evidence == measured-no-control)", L_FULL, d["read"])
        awf(f"F-{base + 6}", f"{d['evidence']['asserted']} of the {d['read']} positions {where} "
            f"are asserted", d["evidence"]["asserted"], "positions",
            "count(evidence == asserted)", L_FULL, d["read"])
        awf(f"F-{base + 7}", f"{d['cost_any']} of the {d['read']} positions {where} report a "
            f"cost", d["cost_any"], "positions", "count(cost_reported != none)", L_FULL, d["read"])

    by_model = T["by_model"] or {}
    for i, (model, cnt) in enumerate(sorted(by_model.items(), key=lambda kv: (-kv[1], kv[0]))):
        awf(f"F-{3528 + i}",
            f"{cnt} of the {T['records']} census reading records were written by "
            f"the reader model {model}",
            cnt, "readings",
            f"count of readers.json by_model[{model!r}]", L_MECH, T["records"])

    # F-3530+: appended targeted-census facts (new ids never reuse a number).
    # F-3530 counts the D-0507 positions under Q3 whose sealed placement check
    # failed (the full text does not support the option the map assigned).
    def _q3_d0507_placement_fails():
        d0507 = {r["id"] for r in s.targeted_reads("aiwild")
                 if any(p.get("decision_id") == "D-0507" for p in r.get("positions", []))}
        fails = 0
        cmp_dir = STORE / "deep-dives" / "targeted" / "aiwild" / "compare"
        for p in sorted(cmp_dir.glob("Q3*.jsonl")):
            for line in p.open(encoding="utf-8"):
                if not line.strip():
                    continue
                c = json.loads(line)
                if c.get("id") in d0507 and c.get("placement_holds") is False:
                    fails += 1
        return fails
    q3_fails = _q3_d0507_placement_fails()
    awf("F-3530", f"{q3_fails} of the 6 positions at D-0507 under Q3 come from "
        f"records whose sealed placement check failed", q3_fails, "readings",
        "count(placement_holds == false) over compare/Q3*.jsonl records taking a "
        "position at D-0507", L_FULL, 6)

    # F-3531/F-3532: failed sealed placement checks at D-0508 and D-0547 under
    # Q3, same derivation as F-3530 (the pools are 1 and 3 positions).
    def _q3_placement_fails(decision: str):
        ids = {r["id"] for r in s.targeted_reads("aiwild")
               if any(p.get("decision_id") == decision for p in r.get("positions", []))}
        fails = positions = 0
        cmp_dir = STORE / "deep-dives" / "targeted" / "aiwild" / "compare"
        for p in sorted(cmp_dir.glob("Q3*.jsonl")):
            for line in p.open(encoding="utf-8"):
                if not line.strip():
                    continue
                c = json.loads(line)
                if c.get("id") in ids:
                    positions += 1
                    if c.get("placement_holds") is False:
                        fails += 1
        return fails, positions
    for fid, dec in (("F-3531", "D-0508"), ("F-3532", "D-0547")):
        fails_d, positions_d = _q3_placement_fails(dec)
        awf(fid, f"{fails_d} of the {positions_d} positions at {dec} under Q3 come from "
            f"records whose sealed placement check failed", fails_d, "readings",
            f"count(placement_holds == false) over compare/Q3*.jsonl records taking a "
            f"position at {dec} (same derivation as F-3530)", L_FULL, positions_d)

    # F-3533/F-3534: the classified measured-versus-asserted statement totals
    # under the two census themes -- the denominator the F-998/F-999 and
    # F-339/F-319 claims already state. mva_theme is defined above with them.
    for fid, theme in (("F-3533", SAFETY_THEMES[0]), ("F-3534", SAFETY_THEMES[1])):
        c = mva_theme(theme)
        classified = c["with"] + c["without"] + c["asserted"]
        add(fact(fid, f"The synthesis records {n(classified)} classified measured-versus-"
                 f"asserted statements under {theme}",
                 classified, "statements",
                 "synthesis-nodes5/nodes.jsonl (fields.measured_vs_asserted)",
                 f"rows under the theme whose text carries exactly one of 'measured with a "
                 f"control', 'measured without a control', 'asserted'; {c['mixed']} mixed "
                 f"rows excluded", "synthesis-nodes5", L_ABS, denominator=c["total"]))

    # F-3535..F-3539: safety-specific derivations for the targeted census
    # revision (2026-09-05 owner feedback). Every one recomputes from frozen
    # store records; no existing value changes.
    # F-3535/F-3536: works placed under the core safety theme (and under the
    # three safety-facing themes together) that the broad manifest dates to
    # 2025 or 2026. Unit: works. Safety-scoped analogue of F-480.
    years_by_work: dict[str, str] = {}
    with (STORE / "broad-manifest.jsonl").open(encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                r = json.loads(line)
                years_by_work[r["id"]] = (r.get("publication_date") or "")[:4]
    core_works = set().union(*(set(d["works"]) for d in ssc)) if ssc else set()
    core_recent = sum(1 for w in core_works if years_by_work.get(w, "") >= "2025")
    add(fact("F-3535",
             f"{n(core_recent)} of the {n(len(core_works))} works placed under "
             f"Safety, Security, and Compliance were published in 2025 or 2026",
             core_recent, "works", "taxonomy5/taxonomy.json + broad-manifest.jsonl",
             "count(publication_date[:4] >= '2025') over the distinct work ids placed "
             "under Safety, Security, and Compliance", "taxonomy5", L_ABS,
             denominator=len(core_works)))
    safety_recent = sum(1 for w in safety_works if years_by_work.get(w, "") >= "2025")
    add(fact("F-3536",
             f"{n(safety_recent)} of the {n(len(safety_works))} works placed under the "
             f"three safety-facing themes were published in 2025 or 2026",
             safety_recent, "works", "taxonomy5/taxonomy.json + broad-manifest.jsonl",
             "count(publication_date[:4] >= '2025') over the distinct work ids placed "
             "under the three safety-facing themes", "taxonomy5", L_ABS,
             denominator=len(safety_works)))
    add(fact("F-3537",
             f"The share of works placed under the three safety-facing themes that were "
             f"published in 2025 or 2026 is {ratio(safety_recent, len(safety_works)):.1%}",
             ratio(safety_recent, len(safety_works)), "ratio",
             "taxonomy5/taxonomy.json + broad-manifest.jsonl",
             "F-3536 / F-336", "taxonomy5", L_ABS, denominator=len(safety_works)))
    # F-3538: distinct works carrying at least one thin decision of the
    # safety-facing themes. Unit: works. Abstract depth.
    thin_safety = [d for d in safety_dec if d["node"]["status"] == "thin"]
    thin_works = set().union(*(set(d["works"]) for d in thin_safety)) if thin_safety else set()
    add(fact("F-3538",
             f"{n(len(thin_works))} distinct works carry the {len(thin_safety)} thin "
             f"decisions of the safety-facing themes",
             len(thin_works), "works", "taxonomy5/taxonomy.json + synthesis-nodes5/nodes.jsonl",
             "distinct work ids under the theme's decisions with status 'thin'",
             "synthesis-nodes5", L_ABS, denominator=len(thin_safety)))
    # F-3539: distinct works with a full-text reading record under the
    # safety-facing themes, union of the first-stage theme reads and the
    # targeted census. Unit: works. Mechanical.
    stage_reads = set()
    for theme_slug in ("safety-security-and-compliance", "human-oversight-and-interaction",
                       "output-validation-and-safety"):
        p = STORE / "deep-dives" / "reads" / f"{theme_slug}.jsonl"
        if p.exists():
            for line in p.open(encoding="utf-8"):
                if line.strip():
                    stage_reads.add(json.loads(line)["id"])
    census_reads = {r["id"] for r in s.targeted_reads("aiwild")}
    safety_read = stage_reads | census_reads
    add(fact("F-3539",
             f"{len(safety_read)} distinct works appear in either the three safety-theme "
             f"first-stage reading files or the selected census reading records",
             len(safety_read), "works",
             "deep-dives/reads/{safety-security-and-compliance,human-oversight-and-"
             "interaction,output-validation-and-safety}.jsonl + deep-dives/targeted/"
             "aiwild/reads/*.jsonl",
             "distinct work ids over the three theme reading files union the census "
             "reading records", "deep-dives", L_MECH))

    # F-3555: the overlap of the two reading programs --- works with both a
    # first-stage theme record and a census record. Unit: works. Mechanical.
    add(fact("F-3555",
             f"{len(stage_reads & census_reads)} distinct works appear in both the three "
             f"safety-theme first-stage reading files and the selected census reading "
             f"records",
             len(stage_reads & census_reads), "works",
             "deep-dives/reads/{safety-security-and-compliance,human-oversight-and-"
             "interaction,output-validation-and-safety}.jsonl + deep-dives/targeted/"
             "aiwild/reads/*.jsonl",
             "distinct work ids in the intersection of the three theme reading files "
             "and the census reading records", "deep-dives", L_MECH))

    # F-3556: first-stage safety-theme records whose reader did not read the
    # document end to end (lines_read < lines_total). These two records still
    # carry a full-text reading record --- the body was read and named sections
    # were sampled --- but the reading was not complete, so the caption says
    # "partial" rather than "read end to end". Unit: records. Mechanical.
    stage_partial = []
    for theme_slug in ("safety-security-and-compliance", "human-oversight-and-interaction",
                       "output-validation-and-safety"):
        p = STORE / "deep-dives" / "reads" / f"{theme_slug}.jsonl"
        if p.exists():
            for line in p.open(encoding="utf-8"):
                if line.strip():
                    r = json.loads(line)
                    if (r.get("lines_read") is not None and r.get("lines_total") is not None
                            and r["lines_read"] < r["lines_total"]):
                        stage_partial.append(r["id"])
    add(fact("F-3556",
             f"{len(stage_partial)} first-stage safety-theme reading records are partial: "
             f"the record's lines_read is below its lines_total",
             len(stage_partial), "records",
             "deep-dives/reads/{safety-security-and-compliance,human-oversight-and-"
             "interaction,output-validation-and-safety}.jsonl",
             "count of records with lines_read < lines_total over the three safety-theme "
             "first-stage reading files", "deep-dives", L_MECH))

    # F-3540/F-3541: mapped answer rows, not work-decision positions and not
    # tested alternatives. Unit: option rows. Abstract depth.
    core_option_rows = sum(len(d["node"]["fields"]["option"]) for d in ssc)
    safety_option_rows = sum(len(d["node"]["fields"]["option"]) for d in safety_dec)
    add(fact("F-3540",
             f"The {len(ssc)} decisions under Safety, Security, and Compliance hold "
             f"{n(core_option_rows)} mapped option rows",
             core_option_rows, "option rows", "synthesis-nodes5/nodes.jsonl",
             "sum(len(fields.option)) over the theme's decisions; rows are not "
             "work-decision positions or verified tested alternatives",
             "synthesis-nodes5", L_ABS, denominator=len(ssc)))
    add(fact("F-3541",
             f"The {len(safety_dec)} decisions under the three safety-facing themes hold "
             f"{n(safety_option_rows)} mapped option rows",
             safety_option_rows, "option rows", "synthesis-nodes5/nodes.jsonl",
             "sum(len(fields.option)) over decisions in Safety, Security, and Compliance; "
             "Human Oversight and Interaction; and Output Validation and Safety; rows are "
             "not work-decision positions or verified tested alternatives",
             "synthesis-nodes5", L_ABS, denominator=len(safety_dec)))

    # F-3542: the combined open-access metadata pool. The three theme pools
    # overlap, so this is a distinct-work union rather than a sum. A PDF URL is
    # metadata and does not establish that retrieval or reading succeeded.
    deep_spec = importlib.util.spec_from_file_location(
        "_deep_sample", REPO / "search" / "sample_deep_dives.py")
    deep_sample = importlib.util.module_from_spec(deep_spec)
    deep_spec.loader.exec_module(deep_sample)
    with redirect_stdout(io.StringIO()):
        deep_meta = deep_sample.load_meta()
    safety_oa = {wid for wid in safety_works
                 if wid in deep_meta and deep_sample.oa_pdf(deep_meta[wid])}
    add(fact("F-3542",
             f"{n(len(safety_oa))} of the {n(len(safety_works))} distinct works placed "
             f"under the three safety-facing themes have open-access PDF metadata",
             len(safety_oa), "works",
             "taxonomy5/taxonomy.json + search/results/{*.json,facet-rows-2026-08-27.tar.gz} + "
             "{manifest.jsonl,anchor-gap/manifest.jsonl}",
             "distinct safety-theme work ids whose merged retrieval metadata passes "
             "search/sample_deep_dives.py::oa_pdf; the three theme sets are unioned",
             "deep-dives", L_MECH, denominator=len(safety_works)))

    # F-3543..F-3547: the first-stage safety-theme reading records and their
    # reader provenance. These exclude the later targeted census.
    safety_stage_records = [r for r in reader_records if r["theme"] in SAFETY_THEMES]
    safety_stage_works = {r["id"] for r in safety_stage_records}
    safety_stage_by_model = Counter(r["reader_model"] for r in safety_stage_records)
    stage_source = ("deep-dives/readers.json + deep-dives/reads/{safety-security-and-"
                    "compliance,human-oversight-and-interaction,output-validation-and-"
                    "safety}.jsonl")
    add(fact("F-3543",
             f"The three safety-theme first-stage reading files contain "
             f"{len(safety_stage_records)} theme-work reading records",
             len(safety_stage_records), "readings", stage_source,
             "count of surviving reader-provenance records whose theme is one of the "
             "three safety-facing themes; one record per (work id, theme); targeted "
             "census records excluded", "deep-dives", L_FULL))
    add(fact("F-3544",
             f"Those {len(safety_stage_records)} first-stage safety-theme readings cover "
             f"{len(safety_stage_works)} distinct works",
             len(safety_stage_works), "works", stage_source,
             "distinct work ids over the safety-only first-stage reader records; targeted "
             "census records excluded", "deep-dives", L_FULL,
             denominator=len(safety_stage_records)))
    add(fact("F-3545",
             f"{len(safety_stage_by_model)} reader models produced the "
             f"{len(safety_stage_records)} first-stage safety-theme reading records",
             len(safety_stage_by_model), "models", stage_source,
             "distinct reader_model over the safety-only first-stage reader records; "
             "targeted census records excluded", "deep-dives", L_MECH,
             denominator=len(safety_stage_records)))
    for i, (model, cnt) in enumerate(sorted(safety_stage_by_model.items(),
                                            key=lambda kv: (-kv[1], kv[0]))):
        add(fact(f"F-{3546 + i}",
                 f"{cnt} of the {len(safety_stage_records)} first-stage safety-theme "
                 f"reading records were written by the reader model {model}",
                 cnt, "readings", stage_source,
                 f"count(reader_model == {model!r}) over safety-only first-stage reader "
                 "records; targeted census records excluded", "deep-dives", L_MECH,
                 denominator=len(safety_stage_records)))

    # F-3548: core counterpart to F-3539. This is the explicit file union, not
    # every reading ever made under another theme for a safety-mapped work.
    core_stage_reads = {r["id"] for r in safety_stage_records
                        if r["theme"] == SAFETY_THEMES[0]}
    theme_by_decision = {d["id"]: d["theme"] for d in decs_all}
    core_census_reads = {
        r["id"] for r in s.targeted_reads("aiwild")
        if any(theme_by_decision.get(p.get("decision_id")) == SAFETY_THEMES[0]
               for p in r.get("positions", []))
    }
    core_read = core_stage_reads | core_census_reads
    add(fact("F-3548",
             f"{len(core_read)} distinct works appear in either the Safety, Security, and "
             f"Compliance first-stage reading file or the selected census reading records "
             f"for that theme",
             len(core_read), "works",
             "deep-dives/reads/safety-security-and-compliance.jsonl + deep-dives/targeted/"
             "aiwild/reads/*.jsonl",
             "distinct work ids over the core theme reading file union census reading "
             "records carrying a position on a core-theme decision", "deep-dives", L_MECH))

    # F-3549..F-3554: works placed under the three safety-facing themes by
    # publication year (2021..2026), the safety-scoped analogue of the corpus
    # year profile F-470..F-475. Unit: works. Source and derivation mirror
    # F-3536. The sum over this block equals F-336.
    for k, year in enumerate(range(2021, 2027)):
        cnt = sum(1 for w in safety_works if years_by_work.get(w, "") == str(year))
        add(fact(f"F-{3549 + k}",
                 f"{n(cnt)} of the {n(len(safety_works))} works placed under the "
                 f"three safety-facing themes were published in {year}",
                 cnt, "works", "taxonomy5/taxonomy.json + broad-manifest.jsonl",
                 f"count(publication_date[:4] == '{year}') over the distinct work ids "
                 f"placed under the three safety-facing themes", "taxonomy5", L_ABS,
                 denominator=len(safety_works)))

    # ------------------------------------------------- process (the system that ran)
    # The process account describes how the pipeline ran, not what it found:
    # batch counts, concurrency, wall time, the human
    # interventions on record, the review seats. These recompute from the store's
    # run logs and the repository's own review trail, so a writer can quote
    # them under the same rule as every other number.
    scr_log = (STORE / "screening5" / "run.log").read_text(encoding="utf-8")
    m_conc = _re.search(r"^screening (\d+) records at concurrency (\d+)", scr_log, _re.M)
    m_done = _re.search(r"^done in (\d+)s:", scr_log, _re.M)
    # abstract_screening.py resumes: its run log records the records still to do
    # when the final segment started, not the whole population. The whole
    # screening5 run covers every row of rows.jsonl; the log measures its last
    # resumed segment, so F-700 and F-701 say so.
    n_scr_rows = len(s.rows())
    add(fact("F-700",
             f"The final resumed segment of the screening run "
             f"({n(int(m_conc.group(1)))} of the {n(n_scr_rows)} screened records) "
             f"ran at a request concurrency of {m_conc.group(2)}",
             int(m_conc.group(2)), "concurrent requests", "screening5/run.log",
             "the 'screening N records at concurrency C' line of the run log, written "
             "for the records left when the run was last resumed; value = C; "
             "denominator = N; screened total = line count of screening5/rows.jsonl",
             "screening5", L_MECH, denominator=int(m_conc.group(1))))
    add(fact("F-701",
             f"That final segment completed in {n(int(m_done.group(1)))} seconds of "
             f"wall time ({int(m_done.group(1)) / 3600:.1f} hours)",
             int(m_done.group(1)), "seconds", "screening5/run.log",
             "the 'done in Ns' line of the run log, which times the last resumed segment "
             "only", "screening5", L_MECH))
    add(fact("F-724",
             f"The final resumed screening segment covered {n(int(m_conc.group(1)))} of "
             f"the {n(n_scr_rows)} screened records; earlier segments of the run are not "
             f"timed in the log",
             int(m_conc.group(1)), "records", "screening5/run.log",
             "N of the 'screening N records at concurrency C' line; denominator = line "
             "count of screening5/rows.jsonl", "screening5", L_MECH,
             denominator=n_scr_rows))
    tax_map = s._jsonl("taxonomy5/map.jsonl")
    add(fact("F-702",
             f"The taxonomy map stage ran {n(len(tax_map))} batches over "
             f"{n(sum(int(r['n']) for r in tax_map))} primary works",
             len(tax_map), "batches", "taxonomy5/map.jsonl",
             "line count; denominator = sum(n)", "taxonomy5", L_MECH,
             denominator=sum(int(r["n"]) for r in tax_map)))
    partials = s._jsonl("synthesis-nodes5/partials.jsonl")
    add(fact("F-703",
             f"The synthesis stage ran {n(len(partials))} partial-synthesis requests "
             f"over {n(sum(int(r['n']) for r in partials))} work-decision placements",
             len(partials), "requests", "synthesis-nodes5/partials.jsonl",
             "line count; denominator = sum(n)", "synthesis-nodes5", L_MECH,
             denominator=sum(int(r["n"]) for r in partials)))
    split_nodes = [x for x in nodes if x.get("splits", 0) > 0]
    add(fact("F-704",
             f"{len(split_nodes)} of the {n(len(nodes))} decisions had a synthesis "
             f"request refused for length and retried on a halved batch",
             len(split_nodes), "decisions", "synthesis-nodes5/nodes.jsonl",
             "count(splits > 0); `splits` counts halved-and-retried requests, not the "
             "routine division of a node's works into sub-batches (see F-729)",
             "synthesis-nodes5", L_MECH, denominator=len(nodes)))
    # Routine batching: a node whose works exceed the per-request batch is divided
    # into sub-batches and its partial answers merged in a second level. This is the
    # count the paper means by "split into sub-batches"; F-704 counts retries.
    batched = [x for x in nodes if int(x.get("sub_batches", 1)) > 1]
    add(fact("F-729",
             f"{len(batched)} of the {n(len(nodes))} decisions had their works divided "
             f"into sub-batches whose partial syntheses were merged in a second level",
             len(batched), "decisions", "synthesis-nodes5/nodes.jsonl",
             "count(sub_batches > 1); equals count(levels == 2)", "synthesis-nodes5",
             L_MECH, denominator=len(nodes)))
    # Stage wall times, read from the run logs' own "done in Ns" lines. Only these
    # five stages record a duration; the taxonomy map/canon/canon2/parent/consolidate
    # logs print ETA lines only, so they have no timing fact.
    def timed(fact_id: str, path: str, pattern: str, batch_pattern: str | None,
              claim_stage: str, unit_label: str, accounting: str):
        text = (STORE / path).read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        hit = next((i, m) for i, ln in enumerate(lines, 1)
                   for m in [_re.search(pattern, ln)] if m)
        secs = int(hit[1].group(1))
        batches = None
        if batch_pattern:
            bm = _re.findall(batch_pattern, text)
            batches = int(bm[-1])
        deriv = (f"the '{hit[1].group(0)}' line of {path} (line {hit[0]}); value = seconds"
                 + (f"; denominator = the batch count the log states "
                    f"({batches} {unit_label})" if batches else ""))
        add(fact(fact_id,
                 f"{claim_stage} took {n(secs)} seconds of wall time "
                 f"({secs / 3600:.1f} hours)" if secs >= 3600 else
                 f"{claim_stage} took {n(secs)} seconds of wall time",
                 secs, "seconds", path, deriv, accounting, L_MECH,
                 denominator=batches))

    timed("F-734", "synthesis-nodes5.log", r"sub-batch done in (\d+)s",
          r"(\d+) sub-batches to do",
          "The first-level synthesis pass over the 1,089 decisions", "sub-batches",
          "synthesis-nodes5")
    timed("F-735", "synthesis-nodes5/resplit-run.log", r"sub-batch done in (\d+)s",
          r"(\d+) sub-batches to do",
          "The resumed synthesis resplit pass", "sub-batches", "synthesis-nodes5")
    timed("F-736", "option-cluster.log", r"options done in (\d+)s",
          r"(\d+) option batches to judge",
          "The option-clustering stage", "option batches", "taxonomy5")
    timed("F-737", "subtheme.log", r"subtheme done in (\d+)s",
          r"(\d+) subtheme batches to induce",
          "The subtheme induction stage", "subtheme batches", "taxonomy5")

    # F-738..F-742: approximate hour/minute displays of the five timed stages
    # above, for prose readability (owner feedback 2026-09-05). Each value is
    # the display string itself, derived by rounding the canonical seconds of
    # the matching F-701/F-734..F-737 fact to the nearest minute. The recorded
    # seconds stay canonical and unchanged; these carry no new measurement.
    def hm(secs: int) -> str:
        minutes = round(secs / 60)
        h, m = divmod(minutes, 60)
        if h and m:
            return f"{h} h {m:02d} min"
        if h:
            return f"{h} h"
        return f"{m} min"

    HM_SPECS = [
        ("F-738", "F-701", "the final resumed screening segment"),
        ("F-739", "F-734", "the first-level synthesis pass"),
        ("F-740", "F-735", "the synthesis resplit pass"),
        ("F-741", "F-736", "the option-clustering stage"),
        ("F-742", "F-737", "the subtheme induction stage"),
    ]
    hm_values = {}
    for new_id, sec_id, stage in HM_SPECS:
        src = next(fx for fx in out if fx["id"] == sec_id)
        secs = int(src["value"])
        disp = hm(secs)
        hm_values[new_id] = disp
        add(fact(new_id,
                 f"{stage.capitalize()} took about {disp}, derived by rounding "
                 f"the recorded {n(secs)} seconds of wall time ({sec_id}) "
                 f"to the nearest minute",
                 disp, "approximate wall time", f"derived from {sec_id}",
                 f"round({secs} / 60) minutes, rendered as hours and minutes; "
                 f"scope and source are {sec_id}'s, unchanged",
                 src["accounting_unit"], L_MECH))


    # synthesis brief as "measured with a control", "measured without a control" or
    # "asserted". Rows are classified by which of the three phrases their text
    # carries; a row carrying two phrases or none is counted as mixed, never
    # assigned to one class.
    mva_rows = [r for x in nodes for r in x["fields"].get("measured_vs_asserted", [])]
    def mva_class(text: str) -> str:
        t = text.lower()
        hits = [k for k, phrase in (("with", "measured with a control"),
                                    ("without", "measured without a control"),
                                    ("asserted", "asserted"))
                if (phrase in t if k != "asserted" else _re.search(r"\basserted\b", t))]
        return hits[0] if len(hits) == 1 else "mixed"
    mva = Counter(mva_class(r["text"]) for r in mva_rows)
    mva_src = "synthesis-nodes5/nodes.jsonl (fields.measured_vs_asserted)"
    add(fact("F-725",
             f"{n(mva['with'])} of the {n(len(mva_rows))} measured-versus-asserted statements "
             f"record the position as measured with a control",
             mva["with"], "statements", mva_src,
             "count of rows whose text carries only the phrase 'measured with a control'",
             "synthesis-nodes5", L_ABS, denominator=len(mva_rows)))
    add(fact("F-726",
             f"{n(mva['without'])} of the {n(len(mva_rows))} measured-versus-asserted "
             f"statements record the position as measured without a control",
             mva["without"], "statements", mva_src,
             "count of rows whose text carries only the phrase 'measured without a control'",
             "synthesis-nodes5", L_ABS, denominator=len(mva_rows)))
    add(fact("F-727",
             f"{n(mva['asserted'])} of the {n(len(mva_rows))} measured-versus-asserted "
             f"statements record the position as asserted, with no measurement reported",
             mva["asserted"], "statements", mva_src,
             "count of rows whose text carries only the word 'asserted' among the three labels",
             "synthesis-nodes5", L_ABS, denominator=len(mva_rows)))
    add(fact("F-728",
             f"{mva['mixed']} of the {n(len(mva_rows))} measured-versus-asserted statements "
             f"carry two of the three labels or none and are counted in no class",
             mva["mixed"], "statements", mva_src,
             "count of rows whose text carries two of the three label phrases, or none",
             "synthesis-nodes5", L_ABS, denominator=len(mva_rows)))
    quarantine = s._jsonl("screening5/quarantine.jsonl")
    add(fact("F-705",
             f"{len(quarantine)} screening responses were quarantined by the validator "
             f"rather than repaired",
             len(quarantine), "responses", "screening5/quarantine.jsonl",
             "line count", "screening5", L_MECH))
    sealed = [p for p in (STORE / "deep-dives" / "sealed").iterdir() if p.suffix == ".json"]
    add(fact("F-706",
             f"{len(sealed)} per-theme abstract-level extractions were sealed; the reading "
             f"protocol opens a seal only after the theme's reading records are on disk",
             len(sealed), "files", "deep-dives/sealed/*.json",
             "count of .json files in the sealed directory; the order is the protocol's "
             "rule (evidence/stage8-reading-protocol.md), not recomputed here",
             "deep-dives", L_MECH))
    rec = process_record()
    # The documents these ten facts count are the authors' operating record and
    # are not distributed with the review package. `source` is therefore the
    # shipped record file and the key in it; `derivation` states the counting
    # rule that reviews/process_record.py applies to the documents where they
    # are present, and `facts.py --write` files the result in the record.
    sr = rec["standing_rules"]
    add(fact("F-707",
             f"{sr['interventions']} dated human interventions are on record in the "
             f"repository's standing rules",
             sr["interventions"], "interventions",
             "evidence/process-record.json (standing_rules.interventions)",
             "count of dated intervention entries in the project's standing rules, an "
             "operating document that is not distributed; the count is filed in the record "
             "by facts.py --write", "process", L_MECH))
    add(fact("F-708",
             f"Those interventions crystallized into {sr['rules']} numbered standing rules",
             sr["rules"], "rules", "evidence/process-record.json (standing_rules.rules)",
             "count of numbered rule headings in the project's standing rules, an operating "
             "document that is not distributed; the count is filed in the record by "
             "facts.py --write", "process", L_MECH))
    t17 = rec["reviews"]["full_manuscript"]
    add(fact("F-709",
             f"The recorded review process holds {t17['rounds']} review rounds",
             t17["rounds"], "rounds",
             "evidence/process-record.json (reviews.full_manuscript.rounds)",
             "filed count of round directories for the recorded review process",
             "process", L_MECH))
    add(fact("F-710",
             f"{t17['seats']} review seat reports were filed across those rounds",
             t17["seats"], "seats",
             "evidence/process-record.json (reviews.full_manuscript.seats)",
             "count of seat reports (files other than the round synthesis and the "
             "mechanical check) across the recorded review rounds",
             "process", L_MECH, denominator=t17["rounds"]))
    add(fact("F-711",
             f"The review seats were drawn from {t17['models']} distinct reviewer models",
             t17["models"], "models",
             "evidence/process-record.json (reviews.full_manuscript.models)",
             "distinct reviewer-model suffixes of the seat report filenames in the recorded "
             "review process", "process", L_MECH))
    add(fact("F-712",
             f"{t17['blockers']} blockers are recorded as accepted in the round syntheses",
             t17["blockers"], "blockers",
             "evidence/process-record.json (reviews.full_manuscript.blockers)",
             "count of 'B<n>.' blocker headings in the recorded round syntheses",
             "process", L_MECH, denominator=t17["rounds"]))
    # This paper's own review trail, counted the same way. A round counts only
    # once its synthesis exists, so the numbers are final when printed.
    t18 = rec["reviews"]["this_paper"]
    add(fact("F-730",
             f"This paper's own review trail holds {t18['rounds']} review rounds",
             t18["rounds"], "rounds",
             "evidence/process-record.json (reviews.this_paper.rounds)",
             "count of round directories that hold a synthesis in this paper's review "
             "trail; the seat reports are the authors' operating record and are not "
             "distributed; the count is filed in the record by facts.py --write",
             "process", L_MECH))
    add(fact("F-731",
             f"{t18['seats']} review seat reports were filed across this paper's rounds",
             t18["seats"], "seats",
             "evidence/process-record.json (reviews.this_paper.seats)",
             "count of seat reports (files other than the round synthesis and the "
             "mechanical check) across this paper's review rounds; the reports are not "
             "distributed; the count is filed in the record by facts.py --write",
             "process", L_MECH, denominator=t18["rounds"]))
    add(fact("F-732",
             f"This paper's review seats were drawn from {t18['models']} distinct reviewer models",
             t18["models"], "models",
             "evidence/process-record.json (reviews.this_paper.models)",
             "distinct reviewer-model suffixes of the seat report filenames in this paper's "
             "review trail; the reports are not distributed; the count is filed in the "
             "record by facts.py --write", "process", L_MECH))
    add(fact("F-733",
             f"{t18['blockers']} blockers are recorded as accepted in this paper's round syntheses",
             t18["blockers"], "blockers",
             "evidence/process-record.json (reviews.this_paper.blockers)",
             "count of 'B<n>.' blocker headings in this paper's round syntheses; the "
             "syntheses are not distributed; the count is filed in the record by "
             "facts.py --write", "process", L_MECH, denominator=t18["rounds"]))
    slot_713 = len(out)
    add(None)  # F-713 counts the finished table, so it is filled in last
    scripts = sorted((REPO / "search").glob("*.py"))
    add(fact("F-714",
             f"The pipeline directory holds {len(scripts)} Python scripts, live stages "
             f"and helpers together",
             len(scripts), "scripts", "search/*.py", "count of *.py files", "process", L_MECH))

    # The declared generation configuration, read from the call sites themselves:
    # every pipeline script that sends a request to the bulk model carries the
    # sampling parameters inline, and one fact per parameter requires them to be
    # identical across all of those sites. Context length and hardware are read
    # from pipeline/generation-config.md, the configuration of record.
    body_key = _re.compile(r'"temperature":\s*[\d.]+')   # a request-body literal, not a mention
    sites = {p: p.read_text(encoding="utf-8") for p in scripts if p.name != "facts.py"}
    sites = {p: src for p, src in sites.items() if body_key.search(src)}
    def declared(key: str, cast):
        vals = {cast(m.group(1)) for src in sites.values()
                for m in [_re.search(rf'"{key}":\s*([\d.]+)', src)] if m}
        if len(vals) != 1:
            sys.exit(f"{key} differs across the model call sites: {vals}")
        return vals.pop()
    add(fact("F-715",
             f"Every bulk-model call site samples at temperature {declared('temperature', float)}, "
             f"identical across the {len(sites)} scripts that call the model",
             declared("temperature", float), "temperature", "search/*.py",
             'the "temperature" value at every model call site, required identical; denominator = call-site scripts',
             "process", L_MECH, denominator=len(sites)))
    add(fact("F-716",
             f"Every bulk-model call site samples at top-p {declared('top_p', float)}",
             declared("top_p", float), "top-p", "search/*.py",
             'the "top_p" value at every model call site, required identical', "process", L_MECH))
    add(fact("F-717",
             f"Every bulk-model call site samples at top-k {declared('top_k', int)}",
             declared("top_k", int), "top-k", "search/*.py",
             'the "top_k" value at every model call site, required identical', "process", L_MECH))
    add(fact("F-718",
             f"Every bulk-model call site samples at min-p {declared('min_p', int)}",
             declared("min_p", int), "min-p", "search/*.py",
             'the "min_p" value at every model call site, required identical', "process", L_MECH))
    gen_cfg = (REPO / "pipeline" / "generation-config.md").read_text(encoding="utf-8")
    ctx = int(_re.search(r"`max_model_len`\s+(\d[\d,]*)", gen_cfg).group(1).replace(",", ""))
    add(fact("F-719",
             f"The bulk model served a {n(ctx)}-token context",
             ctx, "tokens", "pipeline/generation-config.md",
             "the max_model_len value in the configuration of record", "process", L_MECH))
    mem = int(_re.search(r"(\d+) GB of unified memory", gen_cfg).group(1))
    add(fact("F-720",
             f"The bulk model ran on one node with {mem} GB of unified memory",
             mem, "GB", "pipeline/generation-config.md",
             "the unified-memory figure of the serving node in the configuration of record",
             "process", L_MECH))

    # F-3600–F-3699: the decision-map camera-ready responses to the venue reviews
    # (reviews/v18/). F-3600–F-3619 the status-threshold
    # sensitivity and the screening record/work gap.
    def _status(r, s_min=0.5, c_min=0.25, w_min=3):
        e = r["status_evidence"]
        if e["works"] < w_min:
            return "thin"
        if e["top_option_share"] >= s_min:
            return "settled"
        if e["top_option_share"] >= c_min and e["second_option_share"] >= c_min:
            return "contested"
        return "open"
    assert all(_status(r) == r["status"] for r in nodes), "status rule drifted"
    sens = "status_evidence of synthesis-nodes5/nodes.jsonl under the status rule"
    # F-3600–F-3627: the status grid, seven variants x (dominant, contested, open,
    # thin), each variant moving one threshold of the rule from its declared value
    # (settled 0.5, contested 0.25, thin floor 3 works). "settled" prints as
    # "dominant" in the camera-ready.
    variants = [("settled threshold at 0.6", {"s_min": 0.6}),
                ("settled threshold at 0.7", {"s_min": 0.7}),
                ("settled threshold at 0.8", {"s_min": 0.8}),
                ("contested threshold at 0.2", {"c_min": 0.2}),
                ("contested threshold at 0.3", {"c_min": 0.3}),
                ("thin floor at 5 works", {"w_min": 5}),
                ("thin floor at 10 works", {"w_min": 10})]
    for i, (label, kw) in enumerate(variants):
        counts = Counter(_status(r, **kw) for r in nodes)
        for j, st in enumerate(("settled", "contested", "open", "thin")):
            add(fact(f"F-{3600 + 4 * i + j}",
                     f"{counts[st]} of the {n(len(nodes))} decisions are {st} with the "
                     f"{label}, every other threshold as declared",
                     counts[st], "decisions", "synthesis-nodes5/nodes.jsonl",
                     f"count(status == '{st}') with the {label}; {sens}",
                     "synthesis-nodes5", L_ABS, denominator=len(nodes)))
    small_settled = sum(1 for r in settled_nodes if r["status_evidence"]["works"] < 5)
    add(fact("F-3628",
             f"{small_settled} of the {n(len(settled_nodes))} settled decisions draw fewer "
             f"than 5 works",
             small_settled, "decisions", "synthesis-nodes5/nodes.jsonl",
             "count(status == 'settled' and status_evidence.works < 5)",
             "synthesis-nodes5", L_ABS, denominator=len(settled_nodes)))
    by_id = {f["id"]: f for f in out if f}
    rec, wrk = by_id["F-050"]["value"], by_id["F-125"]["value"]
    add(fact("F-3629",
             f"{n(rec - wrk)} of the {n(rec)} screening records were a second record of a "
             f"work already screened, so they collapse to {n(wrk)} distinct works",
             rec - wrk, "records", "screening5/rows.jsonl + dedup5",
             f"screening records {rec} (F-050) minus distinct works screened {wrk} (F-125); "
             f"a funnel transition, both operands named", "dedup5", L_MECH,
             denominator=rec))

    # F-3630–F-3659: field-wise agreement over the stage-8 readings
    # (search/fieldwise_agreement.py, evidence/fieldwise-agreement.md). A model
    # judge (claude-opus-5.5) read each audited paper's full text against every
    # place the map files it, and coded the source of each claim-field
    # disagreement. Not a human gold standard.
    L_VAL = ("model validation: a claude-opus-5.5 judge's reading of the full text "
             "against the map; not a human gold standard")
    fw_dir = STORE / "camera-ready-validation" / "fieldwise"
    fw = [json.loads(l) for f in sorted(fw_dir.glob("out-*.jsonl"))
          for l in f.open(encoding="utf-8") if l.strip()]
    fw_src = "camera-ready-validation/fieldwise/out-*.jsonl"
    fpl = [x for r in fw for x in r["placements"]]
    fdis = [x for r in fw for x in r["disagreements"]]
    U = "camera-ready-validation"
    add(fact("F-3630", f"The field-wise judge read {len(fw)} audited papers against "
             f"{len(fpl)} placements", len(fpl), "placements", fw_src,
             "len(placements) over judge records", U, L_VAL))
    add(fact("F-3631", f"{len(fw)} distinct audited papers were judged field by field",
             len(fw), "works", fw_src, "len(judge records)", U, L_VAL))
    def _c(key, val, rows=fpl):
        return sum(1 for x in rows if x[key] == val)
    for fid, key, val, what in (
            ("F-3632", "decision_addressed", "yes", "address the decision they are placed at"),
            ("F-3633", "decision_addressed", "partly", "address their decision only in part"),
            ("F-3634", "decision_addressed", "no", "do not address their decision"),
            ("F-3635", "option_held", "yes", "hold the option they are filed under"),
            ("F-3636", "option_held", "partly", "hold their option only in part"),
            ("F-3637", "option_held", "no", "do not hold their option"),
            ("F-3638", "option_held", "cannot_tell", "leave their option undetermined")):
        k = _c(key, val)
        add(fact(fid, f"{k} of the {len(fpl)} judged placements {what}", k, "placements",
                 fw_src, f"count({key} == '{val}')", U, L_VAL, denominator=len(fpl)))
    both_yes = sum(1 for x in fpl if x["decision_addressed"] == "yes" and x["option_held"] == "yes")
    any_no = sum(1 for x in fpl if x["decision_addressed"] == "no" or x["option_held"] == "no")
    dec_ok = sum(1 for x in fpl if x["decision_addressed"] != "no")
    opt_ok = sum(1 for x in fpl if x["option_held"] in ("yes", "partly"))
    for fid, k, what, der in (
            ("F-3639", both_yes, "are fully right: the decision is addressed and the option held",
             "count(decision_addressed == 'yes' and option_held == 'yes')"),
            ("F-3640", any_no, "are wrong on at least one field (decision or option judged no)",
             "count(decision_addressed == 'no' or option_held == 'no')"),
            ("F-3641", dec_ok, "address their decision at least in part",
             "count(decision_addressed in ('yes','partly'))"),
            ("F-3642", opt_ok, "hold their option at least in part",
             "count(option_held in ('yes','partly'))")):
        add(fact(fid, f"{k} of the {len(fpl)} judged placements {what}", k, "placements",
                 fw_src, der, U, L_VAL, denominator=len(fpl)))
    for fid, k, what in (("F-3643", both_yes, "fully right"), ("F-3644", any_no, "wrong on a field"),
                         ("F-3645", dec_ok, "addressing their decision at least in part"),
                         ("F-3646", opt_ok, "holding their option at least in part")):
        add(fact(fid, f"{ratio(k, len(fpl)):.1%} of the judged placements are {what}",
                 ratio(k, len(fpl)), "ratio", fw_src, f"{k} / {len(fpl)} placements", U, L_VAL,
                 denominator=len(fpl)))
    add(fact("F-3647", f"The judge coded the source of {len(fdis)} claim-field disagreements",
             len(fdis), "disagreements", fw_src, "len(disagreements) over judge records", U, L_VAL))
    for fid, val, what in (("F-3648", "abstract_framing", "the abstract's own framing"),
                           ("F-3649", "extraction_error", "an extraction error"),
                           ("F-3650", "both", "both the abstract and the extraction"),
                           ("F-3651", "ambiguous", "a source the judge could not tell")):
        k = _c("source", val, fdis)
        add(fact(fid, f"{k} of the {len(fdis)} claim-field disagreements trace to {what}",
                 k, "disagreements", fw_src, f"count(source == '{val}')", U, L_VAL,
                 denominator=len(fdis)))
    k_ab = _c("source", "abstract_framing", fdis)
    k_ex = _c("source", "extraction_error", fdis) + _c("source", "both", fdis)
    add(fact("F-3652", f"{ratio(k_ab, len(fdis)):.1%} of the claim-field disagreements trace "
             f"to the abstract's framing alone", ratio(k_ab, len(fdis)), "ratio", fw_src,
             f"{k_ab} / {len(fdis)}", U, L_VAL, denominator=len(fdis)))
    add(fact("F-3653", f"{k_ex} of the {len(fdis)} claim-field disagreements involve an "
             f"extraction error, alone or with the abstract", k_ex, "disagreements", fw_src,
             "count(source in ('extraction_error','both'))", U, L_VAL, denominator=len(fdis)))

    # F-3660–F-3679: anchor-set recall of the query (search/anchor_recall.py,
    # evidence/anchor-set-recall.md): LLM-agent papers cited by ten existing
    # surveys, judged LLM-agent by claude-opus-5.5 from title and abstract, traced
    # through the funnel. Reads the cached OpenAlex responses; no network.
    spec = importlib.util.spec_from_file_location("_anchor_recall", REPO / "search" / "anchor_recall.py")
    ar = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(ar)
    rec = ar.analyse()
    L_REC = ("model judgement: anchor papers judged LLM-agent by claude-opus-5.5 from "
             "title and abstract; funnel membership is mechanical")
    ar_src = "camera-ready-validation/anchor-recall/ + funnel store files"
    U = "camera-ready-validation"
    ov, ovp = rec["overall"], rec["overall_excluding_judged_surveys"]
    c = rec["construction"]
    add(fact("F-3660", f"{ov['n']} survey-cited papers inside the window were judged LLM-agent "
             f"papers and form the anchor set", ov["n"], "works", ar_src,
             "count(in window and is_llm_agent) over the ten surveys' referenced works", U, L_REC))
    for fid, stage, what in (("F-3661", "anchor", "match the anchor query"),
                             ("F-3662", "admitted", "are admitted to the corpus"),
                             ("F-3663", "placed", "are placed at a decision")):
        add(fact(fid, f"{ov[stage]['k']} of the {ov['n']} anchor papers {what}", ov[stage]["k"],
                 "works", ar_src, f"count({stage}) over anchor papers", U, L_REC, denominator=ov["n"]))
        add(fact(f"F-{int(fid[2:]) + 3}", f"The query's anchor-set recall at the {stage} stage is "
                 f"{ov[stage]['recall']:.1%}", ov[stage]["recall"], "ratio", ar_src,
                 f"{ov[stage]['k']} / {ov['n']}", U, L_REC, denominator=ov["n"]))
    add(fact("F-3667", f"{ovp['n']} anchor papers remain once the surveys and position papers "
             f"among them are set aside", ovp["n"], "works", ar_src,
             "count(not judged_survey) over anchor papers", U, L_REC))
    add(fact("F-3668", f"Among those, {ovp['placed']['recall']:.1%} are placed at a decision",
             ovp["placed"]["recall"], "ratio", ar_src,
             f"{ovp['placed']['k']} / {ovp['n']}", U, L_REC, denominator=ovp["n"]))
    nph = rec["miss_causes"].get("no anchor phrase in title/abstract", 0)
    add(fact("F-3669", f"{nph} of the {ov['n']} anchor papers are missed because their own title "
             f"and abstract carry none of the query's phrases", nph, "works", ar_src,
             "count(miss == 'no anchor phrase in title/abstract')", U, L_REC, denominator=ov["n"]))
    cls = rec["no_phrase_classes"]
    for fid, key, what in (
            ("F-3670", "'agent' and an LLM term, but not in a listed phrase",
             "name an agent and a language model but in none of the query's phrases"),
            ("F-3671", "no 'agent' word at all", "use no form of the word agent")):
        add(fact(fid, f"{cls.get(key, 0)} of the {nph} query misses {what}", cls.get(key, 0),
                 "works", ar_src, f"count(no_phrase_class == {key!r})", U, L_REC, denominator=nph))
    per = rec["per_work"]
    def _yr(lo, hi):
        ws = [w for w in per if lo <= int(w["date"][:4]) <= hi]
        return sum(1 for w in ws if w["anchor"]), len(ws)
    for fid, lo, hi, what in (("F-3672", 2017, 2023, "published before 2024"),
                              ("F-3674", 2024, 2026, "published in 2024 or later")):
        k, m = _yr(lo, hi)
        add(fact(fid, f"{k} of the {m} anchor papers {what} match the anchor query", k, "works",
                 ar_src, f"count(anchor) over anchor papers with year in {lo}..{hi}", U, L_REC,
                 denominator=m))
        add(fact(f"F-{int(fid[2:]) + 1}", f"The anchor-query recall over anchor papers {what} is "
                 f"{ratio(k, m):.1%}", ratio(k, m), "ratio", ar_src, f"{k} / {m}", U, L_REC,
                 denominator=m))
    add(fact("F-3676", f"The ten surveys cite {n(c['distinct_refs'])} distinct works, "
             f"{n(c['in_window'])} of them inside the window", c["distinct_refs"], "works", ar_src,
             "len(union of the surveys' referenced_works)", U, L_MECH))
    add(fact("F-3677", f"{n(c['in_window'])} of the survey-cited works fall inside the window",
             c["in_window"], "works", ar_src, "count(in window) over cited works with metadata",
             U, L_MECH, denominator=c["distinct_refs"]))

    # F-3700–F-3799: the safety-census camera-ready responses to the venue
    # reviews (reviews/v19/venue-reviews-aiwild.md), computed by
    # search/aiwild_cr.py compute() from corrections/v1/ and
    # deep-dives/targeted/aiwild-cr/. Nothing here edits the frozen map or census.
    _cr_spec = importlib.util.spec_from_file_location("_aiwild_cr", REPO / "search" / "aiwild_cr.py")
    _cr = importlib.util.module_from_spec(_cr_spec)
    _cr_spec.loader.exec_module(_cr)
    CRV = _cr.compute()
    L_VAL_CR = "camera-ready-validation"
    U_CR = "camera-ready/aiwild"
    SRC_M = "corrections/v1/option-merge/out-*.jsonl + synthesis-nodes5/nodes.jsonl"

    def crf(fid, claim, value, unit, src, derivation, lic=L_ABS, den=None):
        # census-side figures share the census accounting unit; map-side and
        # model-validation figures keep the camera-ready unit
        k = int(fid[2:])
        acc = "targeted/aiwild" if (3760 <= k <= 3769 or 3780 <= k <= 3799) else U_CR
        add(fact(fid, claim, value, unit, src, derivation, acc, lic, denominator=den))
    ms, ma = CRV["maps"]["safety"], CRV["maps"]["all"]
    n_saf_nonthin = sum(v for k, v in ms["original"].items() if k != "thin")
    crf("F-3700", f"The merge judge read the option rows of all {n_saf_nonthin} non-thin safety-facing decisions",
        n_saf_nonthin, "decisions", SRC_M, "count(status != thin) over the three safety-facing themes")
    crf("F-3701", f"{ms['judged_with_merge']} of them hold at least one group of rows giving the same answer",
        ms["judged_with_merge"], "decisions", SRC_M, "decisions whose judged groups are non-empty", den=n_saf_nonthin)
    crf("F-3702", f"Pooling those rows changes the status of {len(ms['changed_merged'])} safety-facing decision(s)",
        len(ms["changed_merged"]), "decisions", SRC_M,
        "decisions whose status under the synthesis rule over pooled work-id unions differs from the stored status")
    crf("F-3703", f"{ms['double_counted_works']} work placements were counted under more than one row of a merged group",
        ms["double_counted_works"], "placements", SRC_M, "sum over merged groups of (rows' work ids - union)")
    for k, st in enumerate(("settled", "contested", "open", "thin")):
        crf(f"F-{3704 + k}", f"{ms['merged'].get(st, 0)} safety-facing decisions are {st} after the merge",
            ms["merged"].get(st, 0), "decisions", SRC_M, f"count(corrected status == {st!r})", den=212)
    grid_labels = [("declared", "the declared rule"), ("s0.6", "settled threshold at 0.6"),
                   ("s0.7", "settled threshold at 0.7"), ("s0.8", "settled threshold at 0.8"),
                   ("c0.2", "contested threshold at 0.2"), ("c0.3", "contested threshold at 0.3"),
                   ("w5", "thin floor at 5 works"), ("w10", "thin floor at 10 works")]
    for i, (key, label) in enumerate(grid_labels):
        for j, st in enumerate(("settled", "contested", "open", "thin")):
            v = CRV["thresholds_safety"][key].get(st, 0)
            crf(f"F-{3708 + 4 * i + j}", f"{v} safety-facing decisions are {st} under {label}",
                v, "decisions", "synthesis-nodes5/nodes.jsonl", f"status rule with {label}, others declared", den=212)
    ov = CRV["overlap_safety"]
    crf("F-3740", f"The overlap judge groups safety-facing decisions into {ov['clusters']} clusters that ask one question",
        ov["clusters"], "clusters", "corrections/v1/decision-overlap/out-0.json", "len(clusters)")
    crf("F-3741", f"{ov['decisions_in_clusters']} decisions fall in those clusters",
        ov["decisions_in_clusters"], "decisions", "corrections/v1/decision-overlap/out-0.json", "distinct ids in clusters", den=212)
    crf("F-3742", f"Counting each cluster once leaves {ov['collapsed_count']} safety-facing decisions",
        ov["collapsed_count"], "decisions", "corrections/v1/decision-overlap/out-0.json",
        "212 - decisions in clusters + clusters")
    for k, st in enumerate(("settled", "contested", "open", "thin")):
        crf(f"F-{3743 + k}", f"{ov['collapsed'].get(st, 0)} of them are {st} (each cluster by its largest member)",
            ov["collapsed"].get(st, 0), "decisions", "corrections/v1/decision-overlap/out-0.json",
            f"count({st!r}) with each cluster represented by its largest member", den=ov["collapsed_count"])
    crf("F-3747", f"{ov['clusters_with_mixed_status']} of the clusters mix statuses",
        ov["clusters_with_mixed_status"], "clusters", "corrections/v1/decision-overlap/out-0.json",
        "clusters whose members' statuses differ", den=ov["clusters"])
    n_all_nonthin = sum(v for k, v in ma["original"].items() if k != "thin")
    crf("F-3750", f"Across the whole map the merge judge read {n_all_nonthin} non-thin decisions",
        n_all_nonthin, "decisions", SRC_M, "count(status != thin)")
    crf("F-3751", f"{ma['judged_with_merge']} of them hold a group of rows giving the same answer",
        ma["judged_with_merge"], "decisions", SRC_M, "non-empty judged groups", den=n_all_nonthin)
    crf("F-3752", f"Pooling changes {len(ma['changed_merged'])} statuses across the map",
        len(ma["changed_merged"]), "decisions", SRC_M, "corrected status != stored status")
    for k, st in enumerate(("settled", "contested", "open", "thin")):
        crf(f"F-{3753 + k}", f"{ma['merged'].get(st, 0)} decisions of the map are {st} after the merge",
            ma["merged"].get(st, 0), "decisions", SRC_M, f"count(corrected status == {st!r})", den=1141)
    sr = CRV["census"]["second_reader"]
    ek, en, ea = sr["evidence_kappa"]
    pk, pn, pa = sr["placement_kappa"]
    SRC_SR = "deep-dives/targeted/aiwild-cr/second-reader/{reads,compare}/*.jsonl"
    crf("F-3760", f"A blind second reader re-read all {en} census positions", en, "positions", SRC_SR,
        "positions present in both readings", L_FULL)
    crf("F-3761", f"The two readers give the same evidence class to {round(ea * en)} of {en} positions",
        round(ea * en), "positions", SRC_SR, "count(first evidence == second evidence)", L_FULL, en)
    crf("F-3762", f"Evidence-class agreement is {ea:.1%}", ea, "ratio", SRC_SR, "observed agreement", L_FULL, en)
    crf("F-3763", f"Cohen's kappa on the evidence class is {ek}", ek, "kappa", SRC_SR, "(po - pe) / (1 - pe)", L_FULL)
    crf("F-3764", f"The two readers agree on whether the placement holds for {round(pa * pn)} of {pn} positions",
        round(pa * pn), "positions", SRC_SR, "count(first placement_holds == second)", L_FULL, pn)
    crf("F-3765", f"Placement agreement is {pa:.1%}", pa, "ratio", SRC_SR, "observed agreement", L_FULL, pn)
    crf("F-3766", f"Cohen's kappa on the placement check is {pk}", pk, "kappa", SRC_SR, "(po - pe) / (1 - pe)", L_FULL)
    # the map-wide field-wise model validation, restricted to safety-facing decisions
    fw_saf = [(r["id"], p) for r in (json.loads(l) for f_ in sorted((STORE / "camera-ready-validation/fieldwise").glob("out-*.jsonl")) for l in open(f_))
              for p in r["placements"] if p["decision_id"] in {d["id"] for d in safety_dec}]
    SRC_FW = "camera-ready-validation/fieldwise/out-*.jsonl"
    crf("F-3770", f"The field-wise model validation covers {len(fw_saf)} safety-facing placements",
        len(fw_saf), "placements", SRC_FW, "placements whose decision is safety-facing", L_VAL)
    crf("F-3771", f"They belong to {len({w for w, _ in fw_saf})} audited papers",
        len({w for w, _ in fw_saf}), "works", SRC_FW, "distinct work ids", L_VAL)
    for k, v in enumerate(("yes", "partly", "no")):
        c_ = sum(1 for _, p in fw_saf if p["decision_addressed"] == v)
        crf(f"F-{3772 + k}", f"{c_} of them address their decision: {v}", c_, "placements", SRC_FW,
            f"count(decision_addressed == {v!r})", L_VAL, len(fw_saf))
    for k, v in enumerate(("yes", "partly", "no")):
        c_ = sum(1 for _, p in fw_saf if p["option_held"] == v)
        crf(f"F-{3775 + k}", f"{c_} of them hold their option: {v}", c_, "placements", SRC_FW,
            f"count(option_held == {v!r})", L_VAL, len(fw_saf))
    c_ = sum(1 for _, p in fw_saf if p["decision_addressed"] == "yes" and p["option_held"] == "yes")
    crf("F-3778", f"{c_} of them are fully right", c_, "placements", SRC_FW, "both fields yes", L_VAL, len(fw_saf))
    cen = CRV["census"]
    SRC_C = "deep-dives/targeted/aiwild/{reads,compare}/*.jsonl"
    crf("F-3780", f"{len(cen['failed_records'])} census records fail the placement check",
        len(cen["failed_records"]), "readings", SRC_C, "records with placement_holds false", L_FULL)
    crf("F-3781", f"{cen['confirmed_positions']} of the {cen['positions']} census positions come from records whose placement holds",
        cen["confirmed_positions"], "positions", SRC_C, "positions on records with placement_holds true", L_FULL, cen["positions"])
    for k, ev_ in enumerate(("measured-with-control", "measured-no-control", "asserted")):
        v = cen["confirmed_evidence"].get(ev_, 0)
        crf(f"F-{3782 + k}", f"{v} of the confirmed positions are {ev_}", v, "positions", SRC_C,
            f"count(evidence == {ev_!r}) on confirmed records", L_FULL, cen["confirmed_positions"])
    SRC_T = "deep-dives/targeted/aiwild-cr/control-target/out-0.jsonl"
    nct = sum(cen["control_target"].values())
    for k, t in enumerate(("head-to-head", "option-vs-none", "other-variable")):
        v = cen["control_target"].get(t, 0)
        crf(f"F-{3785 + k}", f"{v} of the {nct} controlled census positions run a {t} control",
            v, "positions", SRC_T, f"count(control_target == {t!r})", L_FULL, nct)
    _ct = [json.loads(l) for l in open(STORE / SRC_T)]
    for qi, q in enumerate(("Q1", "Q2", "Q3", "Q4")):
        cq = Counter(r["control_target"] for r in _ct if r["key"].split("|")[1] == q)
        for k, t in enumerate(("head-to-head", "option-vs-none", "other-variable")):
            crf(f"F-{3788 + 3 * qi + k}", f"Under {q}, {cq.get(t, 0)} controlled positions run a {t} control",
                cq.get(t, 0), "positions", SRC_T, f"count(control_target == {t!r}) where question == {q}", L_FULL)

    # F-3800–F-4159: the extended census (frozen open-access census plus the
    # arXiv preprints of the works it could not read), per question F-3800+20q,
    # totals F-3880+, per decision F-3904+16j in aiwild_targeted.QUESTIONS order.
    EX = CRV["census"]["extended"]
    SRC_X = ("deep-dives/targeted/aiwild/{manifests,reads,compare}/* + "
             "deep-dives/targeted/aiwild-cr/arxiv/{arxiv-lookup.json,manifests,reads,compare}/* + "
             "deep-dives/targeted/aiwild-cr/control-target/out-0.jsonl")
    TT = ("head-to-head", "option-vs-none", "other-variable")
    EVS = ("measured-with-control", "measured-no-control", "asserted")

    def exf(fid, claim, value, unit, derivation, lic=L_FULL, den=None):
        add(fact(fid, claim, value, unit, SRC_X, derivation, "targeted/aiwild", lic, denominator=den))
    for qi, q in enumerate(("Q1", "Q2", "Q3", "Q4")):
        qd, b = EX["questions"][q], 3800 + 20 * qi
        a_, c_ = qd["all"], qd["confirmed"]
        vals = [
            ("carrying", qd["carrying"], "works", f"{q}: works carrying its decisions under the option scope", L_ABS),
            ("open-access works read", qd["oa_read"], "works", f"{q}: frozen census works read", L_MECH),
            ("works without an open-access text", qd["remaining"], "works", f"{q}: carrying works the frozen census did not read", L_MECH),
            ("of those with an arXiv preprint", qd["arxiv"], "works", f"{q}: exact-title arXiv matches (score >= 0.92)", L_MECH),
            ("arXiv preprints read", qd["arxiv_readable"], "works", f"{q}: arXiv preprints fetched and read", L_MECH),
            ("works read in total", a_["works"], "works", f"{q}: distinct works with a counted position", L_MECH),
            ("positions", a_["positions"], "positions", f"{q}: counted positions", L_FULL),
        ] + [(f"positions {e}", a_["evidence"].get(e, 0), "positions", f"{q}: count(evidence == {e!r})", L_FULL) for e in EVS] + [
            ("positions reporting a cost", a_["cost_any"], "positions", f"{q}: cost_reported != none", L_FULL),
        ] + [(f"controlled positions, {t} control", a_["control_target"].get(t, 0), "positions", f"{q}: control_target == {t!r}", L_FULL) for t in TT] + [
            ("positions on records whose placement holds", c_["positions"], "positions", f"{q}: placement_holds true", L_FULL),
            ("confirmed positions measured with a control", c_["evidence"].get("measured-with-control", 0), "positions", f"{q}: confirmed and measured-with-control", L_FULL),
        ] + [(f"confirmed positions, {t} control", c_["control_target"].get(t, 0), "positions", f"{q}: confirmed and control_target == {t!r}", L_FULL) for t in TT]
        for k, (what, v, unit, der, lic) in enumerate(vals):
            exf(f"F-{b + k}", f"{q}, extended census: {v} {what}", v, unit, der, lic)
    A_, C_ = EX["all"], EX["confirmed"]
    look = json.loads((STORE / "deep-dives/targeted/aiwild-cr/arxiv/arxiv-lookup.json").read_text())
    tot = [
        ("F-3880", f"{len(look)} carrying works had no readable open-access text", len(look), "works", "len(arxiv-lookup.json)", L_MECH),
        ("F-3881", f"{sum(v['match'] for v in look.values())} of them have an arXiv preprint with the same title",
         sum(v["match"] for v in look.values()), "works", "count(match)", L_MECH),
        ("F-3882", f"{EX['arxiv_works']} arXiv preprints were read", EX["arxiv_works"], "works", "distinct ids in arxiv/reads", L_MECH),
        ("F-3883", f"The extended census holds {EX['records']} reading records", EX["records"], "readings", "distinct (work, question) with a counted position", L_MECH),
        ("F-3884", f"It reads {A_['works']} works", A_["works"], "works", "distinct works with a counted position", L_MECH),
        ("F-3885", f"It counts {A_['positions']} positions", A_["positions"], "positions", "counted positions", L_FULL),
    ] + [(f"F-{3886 + k}", f"{A_['evidence'].get(e, 0)} of them are {e}", A_["evidence"].get(e, 0), "positions", f"count(evidence == {e!r})", L_FULL) for k, e in enumerate(EVS)] + [
        ("F-3889", f"{A_['cost_any']} report a cost", A_["cost_any"], "positions", "cost_reported != none", L_FULL),
    ] + [(f"F-{3890 + k}", f"{A_['control_target'].get(t, 0)} controlled positions run a {t} control", A_["control_target"].get(t, 0), "positions", f"control_target == {t!r}", L_FULL) for k, t in enumerate(TT)] + [
        ("F-3893", f"{EX['failed_records']} records fail the placement check", EX["failed_records"], "readings", "placement_holds false", L_FULL),
        ("F-3894", f"{C_['positions']} positions come from records whose placement holds", C_["positions"], "positions", "placement_holds true", L_FULL),
    ] + [(f"F-{3895 + k}", f"{C_['evidence'].get(e, 0)} confirmed positions are {e}", C_["evidence"].get(e, 0), "positions", f"confirmed, evidence == {e!r}", L_FULL) for k, e in enumerate(EVS)] + [
        (f"F-{3898 + k}", f"{C_['control_target'].get(t, 0)} confirmed controlled positions run a {t} control", C_["control_target"].get(t, 0), "positions", f"confirmed, control_target == {t!r}", L_FULL) for k, t in enumerate(TT)]
    for fid, claim, v, unit, der, lic in tot:
        exf(fid, claim, v, unit, der, lic)
    _at_spec = importlib.util.spec_from_file_location("_at_q", REPO / "search" / "aiwild_targeted.py")
    _at = importlib.util.module_from_spec(_at_spec)
    _at_spec.loader.exec_module(_at)
    order = [did for spec_ in _at.QUESTIONS.values() for did in spec_["ids"]]
    for j, did in enumerate(order):
        dd = EX["decisions"].get(did, {"all": {"positions": 0, "works": 0, "evidence": {}, "control_target": {}, "cost_any": 0},
                                       "confirmed": {"positions": 0, "works": 0, "evidence": {}, "control_target": {}, "cost_any": 0},
                                       "arxiv_positions": 0})
        b, a_, c_ = 3904 + 16 * j, dd["all"], dd["confirmed"]
        vals = [("positions", a_["positions"]), ("positions from arXiv preprints", dd["arxiv_positions"])] + \
               [(f"positions {e}", a_["evidence"].get(e, 0)) for e in EVS] + [("positions reporting a cost", a_["cost_any"])] + \
               [(f"{t} controls", a_["control_target"].get(t, 0)) for t in TT] + \
               [("confirmed positions", c_["positions"]), ("confirmed positions with a control", c_["evidence"].get("measured-with-control", 0))] + \
               [(f"confirmed {t} controls", c_["control_target"].get(t, 0)) for t in TT]
        for k, (what, v) in enumerate(vals):
            exf(f"F-{b + k}", f"{did}, extended census: {v} {what}", v, "positions", f"{did}: {what}")

    # F-4160–F-4169: the claim check on three headline findings (a claude-opus-5.5
    # judge over every controlled census position at D-0501, D-0996 and the
    # enforcement decisions, reading the full texts).
    SRC_CC = "deep-dives/targeted/aiwild-cr/claim-check/{batch-0,out-0}.jsonl"
    _cc_in = [json.loads(l) for l in open(STORE / "deep-dives/targeted/aiwild-cr/claim-check/batch-0.jsonl")]
    _cc = [json.loads(l) for l in open(STORE / "deep-dives/targeted/aiwild-cr/claim-check/out-0.jsonl")]
    assert [r["key"] for r in _cc] == [r["key"] for r in _cc_in], "claim check out of order"
    _dec = {r["key"]: r["decision_id"] for r in _cc_in}
    s501 = [r for r in _cc if _dec[r["key"]] == "D-0501"]
    s996 = [r for r in _cc if _dec[r["key"]] == "D-0996"]
    senf = [r for r in _cc if _dec[r["key"]] in ("D-0507", "D-0508", "D-0547")]
    for fid, claim, v, der in (
        ("F-4160", f"{len(s501)} census positions at the pipeline-placement decision run a control", len(s501), "controlled positions at D-0501"),
        ("F-4161", f"{sum(1 for r in s501 if r['compares_two_placements'])} of them compare two placements of a check on the same instances",
         sum(1 for r in s501 if r["compares_two_placements"]), "compares_two_placements true"),
        ("F-4162", f"{sum(1 for r in s501 if r['matched_budget'])} of those report every arm's cost",
         sum(1 for r in s501 if r["matched_budget"]), "compares_two_placements and matched_budget true"),
        ("F-4163", f"{len(s996)} census positions at the human-oversight decision run a control", len(s996), "controlled positions at D-0996"),
        ("F-4164", f"{sum(1 for r in s996 if r['gate_vs_no_gate_safety'])} of them compare a human gate against no gate on a safety outcome",
         sum(1 for r in s996 if r["gate_vs_no_gate_safety"]), "gate_vs_no_gate_safety true"),
        ("F-4165", f"{len(senf)} census positions at the enforcement decisions run a control", len(senf), "controlled positions at D-0507, D-0508, D-0547"),
        ("F-4166", f"{sum(1 for r in senf if r['varies_enforcement'])} of them vary the enforcement mechanism itself",
         sum(1 for r in senf if r["varies_enforcement"]), "varies_enforcement true"),
    ):
        add(fact(fid, claim, v, "positions", SRC_CC, der, "targeted/aiwild", L_FULL))

    out[slot_713] = fact("F-713",
                         f"The fact table holds {n(len(out))} facts, every one recomputable "
                         f"by one command",
                         len(out), "facts", "evidence/facts.json",
                         "len(facts), this fact included", "process", L_MECH)

    return out


# --------------------------------------------------------------------------


PROCESS_RECORD = REPO / "evidence" / "process-record.json"
PROCESS_COUNTER = REPO / "reviews" / "process_record.py"


def process_record() -> dict:
    """The process counts F-707..F-712 and F-730..F-733 rest on.

    They count the project's operating record: the dated interventions and
    numbered rules in the standing rules, and the seat reports of the two review
    trails. Those documents are not distributed with the review package. Where
    they are present, reviews/process_record.py (which travels with them)
    counts them and `--write` files the counts in evidence/process-record.json;
    where they are absent, that file is the record and its `source` says so.
    """
    if PROCESS_COUNTER.exists():
        spec = importlib.util.spec_from_file_location("_process_record", PROCESS_COUNTER)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        rec = mod.counts()
        rec["source"] = "counted from the operating record by reviews/process_record.py"
        return rec
    if not PROCESS_RECORD.exists():
        sys.exit("the operating record is absent and evidence/process-record.json "
                 "is missing: the process facts F-707..F-712 and F-730..F-733 cannot be "
                 "recomputed. Restore the record.")
    rec = json.loads(PROCESS_RECORD.read_text(encoding="utf-8"))
    rec["source"] = ("evidence/process-record.json: the documents it counts are not "
                     "distributed with this copy")
    return rec


def meta(facts: list[dict]) -> dict:
    areas = Counter(f["accounting_unit"] for f in facts)
    return {
        "generated_by": "python3 search/facts.py --write",
        "checked_by": "python3 search/facts.py --check",
        "store": "$SURVEY_STORE, read-only",
        "count": len(facts),
        "by_accounting_unit": dict(sorted(areas.items())),
        "rules": [
            "Only a fact may be quoted, and only by its id.",
            "A number that cannot be recomputed by one command is not a fact.",
            "Never carry a value between accounting units.",
            "A derivation is a claim: a ratio is its own fact naming both operands.",
            "A claim never asserts more than its license allows.",
        ],
        "provisional": [],
    }


def load_file() -> dict:
    if not FACTS.exists():
        sys.exit(f"no fact table at {FACTS}; run `python3 search/facts.py --write`")
    return json.loads(FACTS.read_text(encoding="utf-8"))


def cmd_write() -> int:
    s = Store()
    facts = build(s)
    ids = [f["id"] for f in facts]
    dupes = [i for i, c in Counter(ids).items() if c > 1]
    if dupes:
        sys.exit(f"duplicate fact ids: {dupes}")
    FACTS.write_text(json.dumps({"meta": meta(facts), "facts": facts},
                                indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    # the decision index the paper cites by: D-id -> theme, decision text, its two
    # facts, and the leading options — verbatim synthesis labels with their work
    # counts, largest first — so the prose can only name an option the node holds.
    def top_options(d, k=5):
        rows = sorted(d["node"]["fields"]["option"],
                      key=lambda o: (-len(set(o["work_ids"])), o["text"]))
        return [{"label": o["text"], "n_works": len(set(o["work_ids"]))} for o in rows[:k]]
    index = [{"id": d["id"], "theme": d["theme"], "subtheme": d["subtheme"],
              "group": d["group"], "decision": d["decision"], "status": d["node"]["status"],
              "n_works": len(d["works"]), "n_option_rows": len(d["node"]["fields"]["option"]),
              "top_option_share": d["node"]["status_evidence"]["top_option_share"],
              "top_options": top_options(d),
              "works_fact": f"F-{1000 + i}", "options_fact": f"F-{2200 + i}"}
             for i, d in enumerate(s.decisions(), start=1)]
    DECISIONS.write_text(json.dumps({
        "generated_by": "python3 search/facts.py --write",
        "order": "taxonomy5/groups.json traversal: theme, subtheme, group, decision, in file order",
        "count": len(index), "decisions": index}, indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8")
    rec = process_record()
    if rec["source"].startswith("counted from"):
        PROCESS_RECORD.write_text(json.dumps({
            "generated_by": "python3 search/facts.py --write",
            "purpose": "the counts behind process facts F-707..F-712 and F-730..F-733: the "
                       "authors' operating record (standing rules and review seat reports) is "
                       "not distributed, so a copy of this repository recomputes those facts "
                       "from this file",
            "standing_rules": rec["standing_rules"],
            "reviews": rec["reviews"]}, indent=1, ensure_ascii=False) + "\n",
            encoding="utf-8")
    print(f"wrote {len(facts)} facts to {FACTS} and {len(index)} decisions to {DECISIONS}")
    for unit, k in sorted(Counter(f['accounting_unit'] for f in facts).items()):
        print(f"  {unit:20s} {k}")
    return 0


def cmd_check(wanted: list[str], required: Path | None = None) -> int:
    on_disk = load_file()
    filed = {f["id"]: f for f in on_disk["facts"]}
    fresh = {f["id"]: f for f in build(Store())}
    ids = wanted or sorted(filed | fresh)
    bad = 0
    for fid in ids:
        a, b = filed.get(fid), fresh.get(fid)
        if a is None:
            print(f"{fid}  MISSING FROM FILE  (the store recomputes it)")
            bad += 1
        elif b is None:
            print(f"{fid}  NOT RECOMPUTABLE   (filed but the store no longer yields it)")
            bad += 1
        elif a != b:
            diff = [k for k in set(a) | set(b) if a.get(k) != b.get(k)]
            print(f"{fid}  DIFFERS on {', '.join(sorted(diff))}")
            for k in sorted(diff):
                print(f"       filed: {a.get(k)!r}")
                print(f"       store: {b.get(k)!r}")
            bad += 1
        elif a["unit"] == "quotation" and a["value"] is None:
            print(f"{fid}  QUOTE NOT FOUND    {a['derivation']}")
            bad += 1
        elif wanted:
            print(f"{fid}  ok  {a['value']}"
                  f"{'' if a['denominator'] is None else ' of ' + str(a['denominator'])}"
                  f" {a['unit']} — {a['claim']}")
    print(f"\n{len(ids)} facts checked against the store, {len(ids) - bad} ok, {bad} failing")
    if required is not None:
        quoted = sorted(set(_re.findall(r"\\fact\{([^}]+)\}", _tex_of(required))))
        absent = [f for f in quoted if f not in set(ids)]
        print(f"{len(quoted)} facts quoted by {required.name} were checked here"
              if not absent else
              f"{len(absent)} of the {len(quoted)} facts quoted by {required.name} "
              f"were not checked: {', '.join(absent)}")
        bad += len(absent)
    return 1 if bad else 0


def _tex_of(main: Path) -> str:
    """main.tex and every file it inputs, concatenated."""
    seen: set[Path] = set()
    todo, text = [main], []
    while todo:
        p = todo.pop()
        if p in seen or not p.is_file():
            continue
        seen.add(p)
        body = _re.sub(r"(?<!\\)%.*", "", p.read_text(encoding="utf-8"))
        text.append(body)
        for name in _re.findall(r"\\(?:input|include)\{([^}]+)\}", body):
            if name.startswith("figs/"):
                continue
            todo.append(p.parent / (name if name.endswith(".tex") else name + ".tex"))
    return "\n".join(text)


def cmd_list() -> int:
    for f in load_file()["facts"]:
        print(f"{f['id']}  [{f['accounting_unit']}]  {f['claim']}")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--write", action="store_true",
                    help="regenerate evidence/facts.json from the store")
    ap.add_argument("--check", nargs="*", metavar="ID",
                    help="recompute and compare; no id means every fact")
    ap.add_argument("--covers", type=Path, metavar="MAIN_TEX",
                    help="with --check: also require every fact this manuscript "
                         "quotes to be among the checked ones")
    ap.add_argument("--list", action="store_true", help="print every id and claim")
    a = ap.parse_args()
    if a.write:
        raise SystemExit(cmd_write())
    if a.list:
        raise SystemExit(cmd_list())
    if a.check is not None:
        raise SystemExit(cmd_check(a.check, a.covers))
    ap.print_help()
