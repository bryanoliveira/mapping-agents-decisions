# Retained search results

Records kept from live runs, so a row does not have to be re-fetched and so any
claim about what a query returns can be checked against records rather than
counts. **A run is evidence of one query against a live index on one date** —
re-running it later will not reproduce it, because the index keeps growing.

## What is here

| File | Contents |
|---|---|
| `facet-rows-<date>.tar.gz` | The raw per-row records, one JSON file per facet row, exactly as OpenAlex returned them |
| `_corpus-<date>.json.gz` | The merged corpus: one record per distinct work, per plan §9.1 |
| `_corpus-<date>.csv.gz` | The same, flattened for reading |
| `_summary-<date>.json` | Per row: live hit count, records on disk, and a `complete` flag |

Per-row JSON is gitignored when unpacked: 158 MB loose against 21 MB as the
tarball. `sample_deep_dives.py::load_meta()` reads `facet-rows-2026-08-27.tar.gz`
directly. Its callers, including `facts.py` and `aiwild_targeted.py`, do not
require unpacked files. The loader merges archived and local filenames before
sorting them. A local file takes priority over its archived copy. For each
work ID, the first record wins. The loader then reads `$SURVEY_STORE/manifest.jsonl`
and `$SURVEY_STORE/anchor-gap/manifest.jsonl`, in that order, without overwrites.
An archive-only checkout and an equivalent partial or full cache produce the same metadata.

Older retrieval and merge scripts still require unpacked files. For those scripts,
run `tar xzf facet-rows-<date>.tar.gz` inside this directory.

Run the offline validation regressions from the repository root:
`python3 -m unittest discover -s tests -v`.
To include the frozen-corpus metadata comparison, set `RUN_FROZEN_STORE_TESTS=1`.
That comparison reads the store without changes and creates temporary facet copies under `tmp/`.

## Reproducing

```
OPENALEX_KEY='op://<vault>/<item>/credential' op run --no-masking -- \
    python3 search/run_facets.py        # skips rows already on disk
OPENALEX_KEY='op://<vault>/<item>/credential' op run --no-masking -- \
    python3 search/verify_complete.py   # counts only, no records fetched
python3 search/merge_corpus.py          # no network
```

`run_facets.py` reads the facet queries from `search/search-plan-v3.md`, so the
plan stays the single source of truth and no query is duplicated in code.

`verify_complete.py` exists because a row cached from an earlier run carries no
hit count, so its completeness would otherwise be inherited rather than measured.
It asks the live index for each row's count and compares it against the records
on disk. Run it after any resumed run.

## Run of 2026-08-27 — uncapped

Window 2017-01-01 → 2026-08-01, stage-1 filters applied, **no per-row cap**,
results sorted by citation count.

- 42 of 42 rows, **no errors and no rate limiting**
- **42 of 42 verified complete against the live index**: 15,705 live hits,
  15,705 records on disk, row by row
- **15,705 raw records** → 10,318 distinct work ids → **6,524 distinct works**
- 5,387 of the collapse is the same work matching several facet rows (2,201 works
  found by more than one row); **3,794 records — 36.8% of distinct ids — are
  genuine duplicate records of the same paper**
- 2,797 works (43%) have a published version; 2,162 (33%) have no PDF link

A first fetch of this run capped each row at 400 records and produced 10,529
records and 4,970 works. **The cap was removed** (plan §8 and §12); the 14
truncated rows were re-fetched to exhaustion and the 28 already-complete rows
were kept as cache, then all 42 were verified. The cap had been discarding
**5,176 records**.

## The 50-work calibration sample

`sample-50-2026-08-27.json` — 50 works drawn from the merged corpus with
`random.Random(20260827)` after sorting by work id, so the draw is reproducible.

`screening-50-2026-08-27.json` / `.csv` — one hand decision per work against the
three Stage-3 inclusion routes, each with the route, the signal that drove it and
a written reason.

**28 include, 15 exclude, 7 unsure.** The full analysis, including every
mechanical filter tested and its error rate, is in `search/methodology-numbers.md`
§6 and §7. The short version: **no metadata filter separates this literature**,
because 80.6% of the corpus has zero citations and 57.1% is preprint-only. Stage 3
stays a judgement over title and abstract, and this sample is the calibration set
for it.

## Venue and peer-review annotations

`search/annotate_venues.py` adds `venue_resolved`, `venue_source` and
`peer_reviewed` to every merged work, using only data on disk. It rewrites both
`_corpus-<date>.json.gz` and `.csv.gz`, is idempotent, and removes nothing.

It exists because OpenAlex leaves 966 of 1,139 conference papers with no venue
string, ACL, EMNLP and IEEE S&P papers among them. The DOI registrant names the
publisher, and the ACL Anthology suffix names the track, so `2025.emnlp-main.808`
resolves to EMNLP.

**2,270 works (34.8%) are peer-reviewed**, against 1,470 (22.5%) by the venue
string alone: **924 recovered from the DOI**. 102 works (1.6%) have no venue at
all. A registrant we cannot identify is marked `unclassified:<prefix>` and is
asserted to be neither reviewed nor unreviewed.

Per-venue counts are in `_venues-<date>.csv`.
