# Anchor-set recall of the retrieval query

Asked by a workshop reviewer: what fraction of known LLM-agent papers does the
single OpenAlex query (`ANCHOR` in `search/run_facets.py`) actually reach? The
test uses an independent anchor set: the LLM-agent papers that ten existing
LLM-agent surveys cite.

Reproduce offline: `python3 search/anchor_recall.py`. It reads only the cache
`$SURVEY_STORE/camera-ready-validation/anchor-recall/` and the store, and writes
`summary.json` there, with one record per anchor paper. `python3 search/anchor_recall.py fetch`
re-runs the network step, which fetched without a key on 2026-11-13.

## Method

1. **Surveys.** The ten requested surveys in `evidence/surveys-related-work.md`:
   Xi 2023, Wang 2024, Guo 2024, Huang 2024, Sumers 2024 (CoALA), Sapkota 2025,
   Ramos 2024, Raza 2026, Zhang 2024, and Durante 2024. Each OpenAlex record of a
   survey contributes its `referenced_works`. Where OpenAlex has both a preprint
   record and a published record, both contribute.
2. **References.** Metadata for every referenced work came from batched
   `openalex_id:` requests. A reference stays in the set only if its
   `publication_date` falls inside `WINDOW` (2017-01-01 to 2026-08-01).
3. **Judgement.** Each in-window reference was judged as an LLM-agent paper or
   not, from its title and abstract. An LLM-agent paper is one where an LLM or an
   LLM-based system acts as an agent: it plans, uses tools, uses memory to act,
   works with other agents, or acts in an environment. Surveys of LLM agents,
   benchmarks of LLM agents and safety work on LLM agents count. These do not
   count: foundation-model reports, generic LLM or NLP methods (CoT, ToT,
   Self-Refine, RAG), plain-LLM benchmarks (PlanBench), classic RL or
   multi-agent work without an LLM, and datasets. Long-term conversational memory
   for chatbots does not count either (MemoryBank, LoCoMo, LongMemEval), because
   no agentic task is involved. The query's words played no part in the
   judgement. Each judgement and a one-line reason are in `judgements.json`.
4. **Stages.** Each anchor paper was checked against every stage of the funnel:
   - **ANCHOR:** the paper's own record matches when it is tested live with
     `openalex_id:…,title_and_abstract.search:ANCHOR,WINDOW`.
   - **STAGE1:** the same test, with the stage-1 filters added.
   - **Retrieved, screened, admitted, placed:** whether the paper is among the
     records that were retrieved, the `screening5` rows, the rows kept by
     screening that survive dedup, and `taxonomy5`.

   Matching against those sets uses the identity keys from `dedup_corpus.py`,
   in this order: OpenAlex id, normalized DOI, normalized title, then abstract
   prefix. A retrieved record matched ANCHOR and STAGE1 when it was run, so any
   anchor paper that matches a retrieved record passes both stages, even if the
   live test now says otherwise. 129 papers matched by id and 14 by title, where
   the corpus holds the other version of the paper.

## Anchor set

| | n |
|---|---|
| Distinct referenced works (10 surveys) | 1,674 |
| Still resolvable in OpenAlex | 1,632 |
| Inside WINDOW | 1,421 |
| **Judged LLM-agent papers (anchor set)** | **384** |

17 anchor papers date from before 2023, 161 from 2023, 116 from 2024, and 90 from 2025–26.

## Recall by stage

| Stage | Anchors reached (of 384) | Recall |
|---|---|---|
| Matches ANCHOR over WINDOW | 144 | **37.5%** |
| Passes STAGE1 | 143 | 37.2% |
| Retrieved | 143 | 37.2% |
| Screened | 143 | 37.2% |
| Admitted (12,060 survivors) | 135 | 35.2% |
| Placed in the taxonomy | 94 | 24.5% |

The taxonomy places only papers screened as `primary`, so reviews are never
placed. Without the 55 anchors judged to be surveys or position papers
(n = 329), recall is 35.6% at ANCHOR, 33.4% at admission, and **28.6% at placement**.

Two retrieved records carried another paper's text under the anchor paper's own
OpenAlex id when they were retrieved. ReAct (W4304195432) was stored as
"Distributing Accountability, Not Capability…", and ToolLLM (W4385474529) as
"Counterfactually Auditable Lifecycle Certification…". So the query reached
them through text that is not theirs. Counted strictly by their own text,
recall is 142 (37.0%) at ANCHOR, 133 (34.6%) at admission and 93 (24.2%) at
placement.

### Per survey (n = that survey's anchor papers; one paper can count for several surveys)

