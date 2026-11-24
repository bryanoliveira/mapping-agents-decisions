# A decision-level map of how LLM-agent systems are engineered

This repository contains the complete reproduction package for the paper. It
includes the pipeline, evidence tables, paper source, generators, verifier, and
supporting data.

The authors' work uses the MIT License. See
`THIRD-PARTY-LICENSES.md` for the terms that apply to third-party content.

## Find decisions, options, and references

The paper uses `D-####` decision identifiers. Run this command from the
repository root:

```bash
python3 decision_lookup.py D-0501
```

The command prints every option row for the decision. It also prints the title,
date, DOI, and retrieval source for each supporting work.

The paper can show only the leading option rows. Use this command to inspect all
rows and their supporting references. Counts show corpus prevalence, not option
efficacy or testing. One work can support multiple option rows.

## Reproduce the paper

The repository tracks `data/`, so a complete clone needs no separate data
download. Run these commands from the repository root:

```bash
export SURVEY_STORE=$PWD/data
python3 search/facts.py --check                     # every fact recomputed from data/
cd paper/automlr/latex && bash build.sh && cd -
python3 search/verify_paper.py paper/automlr/latex/main.tex
```

The first check recomputes every number that the paper can quote. The last check
verifies each number in the built PDF by its identifier.

The AutoMLR delivery route also supports `automlr-supplementary.zip`. The
builder rejects an archive larger than 100,000,000 bytes.

---

## The data folder

Git tracks the complete `data/` folder. It holds about 253 MiB of retrieval
records, screening rows, taxonomy data, synthesis nodes, and full-text reading
records.

The shipped layout is:

```
<this repository>/
  data/
    anchor-gap/
    broad-manifest.jsonl
    screening5/
    dedup5/
    taxonomy5/
    synthesis-nodes5/
    deep-dives/
    ...
```

Every script resolves the store through the `SURVEY_STORE` environment
variable. In this package, always set it to the `data/` folder
above and nothing else needs configuring:

```bash
export SURVEY_STORE=$PWD/data
```

Treat the shipped `data/` directory as a frozen evidence store. Stage scripts
write their outputs into `$SURVEY_STORE` in place. Before a deliberate stage
rerun, copy `data/` and set `SURVEY_STORE` to the copy.

The frozen `data/anchor-gap/manifest.jsonl` contains 8,192 records. The filter
script alone regenerates only the 8,187 records that survived its filters. The
other five records were restored after the `norm_title` fix. This repair exists
in the frozen artifact, not in `filter_anchor_gap.py`. Therefore, a stage 3 rerun
cannot reproduce fact F-008 from the script alone.

## What you need

| Requirement | Needed for | Optional? |
|---|---|---|
| Python 3.11+ (standard library only) | every stage, the fact table, the verifier | no |
| LaTeX with `pdflatex`, `bibtex`, `pdftotext`, `pdfinfo` | building and verifying the paper | no |
| A vLLM endpoint serving `Qwen/Qwen3.8-27B-FP8` | re-running the model stages (screening, taxonomy, synthesis) | yes — the outputs of these stages ship in `data/` |
| An embedding endpoint (Ollama-compatible) | `cluster_semantic.py` | yes — same reason |
| Shell access to the vLLM serving host (`SCREEN_LOG_HOST`, `SCREEN_CONTAINER`) | `kv_budget.py` reading the engine's KV-capacity line from its startup log before a model stage rerun | yes — without it the script falls back to `/metrics` and labels the figure an upper bound; the concurrencies that were used and measured are in `evidence/concurrency-calibration.md` |
| An OpenAlex API key in `OPENALEX_KEY` | re-running retrieval | yes — the retrieved records ship |

The model stages ran on a single workstation-class node with unified memory.
The whole pipeline took a few days of wall time, dominated by the screening
pass; the shipped outputs let you skip all of it.

## The pipeline

