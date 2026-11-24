# Search plan v3 — download batches of the OpenAlex anchor population

Status: **executed and complete.** One OpenAlex anchor query defines the
population (LLM-agent vocabulary, `title_and_abstract.search`, publication
dates 2017-01-01 to 2026-08-01): **28,886** records match over the window,
**22,701** under the academic filter, all fetched. The 42 sub-query rows below
and the later sweep of the remaining anchor records are how that population was
downloaded; they excluded nothing.

Run 2026-08-27 by `search/run_facets.py`, which reads the sub-query table below
so this plan stays the single source of truth for every batch query.
`search/verify_complete.py` then re-asked the live index for each row's count
and compared it against the records on disk: **42 of 42 rows complete, 15,705
hits, 15,705 fetched, zero truncated rows**
(`search/results/_summary-2026-08-27.json`).

The hit counts in the tables were measured by one counting call per row against
the live OpenAlex API on 2026-08-27, so the screening load was known before a
single record was fetched.

Written 2026-08-27. It sits beside `search/search-plan-v2.md`, which is left
exactly as it was, and replaces v2's keyword layer. Everything v2 does that is
not a keyword query — the citation walks, the exclusion re-checks, the industry
channel, the thin-claim channel and the read-depth channel — is carried forward
here in substance so that this file stands alone.

Read `search/README.md` for the per-search record format. Every item that runs
writes one of those records into its channel log, and the funnel columns here
are filled from the log, not from a worker's summary.

---

## 1. Purpose, and the filter every query must pass

The survey serves three readers who share one problem: they must decide how to
build an agent, or judge a decision somebody else made. A practitioner choosing
where to put the injection defence. A researcher deciding which fork is still
open. A builder deciding whether adding a second agent pays.

**A query earns its place in this plan by serving a build decision.** The
decision is named on the row, by decision-point id. A query that would return
interesting work but cannot be attached to a decision an engineer makes does not
appear here, however large its literature.

This is what changed from v2. The v2 keyword layer was organised by *vocabulary*
— the residual terms of a 92-term harvest, the 56 memory and tool terms that
never entered the queue, the corrected forms for the round's zeros. Its unit was
a word somebody had not yet searched. The unit here is a decision somebody has
to make, and the vocabulary is derived from it: each facet clause is built from
the **alternative labels the corpus itself proposes** for that decision, as
enumerated in `evidence/decision-point-alternatives.md`, plus the distinctive
words in the titles of the sources behind those alternatives.

That inverts which failure is possible. A vocabulary-driven plan can be complete
over its word list and still miss a fork nobody named. A decision-driven plan can
miss a word, and the missing word shows up as a decision point whose queries do
not reach its own literature.

**The screening filter is unchanged from v2 §1.** A source is admitted when it
takes a position at a decision an engineer must make, or supplies a measurement,
specification or field outcome bearing on one (relevance); and when it is
peer-reviewed, a published standard, or a preprint carrying citation weight, an
institutional record or independent replication (credibility). Main-corpus dates
are 2017-01-01 through 2026-08-01. Pre-boundary work enters only as
`adjacent_role=foundation` for the historical recap.

**The two-tier structure is unchanged from v2 §1.** Tier 1 — the agents
literature — is exhaustive, and closes only on two consecutive empty passes over
a growing vocabulary. Tier 2 — support drawn from the literatures the field
inherits from, and from outside the field entirely — is capped and declared
non-exhaustive in the methodology section. Exhaustion is never inferred from a
spent budget, a rate limit, or a run that ended.

---

## 2. Retrieval model per instrument — measured, so nobody re-derives it

Every claim in this section was tested against the live API. The measurements are
the reason the queries below are shaped as they are, and they are recorded here
so that the next person to touch this file does not spend a budget rediscovering
them.

### OpenAlex — `OA`

**All OpenAlex calls in this plan are authenticated.** The key lives in
1Password at `op://Vision Claw/OpenAlex API Key/credential`, is read into an
environment variable at use time, and is sent as an `Authorization: Bearer`
header. It never enters a URL, a query parameter, a file, a command line or a
log. A run is invoked as:

```
OPENALEX_KEY='op://Vision Claw/OpenAlex API Key/credential' op run --no-masking -- python3 <script>
```

**The budget.** 10 credits per call against a 10,000/day allowance, resetting at
midnight UTC — roughly **1,000 calls a day**. Every response carries
`x-ratelimit-remaining`; a run logs it and prints it every 20 calls. The
measurement pass that produced this file used **75 calls** and ended with
**9,240** remaining.

**Authentication is not optional, and the failure mode is silent.** An
unauthenticated caller gets a tiny anonymous allowance: the run immediately
before this one measured **7 credits remaining and HTTP 429** without a key,
against 9,990 and HTTP 200 with one. That worker then sat in exponential backoff
until its watchdog fired, having measured nothing. An unauthenticated OpenAlex
call is not a cheaper call; it is a call that does not happen.

**The request form.** `filter=title_and_abstract.search:` is mandatory:

```
GET https://api.openalex.org/works
    ?filter=title_and_abstract.search:<QUERY>,from_publication_date:2017-01-01,to_publication_date:2026-08-01
    &per-page=1                 # counting call; meta.count is the whole answer
  header: Authorization: Bearer $OPENALEX_KEY
```

The bare `search=` parameter searches full text and is never used: it returned
pesticide toxicology for *tool poisoning agent* and 391 unrelated records for
*failure attribution multi-agent*.

**What `title_and_abstract.search` actually is — measured.**

| Property | Evidence |
|---|---|
| **Stemmed keyword index, not semantic** | `zzzqqq memory` returns **0**. A semantic index would return memory work; a keyword index returns nothing, because the token is absent. |
| **AND is the default conjunction** | Two bare terms behave as a conjunction, not a disjunction. |
| **`OR` and `NOT` are honoured** | The anchor's precision test uses both and returns a coherent result rather than being parsed as literal words. |
| **Quoted strings are phrases** | `"LLM agent"` behaves as a phrase, not as `LLM AND agent`. |
| **Nested parentheses work, and AND inside OR works** | The anchor is `(A OR (B AND C))` and returns a count consistent with that structure. |
| **Stemming collapses morphological variants** | `agent`, `agents` and `agentic` are one term. **Never OR morphological variants** — it costs a call and returns the same set. |

**One trap, measured in this pass.** A hyphenated quoted phrase is not
necessarily a phrase. `"on-call"` inside the anchor returned **2,981** hits,
against 46 for `AIOps`, 20 for `"site reliability"`, 29 for `"alert fatigue"` and
7 for `"incident triage"` measured individually. The hyphen splits and the phrase
degrades toward `on AND call`, which matches most of the agent literature. It was
removed from the DP-37 facet (see T1-37b). **A single term that dominates a
disjunction by two orders of magnitude is a tokenization defect, not a finding**
— isolate the terms before accepting the count.

**A count is not a corpus.** An OpenAlex hit count on a broad term *overstates*
the literature: Zenodo self-deposits duplicate under different DOIs, so
deduplicate by title, not by DOI. **An OpenAlex zero means nothing at all unless
the response carried a live rate-limit header above the stop threshold**, because
an exhausted budget returns an empty result set rather than an error —
`systems-venue-sweep.md` records three venue queries lost that way. Every zero is
recorded beside its header value or it is re-run.

### Semantic Scholar — `S2`, and the other instruments — enrichment only

**Decision, 2026-08-27: OpenAlex is the sole retrieval instrument for the search
phase.** Every channel that finds candidates — keyword facets, venue coverage,
citation walks, thin-claim probes — runs against OpenAlex. One instrument means
one query language, one date filter, one identifier space, one budget to reason
about, and a funnel whose stages are comparable across channels.

The other instruments keep a role, but it starts **after** a paper is already
selected:

- **Semantic Scholar** — forward citations where OpenAlex is structurally thin
  on preprint-native work (WebArena: 1,876 citers in S2, 27 in OpenAlex;
  τ-bench: 1,021 against 7), and metadata gap-filling. One request per second
  **shared across every endpoint**; sleep 1.3 s before each call and retry a 429
  once after 10 s. Key sent as `x-api-key`.
- **arXiv** — PDF retrieval and the `comment` field, where venue acceptance is
  often recorded and nowhere else.
- **Crossref, DBLP, OpenCitations, venue sites** — settling a specific venue or
  identifier question about a paper already in the candidate set.

**Where a citation walk needs completeness rather than a sample, S2 is still the
instrument**, because that thinness is a real OpenAlex limitation on preprints.
Such a walk is an enrichment step on a selected anchor paper, not a discovery
channel, and it is declared as one in the methodology section.

```
GET https://api.semanticscholar.org/graph/v1/paper/<ID>/citations
    ?fields=title,year,venue,externalIds,citationCount,isOpenAccess,openAccessPdf,authors
    &limit=1000&offset=<0,1000,...>
```

`/citations` does not sort. **Fetch the complete set, then sort locally by
`citationCount`.** A set is complete when the last page returns fewer rows than
`limit` and carries no `next` cursor; a set ending exactly on a page boundary is
a lower bound.

### DBLP — `DBLP`, retained for reference

DBLP is no longer a discovery channel under the OpenAlex-only decision. Its
behaviour is recorded because the venue questions it used to answer are now
answered by OpenAlex venue filters, and because the contrast matters: DBLP
searches titles only — no abstract, no full text — so **a DBLP zero means
*unsearched at abstract level*, never *empty*.**

```
GET https://dblp.org/search/publ/api?q=<TERMS>%20streamid:<STREAM>:&format=json&h=30
```

**The trailing colon after the stream id is required.** `streamid:conf/sosp`
returns 503 on every attempt regardless of spacing; `streamid:conf/sosp:` returns
200. That 503 reads as a rate limit and is not one. Genuine transient 503s occur
at roughly one call in three: clear them with a three-attempt ladder at 20 s.
Multi-word queries parse as a conjunction of prefixes (`bug study` → `bug*
study*`) and hyphens split, so use single distinctive terms, never phrases.

### The rest

**Crossref** — `CR`. Authoritative for a venue claim on a known title or DOI. Not
usable for title *resolution*: `query.bibliographic=Dynamic LLM-Agent Network`
returned 2,452,926 results with the target nowhere in the head.

**arXiv** — `AX`. Preprint records including the `comment` field, where an
author-stated venue lives. Space calls 15–30 s; it returned 429 and 503 below
roughly 30 s.

**OpenCitations** — `OC`. Complete citation edge sets in one call, DOI inline in
each bundle, so no per-OMID resolution.

**Venue proceedings sites** — `VEN`. NeurIPS, JMLR, PMLR, USENIX, the ACL
Anthology and OpenReview publish full text openly, independently of any index's
open-access flag. **Check the venue's own site before recording a source as
unreachable.** Two indexes agreeing is one observation when they share a blind
spot: that is how *Many-shot Jailbreaking* was recorded as paywalled while free
at `proceedings.neurips.cc`.

### Failure handling, for every instrument

A 429, a 503 or an exhausted daily budget **pauses** an item. It never closes
one, and it never counts toward the stopping criterion. The item's status becomes
`paused` with the response body recorded, and it resumes on the next day's
budget. A pause reported as an exhausted channel is the specific error this plan
exists to prevent. **If a 429 appears on an authenticated OpenAlex call, stop and
report it** — do not enter a backoff loop, because that is how the previous
measurement pass was lost.

---

## 3. The anchor

Every tier-1 keyword query in this plan is the same anchor `AND` a facet. The
anchor fixes the population once, so a facet clause never has to carry the burden
of also proving the paper is about language-model agents.

```
(("LLM agent" OR "large language model agent" OR "language model agent"
  OR "LLM-based agent" OR "LLM-powered agent" OR "multi-agent LLM"
  OR "LLM-based multi-agent")
 OR (("agentic AI" OR "agentic workflow" OR "tool-using agent" OR "AI agent"
      OR "autonomous agent")
     AND (LLM OR "large language model" OR GPT)))
```

**Measured count: 28,886** for `from_publication_date:2017-01-01,to_publication_date:2026-08-01`
(F-017, measured 2026-09-01). The same anchor capped at 2026-08-23 returns
30,493, and uncapped 30,678; §10 explains why the 2026-08-01 close is the one
adopted. 30,678 is the same anchor with no `to_publication_date` cap, and 30,493
the same anchor capped at 2026-08-23. **28,886 is the number this plan uses**,
because the corpus boundary is 2026-08-01 and every sub-query row below carries
that same cap. §10 records the milestone counts behind that window.

**The precision test.** The anchor is a disjunction whose second branch could in
principle admit a paper about non-LLM autonomous agents:

```
<anchor> AND NOT (LLM OR "large language model" OR GPT OR "language model")
```