| Survey | Refs | In window | n | ANCHOR | STAGE1 | Screened | Admitted | Placed |
|---|---|---|---|---|---|---|---|---|
| Xi 2023 | 521 | 411 | 106 | 27 (26%) | 27 (26%) | 27 (26%) | 26 (24%) | 21 (20%) |
| Wang 2024 | 155 | 145 | 84 | 23 (27%) | 23 (27%) | 23 (27%) | 23 (27%) | 22 (26%) |
| Guo 2024 | 56 | 56 | 43 | 20 (46%) | 20 (46%) | 20 (46%) | 19 (44%) | 17 (40%) |
| Huang 2024 | 46 | 45 | 23 | 8 (35%) | 8 (35%) | 8 (35%) | 7 (30%) | 5 (22%) |
| Sumers 2024 | 95 | 93 | 45 | 11 (24%) | 11 (24%) | 11 (24%) | 11 (24%) | 9 (20%) |
| Sapkota 2025 | 238 | 201 | 83 | 35 (42%) | 34 (41%) | 34 (41%) | 33 (40%) | 23 (28%) |
| Ramos 2024 | 520 | 454 | 70 | 25 (36%) | 25 (36%) | 25 (36%) | 22 (31%) | 17 (24%) |
| Raza 2026 | 98 | 80 | 51 | 26 (51%) | 26 (51%) | 26 (51%) | 25 (49%) | 13 (26%) |
| Zhang 2024 | 230 | 215 | 87 | 54 (62%) | 54 (62%) | 54 (62%) | 52 (60%) | 34 (39%) |
| Durante 2024 | 99 | 96 | 37 | 3 (8%) | 3 (8%) | 3 (8%) | 3 (8%) | 1 (3%) |

Recall depends on when the citing survey was written. The 2023 surveys (Xi,
Wang, Sumers, Durante) cite the work that founded the field. That work came
before the "LLM agent" phrase settled, and recall for those surveys is 8–27%.
For later surveys (Zhang, Raza) it is 51–62%. Recall by the cited paper's own
year is 1 of 17 before 2023, 41 of 161 (25%) in 2023, 58 of 116 (50%) in 2024,
and 44 of 90 (49%) in 2025–26.

## Why papers are missed (240 of 384)

| Cause | n |
|---|---|
| Own title and abstract do not match ANCHOR | 240 |
| Admitted as related-work (not placed, by design) | 30 |
| Admitted as primary, not placed | 11 |
| Screened out (R-1: 1, R-2: 2, R-3: 2, R-4: 3) | 8 |
| Failed STAGE1 (no abstract in OpenAlex) | 1 |
| Outside window | 0 (the window was applied when the anchor set was built) |
| Matches today but was not retrieved | 0 |

No anchor paper was lost between STAGE1 and screening. Every live STAGE1 hit
was in the retrieved set.

**Vocabulary of the 240 query misses**, as classified by `no_phrase_class` in
the script:

| What the paper says instead | n | Examples |
|---|---|---|
| Uses "agent" and an LLM term, but in no listed phrase ("embodied agents", "language agents", "agents powered by LLMs", "agent-based … with GPT") | 102 | Language Models as Zero-Shot Planners; SayCan; Inner Monologue; Blind Judgement; DECKARD |
| Never uses the word "agent" (tool-augmented LM, browser-assisted, robot, planner, simulation) | 75 | MRKL; WebGPT; TALM; LM-Nav; Socratic Models; Social Simulacra |
| Uses a clause-2 phrase ("AI agent", "autonomous agent", "agentic AI") but never says LLM, GPT or "large language model" (says "language model", "foundation model", "large model") | 37 | CALM; Cicero; Agent AI (Durante); Visibility into AI Agents |
| Uses "agent" with no LLM term at all | 21 | BlenderBot 3; Foundation Models for Decision Making; Harms from Increasingly Agentic Algorithmic Systems |
| Title only, with no abstract in OpenAlex | 5 | TidyBot; Governing AI Agents; Octopus; ORGANA |

Terms the missed papers use most: "language model" 180, "agent" in any form 162,
"LLM / large language model" 155, "environment / interactive" 90, "plan" 85,
"reason" 74, "GPT" 65, "feedback / reflect" 61, "tool" 54, "simulat" 52,
"autonomous" 51, "robot" 50, "multi-agent" 43, "embodied" 32.

## Threats to validity

- **Biased anchor set.** Survey reference lists lean toward highly cited, early
  (2022–23) work, and toward the surveys' own sub-areas: Ramos covers chemistry,
  Durante multimodal and embodied work, Zhang memory. Early papers describe the
  same systems in vocabulary that came before the phrase "LLM agent". So the set
  understates recall for the 2024–26 bulk of the 12,060-work corpus. Recall on
  2024+ anchors is 102/206 (50%). The set also comes from ten surveys only, and
  268 of its 384 papers are cited by just one of them, so each survey's
  emphasis carries straight into the set.
- **One judge.** The LLM-agent judgement was made by a single model, from title
  and abstract, with no second rater and no agreement statistic. The borderline
  calls shift the denominator by a few percent: role-play chatbots,
  conversational memory, VLA robot policies, LLM-assisted (rather than
  autonomous) science, and plain LLMs as game players. Every call is recorded
  in `judgements.json` and can be audited.
- **Live index, not run-time index.** The ANCHOR and STAGE1 tests ran on
  2026-11-13. The same filter now counts 20,572 works over the window, against
  28,886 when the corpus was built (2026-08-27 to 2026-09-01), so OpenAlex's
  search behaviour or records changed. Attribution to retrieval is unaffected,
  because it uses the records retrieved at run time: no anchor paper that the
  run missed matches ANCHOR and STAGE1 today. The split between "no phrase" and "failed STAGE1"
  for papers that were not retrieved comes from today's records.
- **Corrupt records.** Two anchor papers were retrieved only through another
  paper's text stored under their id (see above). More such records may exist
  in the corpus.
- **Matching.** Matching uses the dedup keys and no fuzzy matching. A version
  whose title was reworded, and that has a different DOI, would count as a miss.
