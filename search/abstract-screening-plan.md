# Abstract-screening pass — plan

*Revised 2026-08-29 after the corpus run on `$LLM_HOST`. Covers the third pass
over the corpus: one clean context per paper, run against `qwen3.8:27b`, producing
a reject decision, a category assignment and a structured extraction for every one
of the 4,151 eligible works.*

Every number in §2 and §7 is measured against the live server, not estimated.

**EXECUTED at corpus scale.** `search/abstract_screening.py` is the corpus-scale
runner for this plan. It wrote the screening3 store at
`$SURVEY_STORE/screening3/rows.jsonl`, which holds **4,230 kept
records** out of 6,524 screened. Read the plan below as the design that was
executed, not as a proposal. (Marker added 2026-08-31.)

---

## 1. Why this pass exists

Two passes have already touched this corpus.

**The first screening** took 6,524 works to 4,151 eligible at title-and-abstract
depth, against `search/screening-protocol.md`. It routed `unsure` forward on
purpose, so it was deliberately generous.

**The second screening** gave each of twelve workers nine batches of forty works
**in one context** and asked for a reject decision and an extraction. All 4,151
works have a row and the store verifies consistent.

### What is actually broken, measured

An earlier draft of this plan asserted that "the extractions themselves check out
against their sources". That was not measured when it was written. It has been
measured now, and it is half right. The distinction decides what this pass has to
redo and what it can leave alone.

**Reject decisions: broken.** The pass rejected **32 of 4,151, or 0.77%**. A
probe on fresh contexts rejected **10.0%** (6 of 60), and a fresh-context probe
under this plan's brief rejected **3 of 12**. Within the batched pass the
gradient is visible in the rows themselves: the first batch each queue saw
rejected 2.20% and every later batch 0.63%. A worker that has already kept two
hundred papers keeps the next one.

**Extraction prose: largely grounded, contrary to the concern that prompted this
revision.** Over the 4,119 kept rows, token overlap between each row's
`mechanism` + `results` + `takeaways` and its own abstract has a median of 0.363.
Only **8 rows of 4,119 (0.19%)** match a *sibling* abstract from the same batch
better than their own, and most of those eight are near-ties between topically
adjacent papers. Only **26 rows (1.0% of the 2,513 rows carrying a number)**
contain a number absent from their own abstract, with no gradient by position in
the batch. Wholesale invention of content is not what the data shows.

**The `controls` field: unusable, cause unknown.** Against the 105 full-text
category-readings, the batched pass recovered **0 of the 12 records** the
full-text coding confirms run the control, on the three controls whose
definitions match across both instruments, and agreement over all 105 paired
codings is at chance ($\kappa$ = 0.03).

That last line is the strongest reason to re-run, and it has nothing to do with
hallucination. **Two explanations fit it equally well.** Either abstracts do not
state controls, in which case no screening pass at abstract depth will ever
recover them; or the batched pass was simply reading carelessly by its fourth
batch, in which case a clean-context pass will recover them. **This pass is the
experiment that separates them:** near-zero recovery after removing the batching
confound supports the first explanation, while recovery of most controls supports
the second and identifies a pipeline defect.

### What this pass adds beyond re-deciding

The old schema has no field for **the context a work was evaluated in**, none for
**the experimental setup**, and no explicit flag for **whether the work evaluates
anything at all**. All three are required outputs here (§4), so this is a wider
schema over the whole corpus rather than a re-run of the same extraction.

---

## 2. What the data is

Measured against `$SURVEY_STORE/manifest.jsonl`.

**4,151 works.** Each carries `id`, `title`, `venue`, `type`, `year`, `abstract`,
`cited_by`, `peer_reviewed`, `first_route`, `first_signal`, `decision_points`,
`evidence_role`, `categories`.