```mermaid
flowchart TD
  A["<b>1. Retrieval</b><br/>one OpenAlex query<br/>28,886 matches, 22,701 academic, all fetched"] --> B["<b>2. Deduplication</b><br/>14,533 distinct works<br/><i>data/dedup5/</i>"]
  B --> G["<b>3. Abstract screening</b><br/>14,533 screened, 12,060 admitted<br/><i>data/screening5/rows.jsonl</i>"]
  G --> I["<b>4. Taxonomy induction</b><br/>35 themes, 1,141 decisions<br/><i>data/taxonomy5/</i>"]
  I --> J["<b>5. Decision synthesis</b><br/>one record per decision node<br/><i>data/synthesis-nodes5/nodes.jsonl</i>"]
  I --> K["<b>6. Full-text deep dives</b><br/>219 sampled readings, sealed comparison<br/><i>data/deep-dives/</i>"]
  J --> L["<b>7. Fact table</b><br/>every number recomputable by one command<br/><i>evidence/facts.json</i>"]
  K --> L
  L --> M["<b>8. The paper</b><br/><i>paper/automlr/latex/main.pdf</i>"]
  M --> N["<b>9. Verifier</b><br/>every number traced to a fact<br/><i>search/verify_paper.py</i>"]
```

### The stages, in method order

Set the environment first. `$LLM_ENDPOINT` is a vLLM server speaking the OpenAI
API; `$EMBED_ENDPOINT` is an Ollama-compatible embedding server.

```bash
export SURVEY_STORE=$PWD/data
export SCREEN_BASE=$LLM_ENDPOINT          # e.g. http://localhost:8000
export SCREEN_MANIFEST=$SURVEY_STORE/broad-manifest.jsonl
export SCREEN_OUT=$SURVEY_STORE/screening5
export EMBED_URL=$EMBED_ENDPOINT/api/embed
export OPENALEX_KEY=...                   # only for the retrieval stages
```

The supplementary ZIP includes the 42 fixed facet-row files from 2026-08-27 as
`search/results/T1-*.json`. A git checkout can contain the same records only in
`search/results/facet-rows-2026-08-27.tar.gz`. If the JSON files are absent,
unpack the archive before stage 1b:

```bash
tar xzf search/results/facet-rows-2026-08-27.tar.gz -C search/results/
```

Do not put both forms in a supplementary ZIP. They contain the same records,
and the duplicate adds about 20.5 MiB after compression.

