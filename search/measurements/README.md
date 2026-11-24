# Measurements

The raw hit counts behind `search/search-plan-v3.md`, kept so the plan's numbers
can be checked without rerunning the tuning.

## `openalex-counts-2026-08-27.tsv`

One row per counting call, 93 rows (77 measured during planning, 16 final-form re-measurements). Columns: `id`, `dps`, `count`, `facet`,
`note`.

**Window — these are the planning counts, not the production run.** Every count
in this TSV is `title_and_abstract.search` against the OpenAlex works endpoint
with `from_publication_date:2017-01-01,to_publication_date:2026-08-23`, the
facet appended to the anchor in §3 of the plan with `AND`.

**The production run used a different, earlier end date:**
`from_publication_date:2017-01-01,to_publication_date:2026-08-01`
(`search/run_facets.py:32`, and the corpus boundary stated at
`search/search-plan-v3.md:62`). The two windows differ by 22 days, so the counts
here are **not** a check on the production hit counts and the two sets of numbers
must not be compared row for row. The TSV shows that each facet landed in the
intended 100–2,000 band during tuning; the production hit counts are in
`search/results/_summary-2026-08-27.json`. (Distinction recorded 2026-08-31.)

The file holds **both** the discarded forms and the final ones. A row ID that
appears more than once was retuned: the earlier row is the form that missed the
100–2,000 band, and its `note` says why. The rows marked `final form,
re-measured` are the 16 that were retuned during planning and whose final value
was verified afterwards against the live index — all 16 reproduced exactly.

Two rows are not facets: `ANCHOR` is the anchor itself (30,493) and
`ANCHOR-PRECISION` is the precision test, the whole anchor `AND NOT (LLM OR
"large language model" OR GPT OR "language model")`, which returns 0.

## `openalex-counts-2026-09-01.tsv`

The anchor query measured alone on 2026-09-01, one row per counting call, 6
rows, same columns. `ANCHOR-WINDOW` (28,886) is the anchor over the production
window `2017-01-01` to `2026-08-01` before the academic filter;
`ANCHOR-WINDOW-ACADEMIC` (22,701) adds the filter (type article, preprint,
conference paper, book chapter or review; `is_paratext:false`;
`has_abstract:true`) and is the population the pipeline fetched in full. The
other four rows isolate one filter each. `search/facts.py` reads this file for
F-017 and F-018.

## `measure.py`

The script that produced the counts. It reads the key from the `OPENALEX_KEY`
environment variable and sends it as a bearer token, so run it under `op run`
and never put the value on a command line:

```
OPENALEX_KEY='op://<vault>/OpenAlex API Key/credential' op run -- python3 measure.py
```

Authenticate before the first call. Unauthenticated, this endpoint stops after
about 100 calls and then returns HTTP 429 with a reset roughly three hours out;
authenticated, the allowance is 10,000 credits a day at 10 credits per count.
A 429 that arrives with a key is a budget signal to read and report, not to
retry.