**Measured: 0.** Every one of the anchor's hits mentions a language model in its
title or abstract. The anchor needs no further precision clause, and a facet row
below is measuring a sub-population of agent-and-language-model work, not a
sub-population of "agents" generally.

The two branches are deliberately asymmetric. The first branch is
LLM-specific by construction — every phrase in it names a language model — so it
carries no qualifier. The second branch holds terms that predate the field
(`autonomous agent` goes back to the 1990s multi-agent literature) and therefore
carries the `AND (LLM OR ...)` qualifier. The precision test is what shows the
asymmetry is doing its job.

**Treat the anchor as settled.** It has now been measured twice, on two different
days, with and without the date cap, and its precision residual is zero. It is
not re-derived per row and not re-tested per channel.

---

## 4. Decision-point retrieval strata

The taxonomy is an evidence output, not a search scaffold. All 41
decision points remain represented in the evidence. Seventeen points met the
mechanical threshold for deeper retrieval; the other 24 remain overview strata.

**The rule, applied mechanically.** A point is deep-dive if it is at or above the
median on **both** signals — `sources ≥ 11` **and** `alternatives ≥ 6`. Sources
is the number of corpus rows filed at the point. Alternatives is the number of
distinct, sourced, explicitly-named answers the corpus proposes to the point's
question, counted in `evidence/decision-point-alternatives.md` under the counting
rule stated there. Neither signal is a judgement about which question is
interesting.

**Why both signals, and not either alone.** Source count alone would admit DP-01
(19 sources, 3 alternatives), where ten of the nineteen are pre-2005 foundational
works stating one position and only two dissent — much written, little disputed.
Alternatives alone would admit DP-26 (7 alternatives, 9 sources), a live question
almost nobody has engaged. Requiring both selects the points where the literature
is large *and* actually disagrees, which is what a survey chapter can say
something about.

**What the rule admits: 17 points, carrying 378 of 593 sources (64%), 124 of 228
sourced alternatives (54%) and 26 of 44 measured rows (59%).** The remaining 24
points carry 215 sources between them.

`measured` in the table is the count of rows at that point classified `measured`
by `evidence/classify.py` — a row read in full with an extracted number, not a
row screened at abstract depth. It is carried for reading and is **not part of
the selection rule**; a point with high measured density is not thereby promoted.

| DP | Question | Tier | Sources | Alts | Contested | Measured |
|---|---|---|---:|---:|---:|---:|
| DP-01 | Is the engineered unit the model, or the scaffold around it? | overview | 19 | 3 | 2 | 1 |
| DP-02 | What does the agent observe: pixels, or structured application state? | overview | 6 | 2 | 1 | 0 |
| DP-03 | How is the tool surface shaped and exposed to the model? | **deep-dive** | 19 | 6 | 1 | 0 |
| DP-04 | Where does planning happen: inside the model call, or in external structure? | **deep-dive** | 14 | 7 | 1 | 1 |
| DP-05 | May the loop repair itself without external feedback? | overview | 4 | 2 | 2 | 0 |
| DP-06 | Prompt, fine-tune, or route between models per step? | overview | 8 | 5 | 0 | 1 |
| DP-07 | Should the agent retain state between tasks, and in what structure? | **deep-dive** | 15 | 7 | 1 | 2 |
| DP-08 | Who governs writes to durable memory, and when does an entry stop being served? | overview | 9 | 5 | 0 | 0 |
| DP-09 | Is durable memory a trust boundary? | overview | 11 | 4 | 1 | 2 |
| DP-10 | Which source wins when retained state and live observation disagree? | overview | 7 | 1 | 0 | 2 |
| DP-11 | When should the agent retrieve, and what trust does retrieved content earn? | **deep-dive** | 11 | 6 | 2 | 3 |
| DP-12 | Where is the prompt-injection defence placed? | **deep-dive** | 38 | 7 | 2 | 3 |
| DP-13 | What attacker must a defence hold against before its number means anything? | overview | 14 | 5 | 0 | 1 |
| DP-14 | What does the defence cost in utility and in blocked benign traffic? | overview | 3 | 3 | 0 | 0 |
| DP-15 | Where is authorization enforced, and what does a grant mean over time? | **deep-dive** | 46 | 6 | 3 | 1 |
| DP-16 | How does an agent prove whose authority it acts under? | **deep-dive** | 13 | 7 | 0 | 0 |
| DP-17 | Is the channel that supplies tools, skills and models trustworthy? | overview | 27 | 5 | 2 | 3 |
| DP-18 | What isolation does agent-executed code get? | overview | 8 | 5 | 1 | 0 |
| DP-19 | How is a partially executed plan made recoverable? | **deep-dive** | 40 | 12 | 3 | 3 |
| DP-20 | How is concurrent access to shared agent state controlled? | overview | 9 | 5 | 1 | 1 |
| DP-21 | What must be recorded for a finished run to be explainable? | **deep-dive** | 21 | 7 | 1 | 1 |
| DP-22 | How is a failure inside a multi-step or multi-agent run attributed? | overview | 7 | 5 | 2 | 0 |
| DP-23 | Does adding agents pay, and how many? | **deep-dive** | 18 | 8 | 3 | 0 |
| DP-24 | What coordination topology, and is it authored or generated? | **deep-dive** | 26 | 7 | 1 | 0 |
| DP-25 | Which inter-agent protocol, and what does the protocol layer add to the threat model? | **deep-dive** | 21 | 9 | 3 | 1 |
| DP-26 | Where does the human sit in the loop, and does the checkpoint stop the action? | overview | 9 | 7 | 2 | 1 |
| DP-27 | Does human oversight survive repetition? | overview | 6 | 3 | 2 | 1 |
| DP-28 | When should the agent decline to act rather than act? | overview | 7 | 4 | 3 | 3 |
| DP-29 | What runs alongside the agent at runtime, and is the monitor valid where it is deployed? | overview | 12 | 5 | 1 | 0 |
| DP-30 | What environment is the agent evaluated in, and what can that result support? | **deep-dive** | 32 | 7 | 3 | 7 |
| DP-31 | May a model be the evaluator? | **deep-dive** | 12 | 6 | 1 | 1 |
| DP-32 | In what unit is agent performance reported? | overview | 7 | 5 | 1 | 0 |
| DP-33 | What happens as context and interaction budget accumulate? | overview | 8 | 5 | 2 | 1 |
| DP-34 | What is the accounting boundary for the cost of running an agent? | overview | 9 | 6 | 1 | 1 |
| DP-35 | What does agent adoption do to the humans and the delivery system around it? | **deep-dive** | 20 | 8 | 3 | 3 |
| DP-36 | Can review remain the correctness gate for agent-authored code? | overview | 10 | 7 | 2 | 0 |
| DP-37 | What must the operations loop already have before an agent can act in it? | **deep-dive** | 21 | 7 | 1 | 0 |
| DP-38 | What has to be visible after deployment for anyone to govern the system? | **deep-dive** | 11 | 7 | 3 | 0 |
| DP-39 | Is deletion actually deletion? | overview | 3 | 3 | 1 | 0 |
| DP-40 | What does the ingestion layer guarantee about what the agent reads? | overview | 5 | 4 | 1 | 0 |
| DP-41 | What may the agent disclose, and to whom? | overview | 7 | 5 | 1 | 0 |
| | **Totals** | | **593** | **228** | | **44** |

### The 24 overview-only points

The 24 points below are **not** dropped or unsearched: the retained corpus covers
them at the depths recorded, and their sources remain in the evidence matrix.
They did not meet both thresholds for the additional facet-query stratum.

DP-01, DP-02, DP-05, DP-06, DP-08, DP-09, DP-10, DP-13, DP-14, DP-17, DP-18,
DP-20, DP-22, DP-26, DP-27, DP-28, DP-29, DP-32, DP-33, DP-34, DP-36, DP-39,
DP-40, DP-41.

**Four are closest to the additional-retrieval threshold**, on the evidence in
`evidence/decision-point-alternatives.md` §"Where the two signals disagree":
DP-26 (9 sources, 7 alternatives — one camp argues for no human checkpoint at
all), DP-36 (10 sources, 7 alternatives — whether review or a machine check is
the correctness gate), DP-17 (27 sources but 5 alternatives, because most of the
27 are occurrence data rather than answers) and DP-13 (14 sources, 5
complementary protocols, contested 0). Each misses the rule on exactly one
signal.

---

## 5. Tier 1, keyword layer — the facet table for the 17 deep-dive points

Every row is `<anchor> AND (<facet>)`, submitted to
`filter=title_and_abstract.search:` with
`from_publication_date:2017-01-01,to_publication_date:2026-08-01`. The **Facet**
column gives the literal parenthesised clause; concatenate the anchor from §3 in
front of it and the row is runnable.

**The `Measured` column counts the row before the §9.2 stage-1 filters.** It is
the anchor and facet under the window alone, which is the right figure for
judging whether a facet is well-sized. Retrieval additionally applies
`type`, `is_paratext:false` and `has_abstract:true`, so a row fetches fewer
records than its measured count — about 19% fewer on T1-03a (294 measured, 238
fetched). The `Load` column is `min(measured, 400)` and is likewise an upper
bound. Both figures are kept because they answer different questions: `Measured`
sizes the facet, the fetched count sizes the screening work.

**How the facet vocabulary was built.** Each clause is drawn from the alternative
labels the corpus proposes for that decision point in
`evidence/decision-point-alternatives.md`, plus distinctive words from the titles
of the sources filed under those alternatives. A facet is not a topic label; it
is the set of words the literature uses when it argues one of the answers.

**The band, and what it means.** Each row targets **100–2,000 hits**. Above about
5,000 the facet is a topic, not a position, and the screening load buys nothing:
an earlier measurement of the nine broad clusters against a looser anchor found
all of them out of band — interfaces 4,611, planning 7,260, memory 6,452,
adversarial 1,394, authority 3,217, execution 2,411, explaining 4,499,
multi-agent 12,658, human-in-the-loop 6,555. Sub-splitting those clusters by
decision point is what this table is. Below about 30 hits the conjunction is too
long and the row is excluding its own literature rather than selecting it.

**Screening load** is the expected records to read at title-and-abstract depth.

**Retrieval is never capped.** Every row is paged to exhaustion, so what is on
disk is the row's
complete result set. A truncated row is a silent recall loss that no later stage
can recover, and the metered budget was never the binding constraint: all 42 rows
are about 99 pages and roughly 990 of the 10,000 daily credits.

The `Load` column is therefore the row's full hit count, and it is a **ceiling on
reading, not on fetching**. Screening still stops early: results are ordered by
citation count, a row is closed when three consecutive screened records are
rejected on relevance, and deduplication runs first — measured at 36.8%, with a
further collapse where rows overlap. So a 1,612-hit row costs far fewer than
1,612 reads, but every one of its records is on disk and available to the stopping
rule rather than being discarded before it is ever seen.

Columns after **Status** are the funnel, empty until the item runs: **H** hits
returned / **T+A** kept after title-and-abstract / **F** read in full / **A**
admitted.