Stages 1, 1a, and 2 query the live OpenAlex index. They cannot recreate the
historical responses because the index changes. Skip these stages to use the
shipped facet rows and anchor-gap pages. Stage 3 also does not recreate the
exact frozen manifest, as the [data folder](#the-data-folder) section explains.

| # | Stage | Command | Writes |
|---|---|---|---|
| 1 | Download batches of the one population | `python3 search/run_facets.py` | `search/results/T1-*.json` |
| 1a | Completeness check | `python3 search/verify_complete.py` | `search/results/_summary-*.json` |
| 1b | Merge the 42-row batch | `python3 search/merge_corpus.py` | `search/results/_corpus-*.json.gz` |
| 1c | Fetch remaining unmatched anchor records | `python3 search/fetch_anchor_gap.py count`, then `python3 search/fetch_anchor_gap.py fetch` | `data/anchor-gap/pages/` |
| 1d | Filter that sweep | `python3 search/filter_anchor_gap.py` | `data/anchor-gap/manifest.jsonl`, `funnel.json` |
| 1e | Assemble the retrieved manifest | `python3 search/build_broad_manifest.py` | `data/broad-manifest.jsonl` |
| 2 | Deduplication | `python3 search/dedup_corpus.py --write` | `data/dedup5/` |
| 3 | Abstract screening | with `SCREEN_MANIFEST` and `SCREEN_OUT` set above: `python3 search/abstract_screening.py calibrate --n 60`, then `run --concurrency N` | `data/screening5/rows.jsonl` |
| 7 | Taxonomy induction | `python3 search/build_taxonomy.py map`, then `canon`, `parent`, `consolidate`, `report` | `data/taxonomy5/` |
| 7a | Depth and granularity | `python3 search/regroup_by_mass.py plan\|apply`; `python3 search/split_umbrella.py propose\|verdict\|apply\|report` | `data/taxonomy5/` |
| 8 | Decision synthesis | `python3 search/synthesize_nodes.py run --concurrency N`, then `report` | `data/synthesis-nodes5/` |
| 9 | Deep-dive sampling | `python3 search/sample_deep_dives.py plan\|sample\|fetch` | `data/deep-dives/sample.json`, `fetch-status.json` |
| 9a | Reading agreement report | `python3 search/stage8_report.py --json` | stdout |
| 10 | The fact table | `python3 search/facts.py --write` (or `--check`) | `evidence/facts.json`, `evidence/decisions.json` |
| 11 | The paper | `cd paper/automlr/latex && bash build.sh` | `main.pdf` |
| 12 | The gate | `python3 search/verify_paper.py paper/automlr/latex/main.tex` | stdout, exit 1 on any failure |

Concurrency for the model stages is derived, not guessed:
`python3 search/kv_budget.py <max_tokens>` reads the server's KV capacity and
reports the concurrency that fits. The exact capacity is the engine's own
startup-log line, which needs shell access to the serving host (see "What you
need"); without it the script uses `/metrics` and labels the result an upper
bound.

Stage 9's full-text reading itself is not a script. It ran under the protocol in
`evidence/stage8-reading-protocol.md`, with the sampling rule fixed beforehand in
`evidence/stage8-sampling-rule.md`. The reading records, the sealed
abstract-level extractions and the comparison records all ship, so the agreement
figures re-derive exactly.

### Decoding configuration

Every model stage sends exactly this, plus its own `max_tokens` and a
`response_format` of `{"type": "json_schema", ...}`:

```json
{"chat_template_kwargs": {"enable_thinking": false},
 "temperature": 0.7, "top_p": 0.8, "top_k": 20, "min_p": 0}
```

Model `Qwen/Qwen3.8-27B-FP8`, served by vLLM, `max_model_len` 16384, one record
per screening request in a clean context, grammar-constrained JSON output. The
configuration of record is in `pipeline/generation-config.md`. The four call
sites are `search/abstract_screening.py`, `search/build_taxonomy.py`,
`search/cluster_semantic.py` and `search/synthesize_nodes.py`.

## What reproduces exactly, and what reproduces in distribution

This matters for judging any difference you see.

**Exactly, byte for byte, from the shipped `data/`:**

- `python3 search/facts.py --check` — every fact in the current evidence table.
- `python3 search/facts.py --write` — `evidence/facts.json` and
  `evidence/decisions.json` regenerate identically.
- The paper's generated files: `facts.tex`, `decisions.tex`, `figs/*.tex`,
  `decision-map.tex`, `facets.tex`, `references.bib`. `bash build.sh --check` fails
  if any of them differs from a fresh generation, and the verifier reports that
  as `STALE`.
- `python3 search/verify_paper.py` — the same verdict on the same PDF.
- Deduplication, the mechanical filters and every counting stage: pure functions
  over the records.

**In distribution, not byte for byte:**

- Every model stage — screening, taxonomy induction, decision synthesis. They
  are sampled at temperature 0.7 (the configuration the model's provider
  recommends for non-thinking mode; greedy decoding is explicitly discouraged
  for this model). Re-running them produces a different but statistically
  comparable corpus. Counts will move by a little; the structure should not.
- The full-text reading stage. The readers are commercial models and are
  nondeterministic. This stage is *auditable* rather than re-runnable: every
  sampled text, reading record and comparison record is kept.

**Not reproducible at all:**

- Retrieval against the live OpenAlex index. The index grows, so a query run
  today returns more than the same query returned on 2026-08-27. The retrieved
  records ship for exactly this reason. The `search/results/T1-*.json` files,
  or their `facet-rows-2026-08-27.tar.gz` archive, hold the raw per-row records.
  `data/anchor-gap/pages/` holds the anchor population's response pages. Pin
  the same publication window (`2017-01-01` to `2026-08-01`) when comparing.

## How a number in the paper is traced

No number is typed into the manuscript. The prose can only quote a fact by its
identifier, through a LaTeX macro:

```
\fact{F-120}        ->  the value of fact F-120, at the precision the fact carries
\decision{D-0421}   ->  that decision's question text, from the store
\citeat{D-0421}{W…} ->  a work cited at a decision it is actually placed at
\citeread{W…}       ->  a work cited from a full-text reading
```

So to trace any number:

1. Find its `\fact{F-xxx}` in `paper/automlr/latex/sections/*.tex`.
2. Look the id up in `evidence/facts.json`. Each entry carries its `claim`,
   `value`, `denominator`, `unit`, `source` (a store path), `derivation` (how
   the value is computed from that source), `recompute` (the exact command),
   `accounting_unit` and `license`.
3. Run the `recompute` command, e.g. `python3 search/facts.py --check F-120`.

`python3 search/facts.py --list` prints every fact with its accounting unit and
claim.

## Decision and supporting-work lookup

The paper uses `D-####` identifiers for decisions and `W##########` identifiers
for works. Use the packaged lookup command for either type:

```bash
python3 decision_lookup.py D-0501
python3 decision_lookup.py W4401043616
```

`evidence/decisions.json` is a summary index for all 1,141 decisions. Each entry
has the question, status, decision-level counts, and up to five leading options.
It does not contain the complete option list or the supporting-work identifiers.

`data/synthesis-nodes5/nodes.jsonl` contains the complete synthesis node records.
Each `fields.option` row has an option label and its supporting `work_ids`. The
lookup command joins a `D-####` entry to this file by its theme and question.

`data/broad-manifest.jsonl` maps each supporting `W##########` identifier to its
title, date, DOI, and retrieval source. The lookup command prints this metadata.
An option-row count measures corpus prevalence. It does not show comparative
efficacy, and one work can support more than one option row.

Two rules in the fact table are worth knowing when reading it.
`accounting_unit` records which stage a count belongs to, and a statement that
combines two units with a derivation cue ("of which", "out of", a ratio) is a
verifier failure — the units are different populations. `license` records the
reading depth behind the value, so a claim resting on abstract-level extraction
cannot be phrased as a measured result; the verifier fails that too.

## What is in this repository

| Path | What it is | Why it ships |
|---|---|---|
| `search/*.py` | 25 pipeline and support scripts | runs the stages and preserves the script count used by process fact F-714 |
| `search/search-plan-v3.md` | the anchor clause and 42 facet rows | the instrument of record — `run_facets.py` and `make_facets.py` both read it |
| `search/abstract-screening-plan.md` and `search/third-screening-BRIEF.md` | the admission protocol and screener system message | records the rule and supplies the exact fenced prompt that `abstract_screening.py` reads |
| `search/measurements/` | the retrieval count instrument | records the measured facet counts and their provenance |
| `search/results/` | the retrieval evidence, calibration record and merged corpus | not re-fetchable; `make_bib.py` and `build_broad_manifest.py` read it. A ZIP includes the unpacked facet rows or their tarball, not both. |
| `evidence/facts.json` | the fact table | the only numbers the paper may quote |
| `evidence/decisions.json` | summary index for 1,141 decisions | maps each `D-####` identifier to its question, status, counts, and up to five leading options |
| `data/synthesis-nodes5/nodes.jsonl` | complete synthesis node records | provides every option row and its supporting `W##########` identifiers |
| `data/broad-manifest.jsonl` | work metadata | maps supporting work identifiers to titles, dates, DOIs, and retrieval sources |
| `decision_lookup.py` | decision and work lookup | joins the three records for one identifier |
| `evidence/read-quotes.json` | declared full-text quotations | the one evidence file the paper writer edits |
| `evidence/*.md` | stage records, audits, the reading protocol, and the sampling rule | the methodology behind the tables |
| `pipeline/generation-config.md` | the bulk-model configuration of record | supplies the context-length and hardware facts and documents the call-site settings |
| `evidence/process-record.json` | the counts behind the process facts | `facts.py` reads the filed intervention, rule, round, report, model, and blocker counts |
| `paper/automlr/latex/` | the manuscript source and its generators | the paper itself |
| `latex/neurips_2026.sty` | the venue style file | `build.sh` copies it into the LaTeX directory |
| `LICENSE`, `THIRD-PARTY-LICENSES.md` | the terms | MIT for everything the authors wrote or generated; the second file lists the third-party content (OpenAlex records, abstracts, quotations, the style file, model outputs) and its terms |

The package records the process counts used by the paper in
`evidence/process-record.json`. Each corresponding fact names the record key and
states the counting rule.

The sampled works' publisher PDFs and text extracts require separate access.
Use the open-access locations in `data/deep-dives/sample.json` and
`data/deep-dives/manifests/` to retrieve a source when checking a quotation.