Abstracts are present for every work. Title plus abstract has a median of 1,562
characters and a 95th percentile of 2,308 — about 577 tokens — with a maximum of
10,096 characters, roughly 2,524 tokens, after the repair described next. **105 works were truncated at 2,600 characters, and this has now been
repaired.** The cap was ours, not OpenAlex's: the shard builder
(`search/make_shards.py`, removed 2026-09-05; `git show ae6c2d5:search/make_shards.py`)
sliced the
abstract when it built the shards and the manifest inherited the stub. The full
text was never lost. All 105 have been restored from the retrieved corpus,
recovering 139,437 characters — a mean of 1,328 per record — and they carry
`abstract_was_truncated: true` for the funnel. The longest full abstract is 9,970
characters, about 2,542 tokens, still inside the 4,096-token window. The screener
therefore needs no instruction about truncation.

Types: 2,880 preprint, 657 conference-paper, 580 article, 20 book-chapter, 14
review. Years: 2,821 in 2026, 1,000 in 2025, 283 in 2024, 45 in 2023, 2 earlier.
Peer-reviewed: 1,062 true, 3,089 false.

**Duplicates are structured and reliable.** `duplicate-groups.json` records 46
groups over 94 works, with **48 non-canonical members still in the manifest**;
`near-duplicate-pairs.json` records 39 pairs with both members still present.

**The OpenAlex `language` tag is not reliable and must not be used as a reject.**
Over all 4,151 works the tag reports 1,388 `en`, 2,746 `null` and 17 works marked
as another language. Reading those 17: **15 have an English abstract** — works
tagged `zh`, `ru`, `cmn`, `hu` and `enc` carry ordinary English text, because the
tag describes the venue or the title's original language, not the abstract we
hold. Only 2 are genuinely not English. The tag is also wrong the other way: one
work tagged `en` has a Korean abstract, and 2 `null`-tagged works are not English.
A mechanical reject on this field would have discarded 15 usable English papers to
catch 2. The tag is carried into the record as unreliable metadata for the funnel
table and is never a decision input; language is judged by the screener from the
text it is given (R-5).

**Some records are internally corrupt, and this is new.**
`evidence/citation-inheriting-deposits.md` documents four records whose
identifiers, DOI and citation count belong to one paper while the title belongs to
a deposit. A fifth was found while calibrating this plan: `W3153833878` carries
the title of the BEIR retrieval benchmark and an abstract describing an unrelated
MCP wiki-hyperlink experiment. The check that found the original four only
examined records holding both an arXiv id and a Zenodo landing page, so it could
not have found this one. The screener sees title and abstract together and is the
cheapest instrument that can detect the mismatch, which is why R-8 exists.

---

## 3. The reject criteria

### Applied mechanically, before any model call

**M-1 — Duplicates.** `screening-protocol.md` EC-5 already makes duplicates a
mechanical decision and "never a screener judgement". Keep the canonical member of
each group and drop the other 48. For the 39 near-duplicate pairs, screen both
members normally and resolve the pair centrally afterwards, because a
near-duplicate can be a genuinely extended version. Recorded per work so the
funnel table can report it.