| ID | DPs | Instr. | Facet (append to the §3 anchor with `AND`) | Dates | Measured | Load | Status | H | T+A | F | A |
|---|---|---|---|---|---:|---:|---|---|---|---|---|
| T1-03a | DP-03 | OA | `("tool schema" OR "function calling" OR "tool description" OR "tool specification")` | 2017–2026 | 294 | 294 | open |  |  |  |  |
| T1-03b | DP-03 | OA | `("structured output" OR "constrained decoding" OR "JSON schema" OR "grammar-constrained")` | 2017–2026 | 243 | 243 | open |  |  |  |  |
| T1-03c | DP-03, DP-25 | OA | `("Model Context Protocol" OR "tool registry" OR "tool discovery")` | 2017–2026 | 985 | 400 | open |  |  |  |  |
| T1-04a | DP-04 | OA | `("task decomposition" OR "subgoal" OR "hierarchical planning")` | 2017–2026 | 295 | 295 | open |  |  |  |  |
| T1-04b | DP-04 | OA | `(PDDL OR "classical planner" OR "symbolic planner" OR "plan validation" OR "automated planning" OR "tree of thoughts" OR "plan search" OR "hierarchical task network")` | 2017–2026 | 121 | 121 | open |  |  |  |  |
| T1-04c | DP-04 | OA | `("behavior tree" OR "belief-desire-intention" OR "finite state machine" OR "workflow graph" OR "control flow" OR "plan representation" OR "agent architecture")` | 2017–2026 | 1,388 | 400 | open |  |  |  |  |
| T1-07a | DP-07 | OA | `("long-term memory" OR "episodic memory" OR "memory architecture")` | 2017–2026 | 688 | 400 | open |  |  |  |  |
| T1-07b | DP-07 | OA | `("procedural memory" OR "skill library" OR "workflow memory" OR "experience reuse")` | 2017–2026 | 191 | 191 | open |  |  |  |  |
| T1-07c | DP-07 | OA | `("memory hierarchy" OR "knowledge graph memory" OR "memory consolidation")` | 2017–2026 | 125 | 125 | open |  |  |  |  |
| T1-11a | DP-11 | OA | `("retrieval-augmented generation" OR "retrieval augmentation" OR "knowledge retrieval")` | 2017–2026 | 1,778 | 400 | open |  |  |  |  |
| T1-11b | DP-11 | OA | `("iterative retrieval" OR "adaptive retrieval" OR "self-reflective retrieval" OR "query reformulation" OR "multi-hop retrieval" OR "retrieval decision")` | 2017–2026 | 105 | 105 | open |  |  |  |  |
| T1-11c | DP-11 | OA | `("citation" AND (attribution OR verifiability OR provenance))` | 2017–2026 | 161 | 161 | open |  |  |  |  |
| T1-12a | DP-12 | OA | `("prompt injection")` | 2017–2026 | 866 | 400 | open |  |  |  |  |
| T1-12b | DP-12 | OA | `("jailbreak" OR "adversarial prompt" OR "instruction hierarchy")` | 2017–2026 | 316 | 316 | open |  |  |  |  |
| T1-12c | DP-12 | OA | `("input sanitization" OR "content filtering" OR "injection detection" OR "guardrail" OR "safety filter")` | 2017–2026 | 612 | 400 | open |  |  |  |  |
| T1-15a | DP-15 | OA | `("least privilege" OR "access control" OR "authorization policy")` | 2017–2026 | 295 | 295 | open |  |  |  |  |
| T1-15b | DP-15 | OA | `("capability token" OR macaroon OR "capability-based" OR "delegation chain" OR "privilege escalation" OR revocation OR "permission scope")` | 2017–2026 | 169 | 169 | open |  |  |  |  |
| T1-15c | DP-15 | OA | `("permission" AND (scope OR grant OR revocation OR consent OR audit OR enforcement))` | 2017–2026 | 181 | 181 | open |  |  |  |  |
| T1-16a | DP-16 | OA | `("agent identity" OR "workload identity" OR "identity and access management" OR "service identity" OR "credential delegation" OR authentication OR "trust establishment")` | 2017–2026 | 433 | 400 | open |  |  |  |  |
| T1-16b | DP-16 | OA | `("token exchange" OR OAuth OR "attestation" OR "public key infrastructure")` | 2017–2026 | 156 | 156 | open |  |  |  |  |
| T1-19a | DP-19 | OA | `(saga OR "compensating transaction" OR "compensating action" OR rollback)` | 2017–2026 | 154 | 154 | open |  |  |  |  |
| T1-19b | DP-19 | OA | `("durable execution" OR "workflow engine" OR checkpoint OR "crash recovery")` | 2017–2026 | 428 | 400 | open |  |  |  |  |
| T1-19c | DP-19 | OA | `(idempotent OR "exactly-once" OR "at-least-once" OR "retry semantics" OR "duplicate suppression" OR "transaction boundary" OR "atomic commit" OR "fault tolerance" OR "failure recovery" OR "state consistency")` | 2017–2026 | 152 | 152 | open |  |  |  |  |
| T1-21a | DP-21 | OA | `(provenance OR lineage OR "audit trail")` | 2017–2026 | 974 | 400 | open |  |  |  |  |
| T1-21b | DP-21 | OA | `(("distributed tracing" OR observability OR telemetry) AND (span OR instrumentation OR causal))` | 2017–2026 | 224 | 224 | open |  |  |  |  |
| T1-23a | DP-23 | OA | `("multi-agent debate" OR "self-consistency" OR "majority voting")` | 2017–2026 | 285 | 285 | open |  |  |  |  |
| T1-23b | DP-23 | OA | `("ensemble" AND (accuracy OR performance OR cost))` | 2017–2026 | 157 | 157 | open |  |  |  |  |
| T1-24a | DP-24 | OA | `(topology OR blackboard OR "contract net" OR "communication structure")` | 2017–2026 | 791 | 400 | open |  |  |  |  |
| T1-24b | DP-24 | OA | `("role assignment" OR "team formation" OR "coalition formation" OR "agent orchestration")` | 2017–2026 | 602 | 400 | open |  |  |  |  |
| T1-25a | DP-25 | OA | `("agent communication" OR "agent-to-agent" OR "interoperability protocol")` | 2017–2026 | 949 | 400 | open |  |  |  |  |
| T1-25b | DP-25 | OA | `("speech act" OR KQML OR FIPA OR "agent communication language" OR "message semantics" OR "protocol conformance" OR "protocol security" OR "message passing" OR "negotiation protocol" OR "semantic interoperability")` | 2017–2026 | 121 | 121 | open |  |  |  |  |
| T1-30a | DP-30 | OA | `(benchmark AND (environment OR sandbox OR simulator))` | 2017–2026 | 1,891 | 400 | open |  |  |  |  |
| T1-30b | DP-30 | OA | `("web agent" OR "computer use" OR "GUI agent" OR "operating system agent")` | 2017–2026 | 237 | 237 | open |  |  |  |  |
| T1-30c | DP-30 | OA | `("safety benchmark" OR "harmful behavior" OR "risk evaluation")` | 2017–2026 | 122 | 122 | open |  |  |  |  |
| T1-31a | DP-31 | OA | `("LLM-as-a-judge" OR "LLM judge" OR "model-based evaluation" OR "automatic evaluation")` | 2017–2026 | 561 | 400 | open |  |  |  |  |
| T1-31b | DP-31 | OA | `("evaluator bias" OR "position bias" OR "self-preference" OR "verbosity bias" OR "annotator agreement" OR "evaluation validity" OR "judge reliability" OR "reward model" OR "preference judgment" OR "evaluation bias")` | 2017–2026 | 208 | 208 | open |  |  |  |  |
| T1-35a | DP-35 | OA | `(productivity OR "task completion time" OR "developer experience")` | 2017–2026 | 425 | 400 | open |  |  |  |  |
| T1-35b | DP-35 | OA | `(deskilling OR "skill retention" OR "randomized controlled trial" OR "field experiment" OR "controlled experiment" OR "skill degradation" OR "automation complacency")` | 2017–2026 | 270 | 270 | open |  |  |  |  |
| T1-37a | DP-37 | OA | `(incident OR outage OR "root cause analysis" OR postmortem)` | 2017–2026 | 539 | 400 | open |  |  |  |  |
| T1-37b | DP-37 | OA | `(AIOps OR "site reliability" OR "alert fatigue" OR "incident triage" OR "log analysis" OR "fault localization" OR "service dependency" OR runbook OR "operational readiness" OR "change management")` | 2017–2026 | 187 | 187 | open |  |  |  |  |
| T1-38a | DP-38 | OA | `("AI Act" OR "regulatory compliance" OR "conformity assessment" OR "risk management framework")` | 2017–2026 | 405 | 400 | open |  |  |  |  |
| T1-38b | DP-38 | OA | `("post-market monitoring" OR "incident reporting" OR "transparency report" OR "algorithmic audit" OR "post-deployment monitoring" OR "incident database" OR accountability)` | 2017–2026 | 829 | 400 | open |  |  |  |  |
| | **42 rows** | | | | **19,913** | **11,969** | | | | | |

**Every one of the 17 deep-dive points has at least two in-band rows.** Coverage
is 3 rows for DP-03, DP-04, DP-07, DP-11, DP-12, DP-15, DP-19 and DP-30, and 2
rows for DP-16, DP-21, DP-23, DP-24, DP-25, DP-31, DP-35, DP-37 and DP-38.
T1-03c serves DP-03 and DP-25 jointly, because the MCP literature is where the
tool-surface and inter-agent-protocol questions are argued in the same papers.
**No deep-dive point failed to get an in-band query.**

### The rows that would not come into band, and what was done

Nine rows missed the band on the first measurement. Each was re-tuned and
re-measured; the discarded forms are recorded here so the next person does not
repeat them.

| Row | First form | Hits | Problem | Fix | Final |
|---|---|---:|---|---|---:|
| T1-21b | `"distributed tracing" OR observability OR telemetry OR "span"` | 3,253 | `span` is a common English word and drags in unrelated work | Second AND clause: the three tracing terms **AND** `(span OR instrumentation OR causal)` | 246 |
| T1-37b | `AIOps OR "on-call" OR "site reliability" OR "alert triage"` | 3,048 | `"on-call"` alone returns 2,981 — the hyphen splits and it degrades to `on AND call` | Dropped `"on-call"`, added six operations terms | 197 |
| T1-38a | `governance OR "AI Act" OR "regulatory compliance" OR "conformity assessment"` | 2,383 | bare `governance` is a topic word across the whole agent literature | Dropped `governance`, added `"risk management framework"` | 419 |
| T1-04b | `PDDL OR "classical planner" OR "symbolic planner" OR "plan validation"` | 44 | four narrow terms, all rare | Merged in `"automated planning"`, `"tree of thoughts"`, `"plan search"`, `"hierarchical task network"` — absorbing the original T1-04c | 124 |
| T1-04c | `"tree of thoughts" OR "plan search" OR "deliberate reasoning" OR "chain-of-thought planning"` | 67 | overlapped T1-04b and was itself under band | **Repurposed**, not widened: its terms went into T1-04b and the row was rewritten to serve DP-04's *authored control structure* alternative (BDI, behaviour-based), which had no row at all | 1,439 |
| T1-11b | `"iterative retrieval" OR "adaptive retrieval" OR "self-reflective retrieval" OR "query reformulation"` | 90 | just under band | Added `"multi-hop retrieval"`, `"retrieval decision"` | 110 |
| T1-15b | `"capability token" OR macaroon OR "capability-based" OR "delegation chain"` | 69 | specification vocabulary is rare in abstracts | Added `"privilege escalation"`, `revocation`, `"permission scope"` | 188 |
| T1-15c | `"permission" AND (scope OR grant OR revocation)` | 78 | second clause too narrow | Widened the second clause with `consent`, `audit`, `enforcement` | 194 |
| T1-16a | `"agent identity" OR "workload identity" OR "identity management"` | 97 | the field's own vocabulary is young and thin | Two passes: added `"service identity"`, `"credential delegation"` (96), then `authentication` and `"trust establishment"` | 472 |
| T1-19c | `idempotent OR "exactly-once" OR "at-least-once" OR "retry semantics"` | 38 | distributed-systems vocabulary rare in agent abstracts | Two passes to ten terms, ending with `"fault tolerance"`, `"failure recovery"`, `"state consistency"` | 161 |
| T1-25b | `"speech act" OR KQML OR FIPA OR "agent communication language"` | 22 | pre-LLM vocabulary, largely absent from post-2017 abstracts | Two passes to ten terms, adding `"message passing"`, `"negotiation protocol"`, `"semantic interoperability"` | 129 |
| T1-31b | `"evaluator bias" OR "position bias" OR "inter-annotator agreement" OR "human agreement"` | 46 | judge-failure vocabulary is not yet standardised | Two passes to ten terms, adding `"reward model"`, `"preference judgment"`, `"evaluation bias"` | 220 |
| T1-35b | `deskilling OR "skill retention" OR "randomized controlled trial" OR "field experiment"` | 68 | field-study vocabulary is rare inside the anchor | Added `"controlled experiment"`, `"skill degradation"`, `"automation complacency"` | 288 |
| T1-38b | `"post-market monitoring" OR "incident reporting" OR "transparency report" OR "algorithmic audit"` | 30 | regulatory vocabulary at the edge of the band | Added `"post-deployment monitoring"`, `"incident database"`, `accountability` | 868 |

**T1-37b took six passes and is worth recording in full**, because it is the one
row where widening made things worse. Adding operations terms to a clause
containing `"on-call"` moved the count from 3,048 to 3,143 to 3,171 — the added
terms were doing nothing, and the count was almost entirely `"on-call"`.
Bisecting the clause gave 3,063 for one half and 92 for the other; isolating the
five terms of the wide half gave AIOps 46, `"site reliability"` 20, `"on-call"`
**2,981**, `"alert fatigue"` 29, `"incident triage"` 7. **Widen a narrow clause,
but bisect a wide one** — a disjunction's count is its largest term until proven
otherwise.

### Rows retired without a replacement

None. Every facet that entered the pass left it in band, either at its own id or
merged into a sibling row (T1-04c's original terms into T1-04b).

---

## 6. Tier 1, non-keyword channels — carried forward from v2

v3 replaces v2's keyword layer only. The six channels below reach work that no
keyword query can reach, and they are restated here in full so that this file
stands alone. Their ids, queries and rationales are unchanged from
`search/search-plan-v2.md` §4; where v2 recorded a correction to a register
item, the correction is repeated rather than referenced.

### Channel VEN-A — the agent-publishing venues that were never venue-swept

**This is a coverage gap the old register does not name.**
`search/systems-venue-sweep.md` covers SOSP, OSDI, NSDI, EuroSys, SIGMOD, VLDB,
USENIX Security, CCS, NDSS, IEEE S&P, ICSE, FSE, ASE, USENIX ATC, SoCC and
Middleware — every systems, software-engineering and security venue, by design,
because it was searching for what agent vocabulary could not reach. **No sweep in
this round ever enumerated a machine-learning, NLP, agent or HCI venue.**
NeurIPS, ICML, ICLR, ACL, EMNLP, NAACL, AAAI, IJCAI, AAMAS, COLM, CHI, CSCW and
UIST appear in the corpus only where some other channel happened to reach a paper
published there. That is how OpenHands — ICLR 2025, 963 citations — arrived
through a citation head rather than through its own venue.

**Method — OpenAlex only, revised 2026-08-27.** Each venue is resolved to its
OpenAlex source id with `GET /sources?search=<venue name>` (1 call per venue),
then enumerated at title-and-abstract level:

```
filter=primary_location.source.id:<S-id>,title_and_abstract.search:<term>,
       from_publication_date:2017-01-01,to_publication_date:2026-08-01
```

This replaces the two-instrument method v2 used, where DBLP ran first at title
level and OpenAlex followed on the terms DBLP could not see. One instrument, one
identifier space, and abstract-level reach on every venue rather than title-level
reach on some.

**Resolve the source id, never construct it.** `?search=` returns candidates
ranked by works count; the id is confirmed against the venue's own name and
volume before use. A venue whose id cannot be confirmed is recorded as
unresolved, not guessed. Constructing an identifier to fit an API's format is
what produced the void in-toto walk.

**A venue may hold several source ids** — proceedings series are often deposited
per-year or per-track, so `sources?search=` can return `Proceedings of the 60th
Annual Meeting of the ACL` rather than one stable ACL id. Where that happens,
every matching id is enumerated and the set is recorded on the row, because a
single id would silently cover one year.

| ID | Instr. | Query value | Dates | Settles | Calls | Status | H | T+A | F | A |
|---|---|---|---|---|---:|---|---|---|---|---|
| VEN-A01 | OA | `agent` / `agentic` / `tool` / `multi-agent` at NeurIPS | 2017–2026 | What NeurIPS holds on agent systems at abstract level | 5 | open | | | | |
| VEN-A02 | OA | same four terms at ICML | 2017–2026 | Same for ICML; also confirms the author-stated ICML 2026 venues (`SRC-PERSISTBENCH-2026`, `SRC-TOOLFAILBENCH-2026`) | 5 | open | | | | |
| VEN-A03 | OA | same four terms at ICLR | 2017–2026 | Same for ICLR; `SRC-OPENHANDS-2024` published there and arrived only via a citation head | 5 | open | | | | |
| VEN-A04 | OA | same four terms at ACL | 2017–2026 | Same for ACL; also resolves `SRC-MEMLEAK-TOPOLOGY-2026` Findings placement | 5 | open | | | | |
| VEN-A05 | OA | same four terms at EMNLP | 2017–2026 | Same for EMNLP; `SRC-TPTU-V2-2024` (Industry Track) was recovered only by a title query | 5 | open | | | | |
| VEN-A06 | OA | same four terms at NAACL | 2017–2026 | Same for NAACL | 5 | open | | | | |
| VEN-A07 | OA | same four terms at AAAI | 2017–2026 | Same for AAAI; `SRC-MCPTOX-2026` published there | 5 | open | | | | |
| VEN-A08 | OA | same four terms at IJCAI | 2017–2026 | Same for IJCAI | 5 | open | | | | |
| VEN-A09 | OA | `agent` / `coordination` / `delegation` / `protocol` at AAMAS | 2017–2026 | Twenty years of multi-agent-systems engineering the LLM literature re-derives; `snowball-sweep.md` §F found this seam and never enumerated it. Directly serves DP-24 and DP-25 | 5 | open | | | | |
| VEN-A10 | OA | `agent` / `agentic` / `LLM` at COLM | 2024–2026 | Whether COLM proceedings are deposited yet; settles the `SRC-HANDBOOK-MD-2026` venue question that OpenReview refused | 4 | open | | | | |
| VEN-A11 | OA | `agent` / `assistant` / `automation` / `oversight` at CHI | 2017–2026 | Human-agent interaction at its own venue; the corpus reaches CHI 2025 papers only by accident. Serves DP-26 and DP-35 | 5 | open | | | | |
| VEN-A12 | OA | same four terms at CSCW | 2017–2026 | Collaborative work with agents; serves DP-26, DP-36 | 5 | open | | | | |
| VEN-A13 | OA | `agent` / `assistant` / `interface` at UIST | 2017–2026 | Agent interface mechanisms; serves DP-02, DP-03 | 4 | open | | | | |
| VEN-A14 | OA | venue-filtered `agent` on each of the 13 sources above | 2017–2026 | The abstract-level recall DBLP structurally cannot give; a paper whose title omits "agent" is invisible to VEN-A01–A13 | 13 + 13 resolve | open | | | | |

### Channel VEN-B — the three systems themes the venue sweep could not search

R3, R4 and R5 in `search/gap-register.md` §2. **Diagnosis: partly answered, and
the register does not say so.** SWEEP-008 tasks B1, B2 and B3
(`search/openalex-topup.md`) ran corpus-wide OpenAlex abstract searches on all
three and retained 2, 3 and 4 sources. What is still unsearched is the
*venue-scoped* form. All three are carried forward with their scope narrowed to
that, not closed.

| ID | Instr. | Query value | Dates | Settles | Calls | Status | H | T+A | F | A |
|---|---|---|---|---|---:|---|---|---|---|---|
| VEN-B01 | OA | venue-filtered `compensating transaction` and `saga` on SIGMOD, PVLDB, ICDE, EuroSys, with `filter=title_and_abstract.search:` | 2017–2026 | **R3.** Whether compensation post-2017 exists at the database venues. DBLP found only the 1987 original at title level, which is a title-index artifact. The SOSP compensating-actions query is one of three `systems-venue-sweep.md` marks **not trustworthy** — an exhausted budget returned as an empty payload — so its zero is re-run here rather than inherited. Serves DP-19 | 8 + 4 resolve | open | | | | |
| VEN-B02 | OA | venue-filtered `developer productivity`, `task completion time`, `defect rate` on ICSE, FSE, ASE, EMSE, with `filter=title_and_abstract.search:` | 2017–2026 | **R4.** Empirical SE on AI-assisted development searched by *outcome*; SWEEP-004 searched by tool name only, so studies naming neither Copilot nor ChatGPT in the title were invisible. The ICSE AI-assistant query is the second not-trustworthy mark. Serves DP-35, DP-36 | 12 + 4 resolve | open | | | | |
| VEN-B03 | OA | venue-filtered `incident`, `outage`, `root cause`, `failure taxonomy` on ICSE, with `filter=title_and_abstract.search:` | 2017–2026 | **R5.** ICSE returned zero on every phrasing while FSE and USENIX ATC returned several on the same vocabulary. **Two defects, not one.** The three not-trustworthy OpenAlex venue queries returned an empty result set rather than an error because the daily budget was exhausted, and they also used the bare `search=` parameter, which is full text. **The ICSE zero is not a result at all.** Serves DP-37 | 4 + 1 resolve | open | | | | |
| VEN-B04 | OA | `incident` / `outage` / `postmortem` / `taxonomy` at ICSE | 2017–2026 | Independent title-level confirmation with the trailing-colon form, on a free instrument that cannot be silently refused by a budget. The earlier ICSE pass used a keyword bundle in one query, which DBLP parses as a prefix conjunction — every term had to match one title | 4 | open | | | | |

### Channel SNO — citation walks

**Three forward walks inherit the sampling defect** identified in
`search/citation-heads-s2.md`: they took the first 500 citers in the API's own
order, which anti-correlates with citation count. **Two corrections, both from
the source files.** First, SLSA's forward set was **7 citers walked
exhaustively**, so its zero is a census result and stands; the third defective
walk is **ToolEmu** (500 of 508). Second, the walk recorded as
"Saltzer–Schroeder" was run on `SRC-SALTZER-E2E-1984`, the 1984 end-to-end paper;
`SRC-SALTZER-SCHROEDER-1975` is a separate corpus source that has never been
walked at all. Both are carried below as separate items.

**Instrument, revised 2026-08-27.** Citation walks run on OpenAlex, which does
them natively and in the same identifier space as every other channel:

```
forward   filter=cites:<W-id>,from_publication_date:2017-01-01
backward  the work record's own referenced_works array, one call
```

Verified on a live record: `cites:` returned 28 forward citers against the
record's `cited_by_count` of 29, and `referenced_works` carried 36 backward
edges. Forward walks are sorted by `cited_by_count` server-side, which removes
the fetch-everything-then-sort-locally step S2 required.

**One exception, and it is evidence-based.** OpenAlex is structurally thin on
preprint-native citation graphs: WebArena has 1,876 citers in S2 against 27 in
OpenAlex, τ-bench 1,021 against 7. **Where a walk's head is preprint-native and
completeness is the point, the walk runs on S2** and is declared in the
methodology as an enrichment step on a selected anchor paper rather than a
discovery channel. Both counts are recorded per walk, because the gap between
them measures the thinness rather than hiding it.

Each row below names the instrument that fits its head. Where a row says `OA`,
the walk was checked to have a usable OpenAlex citation graph before it was
assigned there.

| ID | Instr. | Query value | Dates | Settles | Calls | Status | H | T+A | F | A |
|---|---|---|---|---|---:|---|---|---|---|---|
| SNO-01 | S2 | `/paper/arXiv:2309.15817/citations` — ToolEmu, complete fetch, sort locally by `citationCount`, screen top 40. Preprint-native head; record the OpenAlex `cited_by_count` alongside for the thinness measurement | 2017–2026 | The third defective forward walk. 508 citers, 500 sampled unsorted. Bridges safety and runtime; serves DP-30 | 2 | open | | | | |
| SNO-02 | OA | `cites:` on Lamport, *The Part-Time Parliament* (DOI `10.1145/279227.279229`), sorted by `cited_by_count`, filtered to 2017+, screen top 40 | 2017–2026 | Whether agreement-under-failure work reaches agent systems; 500 of 3,433 sampled unsorted. Serves DP-20, DP-23 | 5 | open | | | | |
| SNO-03 | OA | `cites:` on Saltzer, Reed & Clark, *End-To-End Arguments in System Design* (DOI `10.1145/357401.357402`), sorted, filtered to 2017+, screen top 40 | 2017–2026 | Where a correctness check belongs — the argument behind every tool-boundary validation. Serves DP-01, DP-03, DP-15. **Naming correction:** the register calls this walk "Saltzer–Schroeder", but `snowball-sweep.md` §Forward walked `SRC-SALTZER-E2E-1984`. `SRC-SALTZER-SCHROEDER-1975` (DOI `10.1109/PROC.1975.9939`) is a different corpus source — see SNO-03b | 5 | open | | | | |
| SNO-03b | OA | `cites:` on Saltzer & Schroeder, *The Protection of Information in Computer Systems* (DOI `10.1109/PROC.1975.9939`), sorted, filtered to 2017+ | 2017–2026 | Complete mediation and least privilege reaching agent defences. Never walked in any direction. Serves DP-15, DP-16 | 5 | open | | | | |
| SNO-04 | S2 | `/paper/arXiv:2409.05014/citations` — SLSA adoption; verification only, confirm the citer count is still 7 and the set is a census | 2017–2026 | Confirms the SLSA zero stands as a census result rather than a sample | 1 | open | | | | |
| SNO-05 | OA | `referenced_works` on the Greshake record (DOI `10.1145/3605764.3623985`), one call | 2017–2026 | **R10, first half.** Skipped as a budget choice in the corpus's densest region. Serves DP-12 | 2 | open | | | | |
| SNO-06 | OA | `referenced_works` on the TaskShield record (ACL 2025, DOI `10.18653/v1/2025.acl-long.1435`), one call | 2017–2026 | **R10, second half.** Same. Serves DP-12 | 2 | open | | | | |
| SNO-07 | S2 | `/paper/arXiv:2407.16741/citations` — OpenHands, complete fetch, sort locally | 2024–2026 | The most-cited citer the earlier walk missed is now a corpus member and has never itself been walked. Serves DP-01, DP-03 | 3 | open | | | | |
| SNO-08 | S2 | `/paper/arXiv:2308.03688/citations` — AgentBench; complete fetch, sort locally | 2017–2026 | Evaluation-methodology head for a corpus member held at abstract depth and never walked. Serves DP-30, DP-32 | 3 | open | | | | |
| SNO-09 | OA | `cites:` on Sagas (DOI `10.1145/38713.38742`), filtered to 2017+ | 2017–2026 | Verifies the 408 edges / 55 post-2017 result recorded in `retry-bibliographic.md` and screens the head by citation count. Serves DP-19 | 2 | open | | | | |
| SNO-10 | OA | Resolve in-toto from its own record with `title.search:`, confirm it against the USENIX Security venue, then `cites:` on the resolved work id | 2017–2026 | Re-verifies the reference-list reconstruction that closed R7 with a proper forward walk. **`SRC-INTOTO-2019` has no DOI and no arXiv id**: it is USENIX Security '19 pp. 1393–1410, ISBN `978-1-939133-06-9`. The original seed `arXiv:1907.03108` is a mathematics paper, so that walk was void. Do not construct an identifier — read it back from the venue record. Serves DP-17 | 4 | open | | | | |

**Stopping criterion for this channel.** A walk is complete when its citer or
reference set is fetched entirely — last page shorter than `limit`, no `next`
cursor — sorted locally, and screened down to the point where three consecutive
screened records are rejected on relevance. A walk stopped at a fixed N is a
sample and is recorded as one.

### Channel EXC — exclusions and held verdicts

| ID | Instr. | Query value | Dates | Settles | Calls | Status | H | T+A | F | A |
|---|---|---|---|---|---:|---|---|---|---|---|
| EXC-01 | OA | `doi:` and `title.search:` lookups for the 17 exclusions that stand (`search/exclusion-recheck.md` §Summary) | any | **R11, first half.** Query forms 1 and 2 never ran: OpenAlex returned 429 after one call and Semantic Scholar 429 throughout. Firms 17 verdicts that currently rest on DBLP typing plus arXiv comment fields | 34 | open | | | | |
| EXC-02 | OA | `doi:` lookups for the three recoveries — DyLAN `2310.02170`, TPTU `2308.03427`, TPTU-v2 | any | **R11, second half.** Real citation counts; the current ones come from OpenCitations, which undercounts because it sees only deposited open references | 3 | open | | | | |
| EXC-03 | OA | `title.search:` by title for the 11 §A8 security exclusions | any | Whether a workshop publication exists that DBLP does not type. DBLP indexes main tracks well and workshops unevenly — the defect that made the TPTU exclusion wrong | 11 | open | | | | |
| EXC-04 | VEN | OpenReview and the COLM 2026 proceedings site for `SRC-HANDBOOK-MD-2026` | 2026 | Whether the author-stated WAB@COLM venue resolves. OpenReview refused with `ChallengeRequiredError` HTTP 403; retry in the browser before recording it unreachable | 2 | open | | | | |

### Channel IND — industry and field evidence

Indexed search cannot answer these; the evidence is release notes, status feeds,
vendor engineering blogs and repository documentation. The channel is tier 1
because the questions are about agent systems, and it is bounded by what
publishes rather than by a cap. It is the only channel that reaches DP-35 and
DP-37 field evidence at all, because that evidence does not get published in
venues.

| ID | Instr. | Query value | Dates | Settles | Calls | Status | H | T+A | F | A |
|---|---|---|---|---|---:|---|---|---|---|---|
| IND-01 | VEN | Framework documentation for `build-your-own agent`, `general-purpose agent`, `CLI agent harness` — the three terms indexed search deliberately skipped | 2023–2026 | Whether the framework-catalogue vocabulary names an engineering decision or only a product category. Skipped in SWEEP-008 with the reason recorded; never run in the channel it belongs to. Serves DP-01 | 8 | open | | | | |
| IND-02 | VEN | Datadog, Honeycomb and incident.io RSS feeds, extending `field-evidence-sweep.md` R14 past the four sources retained | 2024–2026 | Distributional latency, cost and error-rate data for agent workloads — still the likeliest public location for a real denominator. Serves DP-34, DP-35, DP-37 | 6 | open | | | | |
| IND-03 | VEN | `status.claude.com/history.atom` and the equivalent OpenAI and GitHub status feeds, paging past the first page | 2024–2026 | Incident frequency and duration for agent platforms. The Claude feed returned exactly 25 items against a page size of 25, which is a **lower bound, not a census** — reporting it as a count would invent a denominator. Serves DP-37, DP-38 | 6 | open | | | | |
| IND-04 | VEN | Replit postmortem for the database deletion, re-check | 2025–2026 | Promised 2025-07-21 and never published. Re-checked once; if still absent, the absence is recorded as a result and the source stays a press report. Serves DP-15 | 1 | open | | | | |


### Channel CLM — claims with too little evidence to survive review

**This is a coverage gap the old register does not name.** The register is
organized by channel and by instrument failure. It has no view of which claims
are thin, so no search was ever aimed at one. Counting `claim_ids` across the 593
rows gives the distribution: ten claims are supported by five rows or fewer while
C034 has 45.

| Claim | Rows | What the claim needs |
|---|---:|---|
| C008 — grammar constraints guarantee syntax, not semantics | **1** | Any second source; a claim on one row is a citation, not evidence |
| C005 — an event envelope does not define delivery behavior | 2 | Delivery-semantics evidence; partly tier 2 (T2-A) |
| C028 — protocol terminal state is not task success | 2 | Agent-protocol lifecycle evaluation |
| C013 — feedback-grounded vs intrinsic self-correction | 3 | Both sides of a contradiction the survey must preserve |
| C020 — computer-use benchmarks show bounded execution gaps | 3 | More than three for a whole benchmark family |
| C049 — model-inference energy is not agent-system energy | 3 | Agent-level accounting; partly tier 2 (T2-H) |
| C021 — retrieval planning, ranking and storage are separate | 4 | Mechanism separation evidence |
| C048 — synthetic workplace capability is not field impact | 4 | Three of the four are adjacent rather than load-bearing; the claim's source link is `SRC-THEAGENTCOMPANY-2024` alone |
| C011 — formal planning inherits translation errors | 5 | Translation-error measurement |
| C014 — grounding is a distinct failure point from planning | 5 | Grounding failures separated from planning failures |

| ID | Instr. | Query value | Dates | Settles | Calls | Status | H | T+A | F | A |
|---|---|---|---|---|---:|---|---|---|---|---|
| CLM-01 | OA | `constrained decoding semantic correctness structured output` | 2017–2026 | C008, the corpus's single-source claim. Whether schema-valid output is ever shown to be semantically wrong at a measured rate. DP-03 | 1 | open | | | | |
| CLM-02 | OA | `grammar constrained generation task accuracy degradation` | 2017–2026 | C008 from the cost side — whether constraining the grammar changes task accuracy. DP-03 | 1 | open | | | | |
| CLM-03 | OA | `agent protocol task lifecycle state evaluation` | 2017–2026 | C028 — whether terminal state maps to user-goal satisfaction anywhere. DP-25 | 1 | open | | | | |
| CLM-04 | OA | `intrinsic self-correction without external feedback` | 2017–2026 | C013's negative side, which the contradiction ledger requires. DP-05 | 1 | open | | | | |
| CLM-05 | OA | `execution feedback self-refinement agent measured` | 2017–2026 | C013's positive side, matched to the same protocol. DP-05 | 1 | open | | | | |
| CLM-06 | OA | `computer use agent GUI benchmark success rate` | 2017–2026 | C020 — the benchmark family beyond the three rows now held. DP-30 | 1 | open | | | | |
| CLM-07 | OA | `retrieval planning query generation reranking agent` | 2017–2026 | C021 — separating the three mechanisms the claim distinguishes. DP-11 | 1 | open | | | | |
| CLM-08 | OA | `natural language to PDDL translation error planning` | 2017–2026 | C011 — where formal planning's translation errors are measured. DP-04 | 1 | open | | | | |
| CLM-09 | OA | `grounding failure agent environment action` | 2017–2026 | C014 — grounding failures separated from planning failures. DP-02, DP-04 | 1 | open | | | | |
| CLM-10 | S2 | Forward walk from `SRC-THEAGENTCOMPANY-2024`, complete fetch, sorted | 2024–2026 | C048 — whether anything cites TheAgentCompany with a field measurement attached. The claim now rests on it alone. DP-35 | 3 | open | | | | |

### Channel RD — read depth on the retained corpus

No instrument, no query, no fetch. This channel exists because the funnel's last
stage was never registered anywhere: 488 of 593 rows are `screening_only`, and
the round advanced to synthesis regardless.

| ID | Instr. | Query value | Dates | Settles | Calls | Status | H | T+A | F | A |
|---|---|---|---|---|---:|---|---|---|---|---|
| RD-01 | — | Re-screen all 593 rows under the title-and-abstract filter; record the outcome per row | — | Which retained rows still pass. A row that fails is removed with its reason recorded, and every claim citing it is revisited | 0 | open | | | | |
| RD-02 | — | Read in full every row carrying a numeric claim in the manuscript, and record `exact_location` from what was read | — | Whether each number in the draft has a full-text locator. Currently 144 rows have `has_measures` **and** `screening_only`, so their numbers are unlicensed | 0 | open | | | | |
| RD-03 | — | Read in full every row that is the sole evidence at a decision point | — | Whether any fork rests on an unread source. **DP-10 is the named case**: one proposed mechanism (`SRC-PLACEMEM-2026`) against six measurement papers | 0 | open | | | | |
| RD-04 | — | Re-run `python3 evidence/classify.py` after RD-01–RD-03 and record the new `measured` count | — | The headline the methodology section reports: `measured` is 44 of 593 today, and 26 of those 44 sit at the 17 deep-dive points | 0 | open | | | | |

**Tier-1 totals: 93 items across 8 channels** — KW (the facet table, §5) 42,
VEN-A 14, VEN-B 4, SNO 11, EXC 4, IND 4, CLM 10, RD 4. RD carries no instrument
and no query, and is counted because it is a registered item of the round with
its own funnel.

**Instrument distribution after the OpenAlex-only decision:** 37 rows OpenAlex,
5 Semantic Scholar (the preprint-native citation walks SNO-01, SNO-04, SNO-07,
SNO-08 and CLM-10, where OpenAlex's citation graph is measurably thin), 5 direct
document fetches (channel IND — framework docs, incident feeds and status
histories, which are not in any bibliographic index), and RD's 4 items, which
query nothing. No row uses DBLP, Crossref or OpenCitations as a discovery
instrument; they remain available for settling an identifier question about a
paper already selected.

---

## 7. Tier 2 — supporting side claims, bounded and declared

Unchanged from `search/search-plan-v2.md` §5 in substance: **21 items across 8
groups, covering 15 claims** — C005, C006a, C006b, C007, C019, C022, C030, C031,
C034, C035, C040, C046, C047, C048, C049. Two of the 21 are reads of PDFs already
on disk and issue no request.

Same columns as tier 1, plus **claim** and **cap**. The cap is the maximum number
of sources this round admits for that claim from outside the agents literature.
Where the corpus already holds admitted sources for the claim, the cap counts
them: a claim at its cap runs no tier-2 search unless a contradiction appears.

**Caps are set by what the claim does in the paper.** A claim that positions agent
engineering against an inherited literature needs enough sources to show the
inheritance is real and no more — **3**. A claim that reports an effect of
adoption or a governance outcome carries a contradiction the survey must preserve,
and needs both sides — **5**. The existing adjacency budget in
`evidence/round-scope-and-inclusion.md` §3 already limits any one claim to two
citations from outside software engineering and agent research; the tier-2 cap is
the search-side bound and it is never a licence to exceed that citation budget.

**The contradiction rule, on every row.** If a tier-2 search surfaces evidence
that contradicts the claim, the cap is suspended for that claim and the search
continues until the contradiction is resolved against the evidence or reported in
the manuscript as unresolved. **The cap bounds confirmation; it never bounds
doubt.** A cap that suppressed a contradiction would make the tier a way of not
looking, which is the failure it exists to prevent.

**Boolean form where the instrument is OpenAlex.** v2 wrote tier-2 OpenAlex
values as bare term strings. Under a stemmed keyword index with AND as the
default conjunction, a five-word bare string is a five-way conjunction and is
usually over-long. Every OA row below is therefore restated as an explicit
boolean, in the same form as §5 — but **without the agent anchor**, because the
whole point of tier 2 is to reach the inherited literature, which does not
mention agents. That is the one structural difference between the tiers: tier 1
is anchor-plus-facet, tier 2 is facet alone.

**The tier-2 rows are not measured.** No counting call was spent on them. They
are `unmeasured` by design: the cap, not the hit count, bounds this tier, and a
row that returns 40,000 hits and admits three sources at its cap has cost the same
reading as one that returns 400. Where a row's boolean form proves unusable at run
time, the run records the count it saw and the reshaped clause, as §5 does.

### Group T2-A — delivery and execution semantics (positioning)

| ID | Claim | Cap | Instr. | Query value | Dates | Settles | Calls | Status | H | T+A | F | A |
|---|---|---:|---|---|---|---|---:|---|---|---|---|---|
| T2-A01 | C005 | 3 | OA | `("exactly-once" OR "at-least-once" OR "delivery semantics") AND ("message broker" OR "message queue" OR "event streaming")` | 2010–2026 | That delivery guarantees are a separately engineered property an event schema does not supply. C005 holds only `SRC-CLOUDEVENTS-1.0.2` and `SRC-EVENTMGMT-EMPIRICAL-2026`, and the specification is the thing the claim is *about* rather than evidence for it | 1 | open | | | | |
| T2-A02 | C005 | 3 | DBLP | `duplicate` in `conf/sigmod:` | 2010–2026 | Duplicate suppression as a database concern, at its own venue | 2 | open | | | | |
| T2-A03 | C006a | 3 | OA | `(idempotence OR idempotent) AND ("distributed system" OR correctness OR "retry")` | 2010–2026 | That retry safety is decided by effect semantics, not by the retry mechanism. The agent side of C006a is tier 1, and its 16 rows are agent-side | 1 | open | | | | |
| T2-A04 | C006b | 3 | OA | `("retry storm" OR "load shedding" OR "admission control" OR "metastable failure")` | 2010–2026 | That retries amplify overload — the counterweight to "retry until it works". C006b holds 7 rows but five are incident reports and vendor postmortems; this seeks the peer-reviewed statement of the mechanism | 1 | open | | | | |
| T2-A05 | C019 | 3 | OA | `("compensating action" OR "compensating transaction" OR saga) AND ("long-running" OR workflow OR rollback)` | 2010–2026 | That compensation is the inherited answer to un-undoable effects, so the agent gap is a gap in a known frame | 1 | open | | | | |

### Group T2-B — consensus and agreement (positioning)

| ID | Claim | Cap | Instr. | Query value | Dates | Settles | Calls | Status | H | T+A | F | A |
|---|---|---:|---|---|---|---|---:|---|---|---|---|---|
| T2-B01 | C031 | 3 | OA | `("consensus algorithm" OR "atomic broadcast" OR "state machine replication") AND ("failure model" OR safety OR liveness)` | 1985–2026 | What a replicated-state consensus algorithm guarantees, so the survey can say precisely what majority voting over model outputs does not. `SRC-RAFT-2014`, `SRC-LAMPORT-PAXOS-1998` and `SRC-FLP-1985` are already held; this fills to the cap or confirms it is met | 1 | open | | | | |
| T2-B02 | C030 | 3 | OA | `("conflict resolution" OR "concurrent write" OR "conflict-free replicated data type" OR "operational transformation") AND ("shared state" OR replication)` | 2010–2026 | The inherited answer to concurrent writes, against which shared agent artifacts are unengineered | 1 | open | | | | |

### Group T2-C — capability security and delegation (positioning)

| ID | Claim | Cap | Instr. | Query value | Dates | Settles | Calls | Status | H | T+A | F | A |
|---|---|---:|---|---|---|---|---:|---|---|---|---|---|
| T2-C01 | C034 | 3 | OA | `("capability-based security" OR "complete mediation" OR "object capability") AND (enforcement OR "least privilege")` | 1975–2026 | The inherited enforcement frame. **C034 already carries 45 corpus rows** and is the survey's densest claim — this item runs only to confirm the cap is met, and admits nothing unless it contradicts | 1 | open | | | | |
| T2-C02 | C035 | 3 | OA | `(macaroon OR "capability attenuation" OR "delegation chain" OR "authorization revocation") AND (delegation OR revocation)` | 2010–2026 | That attenuation and revocation across a delegation chain are solved problems outside agents, which sharpens the C035 gap into an unapplied solution rather than an unknown | 1 | open | | | | |

### Group T2-D — provenance and tracing (positioning)

| ID | Claim | Cap | Instr. | Query value | Dates | Settles | Calls | Status | H | T+A | F | A |
|---|---|---:|---|---|---|---|---:|---|---|---|---|---|
| T2-D01 | C007 | 3 | OA | `("distributed tracing" OR "causal tracing") AND (causality OR "happened-before" OR reconstruction)` | 2010–2026 | That trace correlation and causal reconstruction are different properties in the systems literature too | 1 | open | | | | |
| T2-D02 | C022 | 3 | OA | `("provenance model" OR "PROV-O" OR "data lineage") AND (derivation OR attribution)` | 2010–2026 | The inherited provenance frame behind C022's distinction. `SRC-PROVO-2013` is held; this fills to the cap | 1 | open | | | | |

### Group T2-E — effects of adoption (out-of-field support, contradiction expected)

| ID | Claim | Cap | Instr. | Query value | Dates | Settles | Calls | Status | H | T+A | F | A |
|---|---|---:|---|---|---|---|---:|---|---|---|---|---|
| T2-E01 | C047 | 5 | OA | `("generative AI" OR "large language model" OR "AI assistant") AND ("field experiment" OR "randomized controlled trial") AND (productivity OR performance)` | 2020–2026 | The heterogeneity of measured adoption effects. **Contradiction is the expected result here** and it is the claim's content: `SRC-GENAI-AT-WORK` reports +14% and `SRC-METR-DEVELOPER-2025` reports 19% slower. A tier-2 search that found only positive effects would be under-searched | 2 | open | | | | |
| T2-E02 | C047 | 5 | OA | `(deskilling OR "skill degradation" OR "automation complacency") AND (competence OR performance OR "unassisted")` | 2000–2026 | Whether automation reduces unassisted human competence, measured rather than perceived. The colonoscopy erratum is on disk at `sources/lancet-gastro-hepatol-2025-correction-budzyn.pdf` | 2 | open | | | | |
| T2-E03 | C047 | 5 | VEN | DORA 2025 full text, already at `sources/dora-2025-state-of-ai-assisted-software-development.pdf` | 2025 | The effect and the instability together: +0.199 SD (CI [0.134, 0.265]) on individual effectiveness alongside raised delivery instability, one model, one population. **Read, not fetched** | 0 | open | | | | |
| T2-E04 | C048 | 5 | OA | `("autonomous agent" OR "AI agent") AND (deployment OR deployed) AND ("organizational outcome" OR "labor" OR "field study" OR "measured impact")` | 2023–2026 | Whether *any* field measurement of a deployed autonomous agent exists. C048's own entry already states the finding: "**No source in the corpus measures productivity, adoption, labor substitution, organizational change or distributional impact for a deployed autonomous agent.**" Its source link is `SRC-THEAGENTCOMPANY-2024` alone, after three citations were dropped as perception or analogy. **A well-argued zero here is the paper's finding**, and it must be argued, not assumed | 2 | open | | | | |

### Group T2-F — human oversight (out-of-field support)

| ID | Claim | Cap | Instr. | Query value | Dates | Settles | Calls | Status | H | T+A | F | A |
|---|---|---:|---|---|---|---|---:|---|---|---|---|---|
| T2-F01 | C046 | 5 | OA | `("automation bias" OR "human oversight" OR "meaningful human control") AND ("decision support" OR operator)` | 2000–2026 | That oversight effects depend on placement and information rather than on the presence of a human. Guards the "human in the loop" binary the claim forbids | 1 | open | | | | |
| T2-F02 | C046 | 5 | OA | `("alarm fatigue" OR "alert fatigue" OR "override rate") AND (operator OR clinician OR alert)` | 2000–2026 | Approval fatigue, named in C046 as unresolved uncertainty and in the gap list as A083. The mechanism is measured in clinical and industrial settings | 1 | open | | | | |

### Group T2-G — governance process and outcome (out-of-field support)

| ID | Claim | Cap | Instr. | Query value | Dates | Settles | Calls | Status | H | T+A | F | A |
|---|---|---:|---|---|---|---|---:|---|---|---|---|---|
| T2-G01 | C040 | 5 | VEN | Levine, Toffel & Johnson 2012, already at `sources/levine-toffel-johnson-2012-science-osha-inspections.pdf` | 2012 | The one case where a governance process is tied to a measured outcome: −9.4% injury rate (95% CI −0.177 to −0.021), 409 randomly inspected establishments against 409 matched controls. **Read, not fetched** | 0 | open | | | | |
| T2-G02 | C040 | 5 | OA | `("safety management system" OR "regulatory inspection" OR "compliance audit") AND (outcome OR effectiveness OR "injury rate")` | 2000–2026 | Whether process compliance predicts outcomes in any regulated domain, so the survey can say what agent governance frameworks have not yet shown | 2 | open | | | | |

### Group T2-H — resource accounting (out-of-field support)

| ID | Claim | Cap | Instr. | Query value | Dates | Settles | Calls | Status | H | T+A | F | A |
|---|---|---:|---|---|---|---|---:|---|---|---|---|---|
| T2-H01 | C049 | 3 | OA | `("life cycle assessment" OR "system boundary") AND ("information technology" OR computing OR software)` | 2010–2026 | That a declared system boundary is what makes an energy figure comparable — the accounting principle C049 rests on | 1 | open | | | | |
| T2-H02 | C049 | 3 | OA | `("datacenter energy" OR "energy accounting" OR "carbon footprint") AND (inference OR serving OR measurement)` | 2018–2026 | The serving-side components a per-inference figure omits: idle capacity, accelerators, network, storage | 1 | open | | | | |

**Declaration for the methodology section.** *"Support drawn from outside
LLM-agent research — the systems literature the field inherits from, and evidence
about effects of adoption, human oversight, governance process and resource
accounting — was searched to a stated bound rather than exhaustively. Each such
claim admits at most three sources for positioning and at most five where the
evidence is contradictory, and the strongest available evidence meeting that
bound is cited. This tier is non-exhaustive by design, and we do not claim to
have surveyed those literatures. Where a bounded search surfaced evidence
contradicting the claim it supported, the bound was suspended and the
contradiction is reported."*

---

## 8. Reduction accounting — v2 against v3

### Items

| | v2 | v3 | Change |
|---|---:|---:|---|
| **Tier-1 items** | **108** | **93** | **−15 (−14%)** |
| — keyword layer | 57 (KW-A 21, KW-B 30, KW-C 6) | 42 (the §5 facet table) | −15 |
| — VEN-A | 14 | 14 | — |
| — VEN-B | 4 | 4 | — |
| — SNO | 11 | 11 | — |
| — EXC | 4 | 4 | — |
| — IND | 4 | 4 | — |
| — CLM | 10 | 10 | — |
| — RD | 4 | 4 | — |
| **Tier-2 items** | 21 | 21 | — |
| **Total registered items** | 129 | 114 | −15 |

**The reduction is entirely in the keyword layer, and it is a change of unit
rather than a cut.** v2's 57 keyword items were 57 vocabulary terms, each a
separate query, and none of them had a measured hit count: the plan could not say
what any of them would return. v3's 42 rows are anchored boolean queries whose
counts are known before anything runs, each attached to a named decision point.
Fifteen fewer items, and every remaining item has a number.

### The hit pool

**Total measured hits across the 42 download-batch rows: 19,913**, against the
28,886 the anchor alone returns. The batches cover **69%** of the anchor
population by design —
which is the correct order: the 17 deep-dive points are where 64% of the corpus
already sits, and rows overlap by design, since a paper arguing about where the
injection defence goes will match both T1-12a and T1-12c.

Row distribution: minimum 105 (T1-11b), maximum 1,891 (T1-30a), mean 474.
**Every row is in the 100–2,000 band**, re-verified after the window change.

**v2 could not state this number.** Its §7 budget projected 183 OpenAlex calls
and said the binding constraint was reading rather than fetching — "326 calls
will return several thousand records to screen" — without a figure, because none
of the 57 keyword items had been counted. "Several thousand" was an estimate with
no measurement behind it. The measured answer for the keyword layer alone is
19,913 hits.

### Screening effort

**Retrieval is uncapped and the pool is fetched whole**, so the screening
question is what has to be *read*, not what was allowed to be fetched. The two
numbers differ by a lot, and the difference is measured rather than assumed.

**Fetching costs about 99 pages at 200 records each — roughly 990 credits, under
10% of one day's 10,000-credit allowance.** The metered budget is not the binding
constraint. It never was; what binds is reading.

**What actually reaches a human or an LLM screener is the deduplicated corpus, not
the hit pool.** The run of §12 measured the collapse: 15,705 raw records fall to
10,318 distinct ids where a work matched several rows, then to **6,524 distinct
works** once duplicate records of one paper are merged — a 36.8% duplicate rate. Screening is done on distinct works, once each.

Three consequences follow.

1. **A row's full result set is on disk, so the stopping rule sees all of it.**
   Records are ordered by citation count and a row closes after three consecutive
   relevance rejections, so a large row still costs few reads — but the tail it
   skips was fetched and can be revisited, rather than never having been
   retrieved.
2. **Screening runs per row and closes on its own evidence**, not on a budget. A
   row that closes at 90 records costs 90.
3. **The deep-dive/overview split pays for itself here.** Building facet queries
   for all 41 points instead of 17 would put the pool near 30,000 with the same
   anchor, for points where the corpus already shows the literature has converged
   or has not engaged. The 24 overview points are covered by the retained corpus
   at the depth their evidence supports, and their queries are written in the
   journal version.

### What this plan does not do

**Superseded on 2026-08-27 by §12.** The keyword layer has now run: all 42 facet
rows were fetched to exhaustion and their records are retained under
`search/results/`. What remains unrun is the rest of tier 1 — VEN-A, VEN-B, SNO,
EXC, IND, CLM, RD — and the whole of tier 2. Those items are still `open` with
empty funnel cells, and no source has been screened or admitted, so no
manuscript file has been touched.

When an item runs, its results go to its channel log under the
`search/README.md` record format, and its four funnel numbers come back into the
tables above. This file is then the round's index: what was planned, what ran,
what it returned, and — for each channel — the evidence that it stopped because
it was finished.

---

## 9. Deduplication and the noise funnel

Two problems stand between 28,886 anchor hits and a readable set. The same paper
arrives more than once, and most of what the anchor returns is not a paper
about building agents. This section handles them in order: **deduplicate first,
then filter**, because every filter stage costs work per record and a duplicate
pays that cost twice.

Every count below was measured against the live index on 2026-08-27 with the
authenticated key. They are properties of the anchor population, not estimates.

### 9.1 Deduplication

**When.** At the moment a record enters the candidate list, before any screening.
A record that arrives from a second channel is merged, never re-screened.

**Identity, in order of authority.**

1. **OpenAlex work ID** — primary key. Under the OpenAlex-only decision every
   discovery channel returns one, so this resolves the overwhelming majority.
2. **DOI**, normalized to lowercase without the resolver prefix — for records
   arriving from enrichment instruments.
3. **Normalized title** — lowercase, punctuation and whitespace collapsed,
   subtitle retained. This is the tie-breaker of record, because Zenodo
   self-deposits duplicate the same paper under different DOIs (§2), so a
   DOI-only merge leaves them separate.
4. **arXiv ID**, when a preprint and its published version must be recognised as
   one work.

**Preprint and published version are one paper**, with the published record as
the canonical entry and the preprint ID retained. Where they differ in content
enough to matter to a claim, the difference is recorded on the row rather than
resolved silently.

### Merging a cluster into one record

A cluster is the set of records sharing an identity key. It collapses to **one
merged record** whose every field is chosen, not inherited from whichever
duplicate happened to arrive first.

**Field precedence — the published version is the paper.**

When a cluster contains a published/venue record, **every field comes from it,
including the abstract**. The published version is the final, corrected text; a
preprint abstract can be wordier and can carry claims that peer review made the
authors qualify or withdraw. Taking the longest abstract would systematically
prefer the unreviewed wording, which is the opposite of what the corpus needs.

**The preprint fills gaps only.** Where the published record leaves a field
empty, the preprint's value is used and marked as such, so a merged record is
never worse-populated than its variants.

| Field | Taken from | Reason |
|---|---|---|
| `title` | published version | Preprint titles change between submission and camera-ready |
| `abstract` | **published version**; preprint only if the published record has none | The final text is the one that survived review. The preprint's may be wordier and may state claims the published version corrected |
| `venue`, `publisher`, `issn` | published version | A preprint's "venue" is the repository, which is not where the paper appeared |
| `publication_date`, `publication_year` | published version | The preprint date answers "when was this written", the publication date "where does it sit in the literature". The preprint date is retained separately as `first_posted_date` |
| `type` | published version | `article` beats `preprint` for the same work |
| `doi` | published version | The publisher DOI is the citable one; every other DOI is kept (below) |
| `authorships` | published version; the most complete variant if it has none | Author lists are corrected before publication, and repository deposits routinely truncate them |
| `cited_by_count` | **maximum across the cluster**, with each variant's own count retained | Citations split between preprint and published records; the max is the closest single figure and the split is itself worth seeing |
| `referenced_works` | **union** | Reference lists differ between versions; the union is the full evidence of what the work builds on |
| `topics`, `keywords` | union | Machine-assigned and cheap; a union costs nothing |
| claim attachments, decision-point assignments, channel provenance | **union, always** | §9.1's rule above — an overwrite once hid three of four disagreements |

**Where no variant is a published version**, the record with the most populated
fields wins the metadata, and ties break toward the one with a DOI, then the
earliest date. Only in this all-preprint case does abstract length decide, since
there is no reviewed text to prefer.

**Every field records which variant it came from.** The merged record carries a
`field_sources` map, so a later reader can see that the abstract is the published
one and the reference list is a union, without re-deriving the merge.

**The canonical entry is the published version when one exists.** "Published"
means `primary_location.version = publishedVersion` or a `type` other than
`preprint`; a repository copy carrying `acceptedVersion` counts as published for
venue purposes only if no publisher record is in the cluster.

### Every source link is kept

The merged record carries **all** links found across the cluster, because the
download phase needs alternatives when one route fails — a paywall, a dead
landing page, a repository outage, a PDF behind a captcha.

Retained per merged record, as a list rather than a single value:

- `openalex_ids` — every work ID in the cluster, not just the canonical one
- `dois` — every DOI, publisher and repository alike
- `arxiv_id` and its abs/PDF URLs
- `landing_page_urls` — one per location
- `pdf_urls` — one per location, each tagged with its `version`
  (`publishedVersion`, `acceptedVersion`, `submittedVersion`) and `license`
- `venue_urls` — the publisher or venue page where it differs from the landing
  page
- `is_oa` and `best_oa_location` per variant

**Order them by download preference, do not discard the rest:** publisher PDF,
then accepted-version repository PDF, then arXiv PDF, then landing page for
manual retrieval. **The order is a preference, never a filter** — in the T1-11b
sample only 43 of 90 records carried a `pdf_url` at all, so a merge that kept one
link per paper would throw away the working route for a paper whose preferred
route is empty.

**This means retrieval must request every location, not just the primary one.**
The fetch field list therefore includes `locations`, `best_oa_location` and
`open_access` alongside `primary_location`. The T1-11b run predates this rule and
selected only `primary_location`; it is re-fetched with the full list rather than
being patched, since a record missing its alternate locations cannot be
distinguished later from a record that genuinely has none.

**Every merge is union, never overwrite.** Claim attachments, decision-point
assignments and channel provenance from both records are kept. This is not a
preference: in the previous corpus, four papers appeared under two keys each, and
**three of the four disagreed about which claims the paper supported**. An
overwrite would have silently dropped the disagreement.

**Provenance is retained per record: every channel that found it.** Cross-channel
agreement is evidence about coverage — a paper found by keyword, venue and
citation walk alike is differently situated from one found once — and the
methodology section reports the overlap matrix. Deduplication that discards which
channel found what destroys the only measurement of whether the channels
converge.

### 9.2 The funnel

Five stages. Each names what it keeps, what it drops, whether it is mechanical or
a judgement call, and what it costs when it is wrong.

#### Stage 0 — retrieval

The one anchor query and its 42 download-batch rows, plus the venue, citation
and thin-claim instruments. **28,886** anchor hits; **19,913** measured across
the download-batch rows, which overlap by design.

#### Stage 1 — metadata filters, mechanical

Applied in the query itself, so the records never leave OpenAlex. Measured, in
this order:

| Filter | Keeps | Population after |
|---|---|---:|
| — | anchor, dated 2017-01-01 to 2026-08-01 | 28,886 |
| `type:article\|preprint\|conference-paper\|book-chapter\|review` | scholarly outputs | 25,125 |
| `is_paratext:false` | not front matter, indexes, errata | 25,125 |
| `has_abstract:true` | screenable at abstract depth | **22,689** |

**−21%, and every drop is checkable.** The type filter removes 3,762 records that
are software entries, datasets, dissertations, reports, conference abstracts and
peer-review documents. `is_paratext:false` removes nothing further once the type
filter has run — the paratext OpenAlex flags is already outside these five types
— and it is kept because it costs nothing and guards the boundary if the type
list is ever widened. `has_abstract:true` removes 2,436 more: a record with no
abstract cannot be screened at abstract depth, and admitting it would mean
claiming a screening decision that was never made.

**Error mode.** A genuine paper whose OpenAlex record is missing its abstract is
dropped without being seen. This is a real loss and it is silent. **Mitigation:**
the dropped set is retained as a named bucket, not discarded, and any paper
reaching the candidate set through another channel is checked against it.

**`language:en` is excluded from this stage, deliberately.** It looks like a
clean 65% cut — 23,884 to 8,356 — and it is a trap. Grouping the same population
by language returns 8,371 English and **15,401 with no language value at all**.
The filter does not select English papers; it selects papers whose metadata
records a language. The excluded set contains obviously English work: *"Control
Industrial Automation System with Large Language Model…"*, *"Large Language Model
Agents for Investment Management…"*, *"Agentic AI in Healthcare and Medicine"* in
IEEE Access. Language is handled at Stage 3, by a screener that reads the title.

#### Stage 2 — deduplication

§9.1, before any per-record judgement. The facet rows overlap by design, so this
is where the 19,913 facet hits collapse toward the distinct-paper count.
**Measured at 31–43% of records across four rows (§11)** — the largest lossless
reduction in the funnel.

#### Stage 3 — title and abstract screening, judgement

The authors' rule, from the scope decision. A record is kept when it does at least one
of three things:

1. speaks to an aspect of **building** the systems — an engineering decision, a
   mechanism, an architecture, a failure mode;
2. supports a **positioning** claim — the systems-literature inheritance, the
   history, the framing;
3. reports a **measured adoption effect** — what happens to people or delivery
   systems when these things are deployed.

Everything else is dropped with its reason recorded. Applications that merely use
an agent without discussing how it was built are the largest expected drop.

**This stage is a judgement call and cannot be made mechanical.** It runs as an
LLM screener over title and abstract, with the decision and a one-line reason
written per record.

**Error mode.** A screener drops a paper that describes itself unusually — an
unfamiliar vocabulary for a familiar mechanism, or an abstract that states
results without naming the decision behind them. **Mitigations:** the prompt
names the three inclusion routes positively rather than listing exclusions; the
reason is recorded for every drop so the discard pile is auditable; a sample of
drops is reviewed by hand per channel; and a screener that cannot decide marks
`uncertain` rather than guessing, which routes the record to Stage 4 rather than
to the bin.

#### Stage 4 — full-text reading, judgement

Only what survives Stage 3 and belongs to a deep-dive category. This is where the
paper earns the right to state a measured result, per the two reading depths in
`README.md`: §3 claims rest on Stage 3, §4 claims require Stage 4.

Enrichment happens here — arXiv or Semantic Scholar for the PDF, the `comment`
field for venue acceptance.

**Reading depth is recorded per row from what was actually read**, never assumed
from what was available.

### 9.3 The citation floor, and why it is not a filter stage

A citation threshold is the obvious way to cut a large pool and the wrong one
here. Measured on the Stage-1 population:

- published ≤ 2024: 1,936 records, **505** with more than 5 citations (26%)
- published ≤ 2025: 7,383 records, **2,132** with more than 1 citation (29%)
- published in 2026: **16,516 records — 69% of the population**

A floor would cut hard, and it would cut almost entirely into 2026, which is
where this literature is being written. **Citation count measures age at least as
much as quality in a field this young.**

**Citations are therefore a sort key, never a gate.** Within a facet row, a
screening queue is ordered by citation count so the most-cited work is seen
first, and the row's stopping criterion — consecutive rejections — decides when
to stop. Nothing is excluded for being uncited, and a 2026 preprint is never
disadvantaged against a 2023 paper for having had less time to accumulate
citations.

### 9.4 What the funnel is expected to cost

Stage 1 is measured: **28,886 → 22,701** on 2026-09-01 (F-017, F-001),
mechanically, at no per-record cost. A 2026-08-27 count of the same filters
returned 22,689.

Stage 3 is the expensive one and its input is bounded by the screening cap in
§8, not by the full 22,689. What it retains is not predicted here. A projected
retention rate would be a number with no measurement behind it, and §8 already
records what happened the last time this plan carried an unmeasured estimate.

---

## 10. The window, and what a smaller one would buy

**Adopted: `from_publication_date:2017-01-01` to `to_publication_date:2026-08-01`.**

### The start date barely matters, and that is the finding

The anchor was counted from every plausible LLM-era milestone, stage-1 filters
applied, end held fixed. Measured 2026-08-27. **These counts carry the old
2026-08-23 close**, because they were taken to compare start dates against each
other and the comparison is unaffected by the closing date; under the adopted
2026-08-01 close every row is 1,210 lower:

| Start | Milestone | Population |
|---|---|---:|
| no bound | everything OpenAlex holds | 23,899 |
| 2017-06-12 | *Attention Is All You Need* | 23,899 |
| 2018-06-11 | GPT-1 | 23,896 |
| 2019-02-14 | GPT-2 | 23,896 |
| 2020-05-28 | GPT-3 | 23,896 |
| 2022-03-04 | InstructGPT | 23,894 |
| 2022-11-30 | ChatGPT | 23,889 |
| 2023-03-14 | GPT-4 | 23,875 |

**Ten records in the whole index predate ChatGPT**, and all ten were read. Three
are the same crank item deposited three times ("Cryptographic Revolution:™ The
ADAM CODE:™", zero citations). The rest: Codex (1,460 citations), BEIR, an
LLM-workflow accountability paper (580 citations), and one robotics paper
deposited twice.

**The vocabulary already selects the era.** The anchor matches phrases that did
not exist in print before 2023, so moving the start date is not what bounds this
corpus. Year distribution: 2017:3, 2021:2, 2022:8, 2023:284, 2024:1,639,
2025:5,447, 2026:16,632.

**2017-01-01 is kept** because it is the defensible thing to state in the method
section — a boundary at the transformer paper is checkable by a referee, while a
2023 start invites the question of what was missed in 2022. It costs ten records,
three of which screening drops anyway.

### The end date is where the real choice is

**Moved from 2026-08-23 to 2026-08-01.** August 2026 is the current month and its
deposits are still arriving: 1,272 records so far against a 2026 monthly average
near 2,100. **A window ending mid-month makes the corpus unreproducible** — the
same query returns a different count next week. 2026 by month: Jan 2,078 / Feb
1,498 / Mar 1,959 / Apr 2,180 / May 2,754 / Jun 2,711 / Jul 2,064 / Aug 1,272.

Cost of the change, measured: anchor population 30,493 → 28,886; stage-1
population 23,899 → 22,701; **download-batch hits 21,269 → 19,913 (−6.4%)**. All
42 sub-query rows were re-measured under the new window and **every one is still
inside the 100–2,000 band** (min 105, max 1,891).

### Planned figure — publications per date

**The paper carries a publications-per-date curve as a figure.** The anchor
population plotted by publication month across the whole window, which is the
single clearest picture of when this field appeared: essentially nothing before
2023, then 284 records in 2023, 1,639 in 2024, 5,447 in 2025 and 16,632 in the
first eight months of 2026. The data comes from one `group_by=publication_year`
call plus one per-month pass over 2026, so the figure costs nothing beyond
counting calls already budgeted. Plot the monthly series, mark the window
boundaries, and annotate the ChatGPT and GPT-4 release dates so the reader can
see that the curve turns after them rather than at the window start.

---

## 11. T1-11b run in full — what the returned records actually look like

The smallest facet row was run live and **retained**, so the plan's assumptions
rest on records rather than counts.

**Row:** T1-11b, DP-11, facet `("iterative retrieval" OR "adaptive retrieval" OR
"self-reflective retrieval" OR "query reformulation" OR "multi-hop retrieval" OR
"retrieval decision")`. Unfiltered count 105; **stage-1 filters reduce it to 90,
and all 90 were fetched** with reconstructed abstracts, keywords and topics.

**Saved:** `search/results/T1-11b-2026-08-27.json` (full records) and
`.csv` (flattened, one row per record).

### Finding 1 — the corpus is far more duplicated than assumed

**90 records hold 51 distinct titles. Deduplication removes 43% of this row.**
Of the 34 duplicated titles: 25 are the same arXiv preprint deposited twice under
different work ids, 6 are a preprint plus its published version, 3 are other
repository doubles.

Sampled across three further rows to check this is not a T1-11b artefact:
T1-20a 40% duplicates, T1-23a 21%, T1-30a 37% — **31% across 941 sampled
records.**

**This changes the funnel's shape.** Deduplication is not a tidying step before
screening, it is the largest single reduction available after the metadata
filters, and it is *mechanical and lossless*. The screening estimate must be
computed on distinct works, not on hit counts.

### Finding 2 — precision at this row is high

Reading all 51 distinct titles and abstracts: the overwhelming majority are LLM
agent papers that genuinely discuss a retrieval or memory decision — memory
architectures (MemMachine, ElasticMem, ExpGraph, AdMem, MEMTIER, MemORAI),
iterative retrieval mechanisms (KAIR, Baikal, HotelQuEST), and negative results
(*"Adaptive Retrieval helps Reasoning in LLMs — but mostly if it's not used"*).

The recurring noise type is **domain applications that use an agent without
discussing how it was built** — offshore robotic inspection, insurance claim
inference, a radiology editorial letter, financial-filing embeddings. These are
exactly what stage-3 screening exists to remove, and they are a minority here.

**The venue mix explains the low citation counts**: 33 of 51 distinct works are
arXiv preprints and most carry 0 citations, which is what a 2026-heavy corpus
looks like and why the citation floor was rejected in §9.3.

### Finding 3 — a title-only anchor cuts hard and costs too much

The population under each search field, same window and stage-1 filters:

| Field | Population |
|---|---:|
| `search=` (title + abstract + fulltext) | 63,479 |
| `title_and_abstract.search` (current) | 22,689 |
| `title.search` (title only) | 6,573 |

A title-only anchor looks decisive — **71% smaller**. Tested against T1-11b's 90
known-good records, **it keeps 19 and drops 71 (79%)**. Among the losses:
*AgentClinic*, *MemMachine*, *AdMem*, *AMA: Adaptive Memory via Multi-Agent
Collaboration*, *LLM-AutoDiff*, *VideoThinker*.

**The reason is structural.** A paper titles itself after its contribution —
`MemMachine`, `AdMem`, `KAIR` — and names the agent context in the abstract. An
anchor that reads only titles selects papers whose titles happen to be
descriptive, which is a property of writing style, not of relevance.

**Rejected.** The same class of error as `language:en` in §9.2: a filter that
looks like a 71% saving and is actually a biased sample.

**A keywords field is not available.** `keywords.search`,
`keywords.keyword.search` and `title_and_keywords.search` all return HTTP 400 —
OpenAlex exposes no text filter over the keywords array. The keywords are
present on records once fetched but are machine-generated and unusable for
retrieval: the most common values on this row are *"Task (project management)"*,
*"Context (archaeology)"*, *"Key (lock)"* and *"Baseline (sea)"* — disambiguated
against the wrong sense of the word.

### What this means for the 22,689

The honest answer to *"must we read 23k abstracts?"* is **no, but not because of
a cleverer query.**

1. **Deduplication first** — measured at 31–43%, mechanical and lossless. This is
   the largest safe reduction available.
2. **The facet rows are the unit of work, not the anchor population.** Screening
   runs per row over the rows' full result sets, and rows overlap, so the
   distinct screening set is smaller again once §9.1 has run.
3. **Relevance ordering plus the stopping rule** ends a row when it stops
   returning new work, rather than requiring the tail of every row to be read.

What is *not* recommended is any further search-time narrowing of the anchor.
Two candidates were measured and both turned out to be biased samples rather than
noise filters. The remaining reduction is mechanical (dedup) or judgement
(screening), and the judgement is the part the survey is actually for.

---

## 12. The search phase — run of 2026-08-27

All 42 facet rows were run against the live index and retained.
`search/run_facets.py` reads the queries from this file, so the plan is the only
place a query is written; `search/merge_corpus.py` applies §9.1. Neither the run
nor the merge is reproducible from counts alone, so both outputs are committed.

### What came back

Every row was fetched to exhaustion and then **verified against the live index**
by `search/verify_complete.py`, which re-asks each row's count and compares it
with the records on disk. **42 of 42 rows: 15,705 live hits, 15,705 records
retained.** No errors, no rate limiting, no truncated row.

| | |
|---|---:|
| Rows fetched and verified complete | **42 of 42** |
| Raw records | **15,705** |
| Distinct OpenAlex work ids | 10,318 |
| **Distinct works after merge** | **6,524** |

**The two collapses are different things and were reported separately.**

- **5,387 records** are the same work returned by more than one facet row. That
  is overlap between rows, designed in, and it is evidence the facets cover a
  shared literature rather than 42 disjoint ones. **2,201 works were found by
  more than one row.**
- **3,794 records (36.8% of distinct ids)** are genuine duplicate records of the
  same paper — separate OpenAlex entries for one work. This is the figure §11
  predicted at 31–43% from four sampled rows, now measured across all 42 at full
  depth.

`variant_count` counts distinct work ids rather than raw rows, keeping cross-row
overlap separate from genuine duplicate records. Retrieval is uncapped: every row
was fetched to exhaustion because a cap would create recall loss that downstream
stages cannot recover.

**Exhaustiveness is now a property of retrieval**: every row on disk is its
complete result set, and `_summary-<date>.json` carries a `complete` flag per row
that the script sets by comparing records fetched against the reported hit count.
Truncation is therefore detectable rather than assumed.

### Two verifications worth recording

**A 23-record cluster was checked before being believed.** It turned out to be
4 distinct works, each returned by up to 6 facet rows. Real, and the reason
`variant_count` was wrong.

**Serial self-deposit is confirmed, not assumed.** Those 4 works are one paper
deposited to Zenodo four times under four DOIs (`zenodo.19324243`, `.19324244`,
`.19931382`, `.20122776`). The title tie-breaker of §9.1 is what catches them; a
DOI-only merge would have kept all four.

**Exactly one cluster spans more than one distinct title**, and it is correct: an
English survey and its Japanese translation share the DOI `zenodo.19599277`.
Title matching did not cause it and would not have merged them.

### Where the corpus stands

The 42-row download batch collapsed to **6,524 distinct works** after merge
(15,705 records, 10,318 distinct ids). That batch is part of the one population:
22,701 academic records fetched, then 14,533 distinct works to screen (F-124).

**2,797 works (43%) have a published version**; the rest are preprint-only, which
is what a 2026-heavy corpus looks like. **2,162 works (33%) carry no PDF link at
all** — the download phase needs the landing-page fallback for a third of the
corpus, which is why §9.1 keeps every link rather than a preferred one.

**The published-version-wins rule of §9.1 moved 193 abstracts**, 172 of them to a
shorter published text. Gap-filling from a preprint fired zero times, which is
correct rather than suspicious: stage 1 filters on `has_abstract:true`, so a
published record in a multi-record cluster is never missing the fields the rule
would fill. Eleven published works do lack authorships or an abstract, and all
eleven are single-record clusters with no donor to fill from.


---

## 13. Venue-quality check

The keyword layer is complete and verified (§12). The venue-quality check below
records why venue rank was not used as a corpus restriction.

The open question is whether to restrict the corpus to top peer-reviewed venues,
ranked by impact, so every paper has at least been reviewed.

**Measured answer: a venue gate fails in both directions.** Against the 50 hand
decisions it destroys **19 of 28 includes (68%)** and still admits **9 of 15
excludes (60%)**. A published venue certifies that someone reviewed the work, not
that it is about building agents — and application-only papers, the dominant
reject, are the ones most likely to sit in a domain journal.

**A real metadata defect surfaced while measuring this.** OpenAlex leaves **966 of
1,139 conference papers with no venue string**, including EMNLP, ACL and IEEE S&P
papers. All 1,102 venue-less works carry a DOI that names the venue
(`10.18653` ACL Anthology 183, `10.1109` IEEE 438, `10.1145` ACM 196). Recovering
venue from the DOI registrant lifts the peer-reviewed count from 1,466 to
**2,505 works (38.4%)**. **This fix is needed regardless of the filtering
decision**, because the same gap corrupts any venue figure in the method section.

Full analysis, the four ranking options and the recommendation:
`search/venue-filter-analysis.md`.