**M-2 — The white papers, excluded by a title rule.** A record whose title
announces the document type — a segment reading "White paper - ...",
"Whitepaper Tecnico: ..." — is not research writing. The rule is mechanical:
split the title on ` - `, `: ` and a spaced en or em dash, and reject the record
when any segment starts with "white paper" (case-insensitive, the space or
hyphen inside the word optional). On this corpus it matches `W7136081465`
("White paper - Runtime Stability and Governance for Artificial Intelligence
Systems - V1.0") and `W7154009422` ("SOFIEL v19.0 - Whitepaper Tecnico:
Trazabilidad Computacional y Etica"), and nothing else: the six other manifest
titles that mention a white paper further inside a segment are untouched. These
are the entire measured population of non-research records left in the corpus.
See §3's note on the retired R-6.

**Decision (the authors, 2026-09-04): the rule replaces the identifier list.** *"These
F-128 works should be excluded in the mechanical or screening filters, not by a
list"* — so the exclusion is a title rule any later corpus inherits, and
`search/abstract_screening.py` no longer names either record. The counts are
unchanged (F-124 14,533 to screen, F-120 12,060 admitted): the rule matches the
same two records the list held.

**There is no mechanical language filter**, for the reason §2 measures.

### Judged by the screener, from title and abstract

R-1 to R-4 are carried over from the second screening unchanged, so the two passes
stay comparable. R-5, R-7 and R-8 are additions; R-6 was proposed, measured and
retired before the run.

**R-1 — Not an LLM agent.** No language model choosing actions over multiple
steps. A single prompt-and-response system, a fine-tuned classifier, a retrieval
pipeline with no action selection, or a pre-LLM autonomous agent all fail here.

**R-2 — The agent is instrument, not object.** The work applies an agent to a
domain problem and its contribution is the domain result. *Test: remove the
agent-specific content — does a contribution remain?* If yes, reject. A chemistry
result obtained with an agent is a chemistry paper. This is "not related to the
stated goal", written as a test a screener can apply.

**R-3 — No engineering decision.** The work is about LLM capability, prompting
technique, or model training, and says nothing about how a system around the model
is built.

**R-4 — Nothing extractable.** The abstract states no mechanism and no result: an
announcement, a prospectus, a position piece with no design.

**R-5 — Not in English.** The abstract text is not English. Judged from the
abstract, never from the OpenAlex field. The screener sets `language_is_english`
on every record, so disagreement with the metadata is measurable afterwards rather
than silently absorbed.

**R-6 — Retired.** There is no R-6. It read "not a paper" and covered slide decks,
patents, syllabi, release notes, marketing white papers, standards announcements,
errata and front matter. Measured on 62 records under one work per context, the
early wording rejected **8 of 40 survey-titled works** as non-papers and **18 of
the 40 outright**, while firing on **3 of 20 random controls**; a bounded rewrite
took the false positives to zero but still bought only the two records M-2 now
removes by hand. Surveys and reviews are kept and read in full, so a rule whose
only measured effect on this corpus was to delete them is not worth its risk. The
surviving numbers are unchanged, so a gap at R-6 is expected and this pass stays
comparable with the second screening.

**R-7 — Self-declared non-method.** The abstract's own text says its evidence is a
heuristic reading, an informal survey of preprints, or otherwise not derived from
a method. `evidence/synthetic-deposits.md` documents 84 Zenodo deposits in the
screened set that open with an identical sentence, are on exactly the right
topics, have never been cited, and describe their own evidence this way. All 84
were excluded, 83 of them by independent screeners who were never told the family
existed. A keyword filter cannot separate them from research, because they are
about the right things; a screener told what to look for can.

**R-8 — Corrupt record.** The title and the abstract describe different works.
This is a defect in our retrieval, not a judgement about the paper, so the record
is **quarantined for repair rather than counted as a substantive reject** — the
underlying paper may well be in scope once the record is fixed. Validated live:
given `W3153833878` the model returned `keep: false`, `reject_route: R-8`, and
named the mismatch between the BEIR title and the MCP abstract without being
pointed at it.

### Considered and deliberately not adopted

**Pre-LLM-era cutoff.** R-1 already rejects a pre-LLM autonomous agent on its
substance, and a year threshold would discard the historical works the
introduction's recap needs.

**Low citation count or preprint status.** `cited_by` and `peer_reviewed` are
confidence markers, never a reason to reject or to rank. Citation counts
accumulate over time, so ranking by them over-samples older work — the exact bias
this pass exists to remove. 3,089 of 4,151 works are not peer-reviewed and 2,821
are from 2026; a filter on either would delete most of the current field.

**Truncated abstract.** The 105 works at the character cap are truncated by our
own pipeline, not by their authors. They are flagged (`abstract_truncated`) so a
missing result reads as unknown rather than absent.

### The standing tie-break

**When the abstract is genuinely ambiguous, keep it and set `confidence` to
`low`.** A wrong keep costs one row in a catalogue. A wrong reject silently
removes evidence and nothing downstream can detect it. Surveys and reviews of
LLM-agent systems are kept and marked `evidence_role: related-work`; they are
related work, not evidence about a mechanism.

---

## 4. The extraction schema

One JSON object per work, emitted under a strict JSON schema passed in Ollama's
`format` field so the shape is enforced by grammar-constrained decoding rather than
by a prompt asking nicely.

```json
{
  "id": "W4390832285",
  "keep": true,
  "reject_route": null,
  "language_is_english": true,
  "abstract_truncated": false,
  "context": "industry",
  "context_detail": "WeChat Pay production mobile app, user-acceptance testing",
  "mechanism": "...",
  "experimental_setup": "...",
  "results": "...",
  "takeaways": "...",
  "has_evaluation": true,
  "controls": ["head-to-head-same-instances"],
  "base_models": ["GPT-4o"],
  "categories": ["C", "D"],
  "evidence_role": "primary",
  "confidence": "high",
  "notes": null
}
```

**`context`** — one of `industry`, `healthcare`, `enterprise`, `academia`,
`government`, `education`, `finance`, `robotics-embodied`, `software-engineering`,
`toy-benchmark`, `simulation`, `unstated`. A closed vocabulary so the counts are
countable; `context_detail` carries the free text, because "healthcare" and
"triage in a live emergency department" are different facts.

**`mechanism`** — what the work proposes or studies, in one or two sentences. Name
the construct: "a hierarchical memory with an explicit eviction policy over a
fixed token budget", not "a novel memory approach". Where the work proposes
nothing and instead measures or critiques something, say what it measures.

**`experimental_setup`** — the benchmark or task, the number of instances or
episodes, the base models, what it was compared against, and who or what judged
the output. **Name what the abstract omits, in the same field**: "SWE-bench
Verified, baseline unstated, N unstated". This is the field the old schema lacked
and it is what makes §6's selection possible.

**`results`** — what was measured, with the conditions the source states. Every
number carries its benchmark, its base model and its N where the source gives
them. `"+16.0 MedQA points on GPT-3.5"` is an extraction; `"large gains"` is not.
**Where a number arrives without its conditions, record the number and name the
missing condition** — that absence is itself a finding. `null` when nothing was
measured.

**`takeaways`** — what a builder should conclude, in one or two sentences. The
work's own claim, not the screener's judgement of it.

**`has_evaluation`** — new. True when the abstract reports any measurement of its
own. A design proposal with no evaluation is legitimate evidence that a position
exists and is kept, but it must not be counted in any denominator of works that
could have run a control. The old pass could only approximate this by looking for
a digit.

**`controls`** — which of these the work states it runs, `[]` when none:
`cost-matched-baseline`, `equal-budget-comparison`, `head-to-head-same-instances`,
`repeated-runs`, `human-agreement`, `adaptive-attack`, `ablation`. Report only
what the source states. §8 calibrates this field specifically.

**`base_models`** — the models measured on, as the source names them. `[]` when
unstated, which is itself the finding: the old pass found the model unstated in
3,405 of 4,119 kept works.

**`categories`** — **every one of the nine that the work touches, not just the
primary one.** Multiple keys are expected; the fresh-context probe returned a mean
of 2.3 per kept work. The old pass's category counts are the one part of its
output this pass must replace wholesale, because they drive every denominator in
the overview section.

**`confidence`** — `high` when the abstract states these plainly, `medium` when
structure was inferred from a terse abstract, `low` when the record was kept under
the ambiguity tie-break.

### The nine categories

| Key | Category |
|---|---|
| `A1` | Authorization, identity and isolation |
| `A2` | Adversarial input and supply chain |
| `B` | Durable execution and recovery |
| `C` | Multi-agent coordination |
| `D` | Evaluation, and what a result supports |
| `E` | Operations, observability and governance |
| `F` | Memory, retrieval and context |
| `G` | Tool surface and planning structure |
| `H` | Humans around the agent |

### Two schema details that are not cosmetic

**Cap every free-text field with `maxLength`.** Grammar-constrained decoding
guarantees the shape but not the length: an uncapped `results` field ran past
`num_predict` and returned JSON truncated mid-string, which parses as a hard
failure. Measured: uncapped, 1 of 3 records was unparseable; capped at
`mechanism` 400, `experimental_setup` 400, `results` 500, `takeaways` 300,
`context_detail` 160 with `num_predict` 1200, **12 of 12 parsed**.

**`reject_route` is nullable with an enum.** Present exactly when `keep` is false,
`null` otherwise, enforced by the schema rather than checked afterwards.

---

## 5. Architecture

### One paper, one context

Every work is one request carrying the brief and exactly one record — title and
abstract, nothing else. No context ever sees a second paper, so no decision is
made on a context filled by earlier decisions. Each request builds its own message
list from scratch; there is no conversation, no memory and no shared state between
records.

```mermaid
flowchart TB
  M[(manifest.jsonl<br/>4,151 works)] --> F{mechanical filter M-1}
  F -->|48 duplicates| X[(recorded, not screened)]
  F -->|4,103 remain| Q[work queue, ordered by id]
  Q --> P[bounded worker pool]
  P --> R1["request: brief + ONE title/abstract<br/>format = strict JSON schema<br/>think=false, temperature=0, num_ctx=4096"]
  R1 --> V{parses + validates?}
  V -->|yes| W[(screening/*.jsonl<br/>one line per work)]
  V -->|no, retry once| R1
  V -->|no, twice| QU[(quarantine/ + raw text)]
  W --> C[verify: coverage, schema,<br/>grounding, calibration §8]
  C --> S[stratified selection §6]
```

Each worker writes its line the moment the response parses and validates. A run
that dies loses the calls in flight, not the run: re-running skips every id
already on disk, exactly as the batched second screening did
(`search/second_screening.py`, removed 2026-09-05;
`git show 96d1db8:search/second_screening.py`).

### The server

`qwen3.8:27b` on Ollama 0.33.2 at `$EMBED_ENDPOINT`. Measured from the
server: 27.3B parameters, Q4_K_M, `qwen35` family, 19.5 GB resident entirely in
VRAM, capabilities `completion, tools, thinking, vision`.

Request settings, all measured rather than assumed:

- **`think: false`.** The model has thinking capability. Screening is a
  classification against a written brief, and reasoning traces cost generation
  tokens that are the binding constraint (§7).
- **`num_ctx: 4096`.** The model is loaded with a **262,144-token context
  window** for prompts whose 95th percentile is 577 tokens and whose maximum is
  about 715. 4,096 holds the brief, the largest abstract and the longest output
  with room to spare.
- **`temperature: 0`** for reproducibility, with the standing caveat that this
  makes one run repeatable without making the decision deterministic across
  model or server versions.
- **`format`** carrying the §4 schema, not a prompt instruction to emit JSON.

### The runner

A new script, `search/abstract_screening.py`, following the shape of the two
scripts already in the repo:

```
python3 search/abstract_screening.py plan        # what remains, by category
python3 search/abstract_screening.py filter      # apply M-1, record it
python3 search/abstract_screening.py calibrate   # §8 gate, 60 records, MUST pass first
python3 search/abstract_screening.py run --concurrency N [--limit N]
python3 search/abstract_screening.py verify      # coverage, schema, grounding
python3 search/abstract_screening.py select      # §6 stratified reading list
```

Output goes to `$SURVEY_STORE/screening3/`, beside the existing
`extractions/`. **Nothing overwrites the second screening's rows**: the two passes
are compared, not merged, and that comparison is a result (§1).

---

## 6. From nominations to a full-text reading list

The screener no longer nominates works for full reading: a seat that has seen one
abstract cannot know what the other 4,150 look like, and the nomination field was
removed for that reason. Selection is made afterwards from the extracted rows, and
it is **stratified by category, not ranked on one score**.

Within each of the nine categories, order the candidate works by, in order: a
measured comparison with stated conditions; a scarce control (`repeated-runs`,
`cost-matched-baseline`, `equal-budget-comparison`, `adaptive-attack`); a
non-`toy-benchmark` context; and a base model from the recent generation, since
the project's standing rules require results to be read against their model era.

Take a fixed quota per category rather than a global top-N. A global ranking would
hand the reading list to the two largest categories and leave multi-agent
coordination unread, and that is one of the categories never read in full text.
The quota is set when the counts are in, and **the categories not selected are
reported with their counts**.

---

## 7. Feasibility, measured

All figures from `$LLM_HOST` on 2026-08-29, using the §4 schema and real
abstracts drawn from the manifest.

### Client-side parallelism does not work, and this is the finding that shapes the run

| Concurrency | Calls | Wall | Median latency | Aggregate | Corpus estimate |
|---:|---:|---:|---:|---:|---:|
| 1 | 2 | 21.3 s | 10.7 s | 20.6 tok/s | 12.3 h |
| 8 | 16 | 174.0 s | 84.9 s | 22.1 tok/s | 12.5 h |
| 16 | 32 | 380.9 s | 174.9 s | 22.4 tok/s | 13.7 h |

**Aggregate throughput is flat and latency scales linearly with concurrency.** The
server is processing one request at a time and concurrent clients merely queue
behind each other. Sending 16 requests instead of 1 makes each 16 times slower and
finishes no sooner. A twelve-record run under the final capped schema gives a
median latency of **11.2 s** and **12 of 12 parsed**, so the realistic serial
figure is about **320 records per hour and 13 hours for the corpus**.

### Why, and why `OLLAMA_NUM_PARALLEL` does not fix it

The obvious fix was tried and **measured to do nothing**. Setting
`OLLAMA_NUM_PARALLEL=8` in a systemd drop-in and restarting the service leaves
throughput unchanged: 20.6, 22.2 and 22.0 tok/s at concurrency 1, 4 and 8, with
latency still linear. The server log says why. Ollama reads the variable and then
launches its backend with one slot anyway:

```
starting llama-server ... -c 4096 -np 1 \
  --spec-type draft-mtp --spec-draft-n-max 4 --spec-draft-backend-sampling
llama_context: n_seq_max = 1
```

`qwen3.8:27b` ships a multi-token-prediction draft head and Ollama enables
speculative decoding for it automatically. The backend's speculative path cannot
run multiple sequences, so `-np 1` is forced regardless of the environment
variable. Speculative decoding is doing real work — mean accepted draft length
3.13, acceptance 0.60, worth roughly 3× on single-stream decode — but it is
mutually exclusive with batching in this engine.

So the throughput ceiling is structural, not a misconfiguration:

| | Ollama today | What the hardware allows |
|---|---|---|
| Slots | 1, forced | many |
| Decode | 25.7 tok/s single stream | batched, weights read once per pass |
| Prompt eval | 553 tok/s, never the bottleneck | same |
| Corpus | 13 h | 1–2 h |

Decode here is memory-bandwidth bound: the weights are re-read for every forward
pass, so serving one sequence per pass wastes almost all of the bandwidth. Batching
is the entire fix, and it needs an engine that batches.

### The fix is vLLM, and the machine is already provisioned for it

Verified on the box rather than assumed:

- `nvcr.io/nvidia/vllm:26.04-py3` is **already pulled** (19.1 GB), so nothing has
  to be built on aarch64.
- Inside it, vLLM 0.19.0 and torch 2.12 start and see the GPU: `NVIDIA GB10`,
  compute capability 12.1, 130.7 GB.
- `Qwen/Qwen3.8-27B-FP8` is published upstream. FP8 is native on Blackwell, the
  weights are about 27 GB, and 2.5 TB of disk is free.

vLLM is built for exactly this shape of job: thousands of independent prompts,
continuous batching, and structured output through `guided_json`, which replaces
Ollama's `format` field with no change to §4's schema. Serving settings that
follow from §2's measurements: `--max-model-len 4096`, which clears the longest
input (2,524 tokens) plus the longest output with room to spare, a large
`--max-num-seqs`, and the same brief and schema.

**Expected, not yet measured: 1–2 hours for the corpus instead of 13.** The honest
statement is that this is an inference from where the bottleneck sits, and §7's
scaling table is the thing to re-run against vLLM before the number is quoted
anywhere.

### If vLLM is not stood up

Thirteen hours on Ollama is affordable as an overnight run and needs no new
software. The runner is resumable by construction, so it can also be run in slices
across several sessions with no loss. Nothing else in this plan changes — the
brief, the schema and every check in §8 are engine-independent.

### Model choice, and the confound it introduces

The second screening ran on Claude Opus 5 at high effort. This pass runs on a
27B Q4_K_M open-weights model. **That changes two variables at once** — the
context architecture and the model — so a difference between the two passes
cannot be attributed to either on its own. This matters because §1 makes the
comparison load-bearing for interpreting the screening result.

**Mitigation, and it is cheap.** The 105 records that have a full-text reference
coding are the calibration set. Run those 105 twice, once on `qwen3.8:27b` and
once on the same clean-context architecture with the stronger model, and compare
both against the full-text coding. 105 records is about 20 minutes on the local
server and a few dollars on the API. That turns an uncontrolled confound into a
measured one, distinguishing evidence that abstract depth is the limit from
evidence only that this pipeline did not find the controls.

---

## 8. Verification

The pass is not done when the rows exist. The first check is a gate that runs
*before* the corpus run; the rest run after.

### The calibration gate, before committing the run

**60 records, fresh contexts, read by a human before the corpus run starts.**

This gate has already earned its place. Run against the survey/non-paper/control
split, it caught R-6 rejecting **8 of 40 survey-titled works** and **18 of 40
outright**, and marking only 2 of 22 kept surveys as related-work. R-6 was retired
as a result (§3, M-2). A corpus run under that brief would have deleted a large
part of the related-work literature and the loss would have been invisible in the
output, because a rejected record leaves no row to inspect.

The gate passes when, on the 60: surveys and reviews are kept, and marked
`related-work`; every reject route is defensible on the abstract alone; and the
reject rate is inside a stated band. **The rate is not yet established** — the
early 12-record probe gave 3 of 12, of which two were R-6 misfires now impossible,
and the fresh-context probe on the second screening's brief gave 6 of 60. This
gate is what establishes it, and it re-runs whenever the brief or the serving
engine changes, because both alter the sampling path.

### The defect the gate did not catch until it was told to look

The first four gate runs passed. They checked survey rejects, the reject rate and
quarantines, and on all three the brief was fine. **The `controls` field was
meanwhile close to worthless, and 418 records were screened before anyone looked
at it.**

The brief named the seven controls as bare enum values and defined none of them.
The screener had to infer what `head-to-head-same-instances` meant, and mostly did
not tag it: of 130 kept records whose abstracts carried explicit comparison
language — "outperforms strong baselines", "compared against" — **exactly one** was
tagged head-to-head, while `ablation` absorbed 43% of all rows as a catch-all.

Adding an operational definition for each control, keyed to what an abstract
describes rather than to the word it uses, and including the negative cases (a
fixed seed is not repeated runs; a static attack set is not an adaptive attack):

| | undefined enum | defined |
|---|---:|---:|
| head-to-head, among abstracts reporting a beaten baseline | 1/130 (0.8%) | 19/22 (86%) |
| ablation, share of all rows | 43% | ~7% |

**The gate now fails automatically if under 40% of abstracts carrying comparison
language are tagged head-to-head.** The 418 affected rows are kept as
`rows.DISCARDED-undefined-controls.jsonl` rather than deleted: paired against the
re-run on the same works, they measure what a definition-free enumeration costs,
which is a reportable result about schema design for extraction pipelines.

The general lesson is the one this pass keeps relearning: **a gate only tests what
it is told to test.** Reject-rate and survey checks say nothing about whether a
field carries meaning, and the field that failed was the one every downstream
claim depends on.

### Field validity, audited on the re-run

Checked over the first 107 rows of the corrected run:

- **`mechanism` is well grounded** — the share of mechanism tokens present in the
  work's own abstract has a median of 0.83 and a 10th percentile of 0.67, with no
  row below 0.4.
- **`has_evaluation` discriminates** — 28% of rows marked true carry a metric
  pattern in their abstract, against 0% of those marked false.
- **`context` recovered** after the instruction was widened to let the title count:
  "unstated" fell from 92% of rows to 12%, and `toy-benchmark` is the modal value.
- **One row in 107** marked `has_evaluation` false while carrying a `results`
  string. This is a logical contradiction but a rare one, and it is reconciled at
  analysis time rather than by a mid-run validation change, which would quarantine
  records for a defect that does not affect the fields they are used for.

### After the run

**Coverage.** Every manifest id has exactly one row, one mechanical filter record,
or one quarantine entry. No row outside the manifest, no unparseable line left
unaccounted. This is the check that caught two workers writing rows from an elided
read in a prior worker run.

**Schema.** Every row validates against §4: closed vocabularies really closed,
`reject_route` present exactly when `keep` is false, `results` null rather than
absent when nothing was measured.

**Grounding, against a measured baseline.** Both checks below already exist as
one-off scripts and both have a number from the old pass to beat:

| Check | Old pass | This pass must not be worse |
|---|---|---|
| Median token overlap, extraction against own abstract | 0.363 | ≥ 0.363 |
| Rows matching a sibling abstract better than their own | 8 of 4,119 (0.19%) | — |
| Rows with a number absent from their own abstract | 26 of 2,513 numeric rows (1.0%) | — |

The sibling check is weaker here by construction, since no context ever holds a
sibling, so a non-zero result would mean something quite different from what it
meant last time. That is the point of running it.

**Calibration of `controls` against full text.** The 105 full-text
category-readings are the reference. Report the confusion matrix, recall,
precision and Cohen's $\kappa$ under the existing number check, so the two
passes are directly comparable on the field that matters
most. **This is the experiment of §1** and its result is written up whichever way
it falls.

**Calibration against the second screening.** Both passes have a decision for all
4,151 works, so the disagreement is directly measurable. Report the confusion
matrix and $\kappa$. **Where this pass rejects and the last kept, sample and read
the disagreements** — that sample is the evidence that the clean-context
architecture fixed a real defect rather than trading one bias for another.

**Human spot-check.** The authors read a random 20 kept and all rejects in one
category. The reject rate is a headline number in the method section and needs
authors who have looked at what was thrown away.

---

## 9. Open questions

1. **Stand up vLLM, or accept a thirteen-hour Ollama run?** Client concurrency and
   `OLLAMA_NUM_PARALLEL` have both been measured and neither does anything, because
   speculative decoding forces a single slot (§7). vLLM is the only path to a
   one-to-two-hour run, and the container and hardware are already verified. The
   cost is standing up a second serving stack and re-running the calibration gate
   on it, since the engine change alters the sampling path.
2. **Run the 105-record calibration set on both models (§7)?** About 20 minutes
   locally plus a small API cost, and it distinguishes model effects from
   context-architecture effects.
3. **The full-text quota per category** (§6) — set it once the counts are in, or
   fix it now at, say, 15 per category for 135 works?
4. **What happens to the second screening's rows?** This plan keeps them and
   compares. They should not be deleted: their disagreement with this pass is
   itself a measurement retained by the evidence pipeline.
