# Stage 6 — taxonomy induction

Store: `$SURVEY_STORE/taxonomy5/`. Script: `search/build_taxonomy.py`. Every
pass ran in the `taxonomy5` tmux session on the control host, at the non-thinking generation
parameters recorded in `pipeline/generation-config.md`.

## Result

| Quantity | Value |
|---|---|
| Works in the pool | 10,829 kept primary rows within the 12,060 stage-5 survivors |
| Batches in the map pass | 434 of 434, indices 0..433 |
| Extracted (decision, option) rows | 11,003 |
| Distinct works cited | 9,289 |
| Out-of-batch id citations dropped | 58 |
| Raw decision phrasings | 2,816 |
| Canonical decisions, lexical passes | 1,579 (44% merged) |
| Canonical decisions, after semantic clustering | 1,180 |
| Decisions after cross-theme dedup — the count carried forward to stage 6b | 1,089 |
| Decisions after the stage 6b granularity test (the live count) | 1,141 |
| Themes | 35 |

**Where the last 52 decisions entered** <!-- 2026-09-04 -->: the 1,089 below is
the count after the five passes of this stage. Stage 6b (`pipeline/plan.md`,
"Depth and granularity") then tested the 7 decisions holding at least 2% of all
work-attributions; every one was split. Of the 62 sub-questions accepted, 52
entered `taxonomy.json` as new decisions and the 7 umbrellas stayed, keeping the
works no sub-question claimed (`taxonomy5/split-verdicts.json`,
`taxonomy5/granularity-report.md`; the 1,089-decision tree is the snapshot
before that split). 1,089 + 52 = 1,141, the count every downstream stage and
the fact table use (F-143). The 1,089 figures further down this page are the
stage-6 result as run.

Outputs: `map.jsonl`, `canon.jsonl`, `canon2.jsonl`, `parent.jsonl`,
`theme-merge.json`, `semantic/merge-decision-rounds.jsonl`, `taxonomy.json`,
`taxonomy.md`. The release ships all of these except `taxonomy.md`: that file is
a human-readable rendering written by `build_taxonomy.py report` before the
granularity split, so its header still counts 1,579 canonical decisions.
`taxonomy.json` is the tree of record and holds the 1,141 decisions (F-143).

## The five passes

**map** — 434 batches of 25 works. Each record is read once, in a context
holding only its own batch. No schema caps how many rows a batch may return, so
the 11,003 figure is a measurement rather than a ceiling.

**canon** — merges raw phrasings into canonical decisions. 47 batches of 60.

**canon2** — a second clustering round over what `canon` produced. 36 batches.

**parent** — assigns each canonical decision to an abstract theme. 27 batches.
All 1,579 decisions were assigned.

**consolidate** — merges theme names that differ only in wording, iterated to a
fixed point.

**report** — assembles the tree and states the merge ratio in the artifact
itself.

## Two defects found and fixed, both the same defect

A clustering pass sees one batch at a time, so it can only merge what shares a
batch. Both clustering levels had this failure, and both were found by reading
the output rather than by a test.

**At the decision level.** `canon` builds its batches in frequency order, so two
wordings of one question almost never met. Round one left three separate
canonical decisions for *how is memory bounded as history grows*, and twenty
phrasings of that one question spread across batches 1, 2, 12, 14, 20 and 24.
`canon2` reorders round one's output by content-word overlap — each phrasing
chained to its nearest unused neighbour — so near-duplicates share a batch, then
merges again. Fourteen of those twenty landed in one batch after reordering.
`canon_map()` composes the two rounds.

Measured: 2,816 raw phrasings → 2,111 after round one → **1,579** after round
two.

**At the theme level.** `consolidate` had the same shape: 122 names in chunks of
60, so most pairs never met. One pass left 52 themes, of which 31 were
title-cased variants of lower-cased ones — *Planning and Reasoning* sat beside
*reasoning and planning architecture* as separate themes. It now repeats over
the survivors, composing each round onto the mapping so far, until the names fit
one chunk or a round merges nothing.

Measured: 122 names → 61 → 35 → **35** (fixed point, three rounds).

## Truncation was refused, never absorbed

Thirteen of the 434 map batches produced more rows than a 12,000-token budget
holds, and `call()` refused them: `finish_reason == "length"` raises rather than
recording a partial batch. The budget cannot be raised — `max_model_len` is
16,384 and the prompt for 25 records takes 2-3k of it.

`cmd_map` now halves a batch that truncates and asks each half separately,
recording a `splits` field. One batch of the 434 needed this. Every record is
still read once in a context holding only its own batch: what shrinks is how
many records share a request, never how much the model may say about them. A
single-record batch that still truncates re-raises rather than being silently
trimmed.

## What the tree looks like

The seven largest themes hold 809 of the 1,089 decisions:

- Safety, Security, and Compliance — 180 decisions, 1,363 works
- Agent Control Flow and Orchestration — 176 decisions, 2,802 works
- Memory and Context Management — 127 decisions, 1,926 works
- Evaluation and Measurement — 91 decisions, 1,421 works
- Failure Handling and Recovery — 85 decisions, 1,137 works
- Input and Interface Design — 77 decisions, 1,045 works
- Planning and Reasoning — 73 decisions, 1,122 works

The tail is real and is not evidence of a defect: 11 themes hold two decisions
or fewer. A theme with one decision and one work supports no claim about the
field, and stage 7 marks such nodes `thin` by an arithmetic rule rather than
dropping them.

## The lexical clustering was replaced by a semantic one

The five passes above merged phrasings with Qwen, but what shared a batch was
decided by content-word overlap. That is a proxy for meaning, and it can only
merge phrasings that share words. Measured cost: **455 decision pairs at content
word Jaccard ≥ 0.6, involving 314 of the 1,579 decisions**, many identical in
meaning — "How should the system handle errors and failures during execution?"
beside "How should the agent handle failures or errors during execution?".

`search/cluster_semantic.py` replaces the proxy. It embeds every string
(`all-MiniLM-L6-v2`, 384 dims, CPU, 30 s for 1,579 items, so it never contends
with vLLM), groups them by cosine distance under **average** linkage, and then
asks the model to confirm each proposed group and name it.

Average linkage, not single: single linkage chains through intermediates, its
largest cluster jumping from 159 to 372 decisions between cosine 0.84 and 0.83.
The 0.20 distance threshold (cosine 0.80) was chosen by reading the clusters
produced at each threshold from 0.30 down to 0.12.

The two stages check each other. The embedding decides what is worth comparing;
the model decides whether it is really one question. Of the 217 groups proposed
in the first round the model **rejected 37** — "how is memory retrieved for use
in the agent's reasoning" and "how is agent memory extracted and maintained" are
close in embedding space and are different decisions.

Six rounds ran to a fixed point, each round re-embedding the merged tree:

    1,579 → 1,267 → 1,207 → 1,191 → 1,186 → 1,180 → 1,180

Then a second defect surfaced. Clustering merges within a theme, so a decision
the map stage filed under several themes survived as several nodes: **65 strings
across 156 nodes**, one of them under seven themes at once. Each copy carried
only part of the evidence, so a reduce over them would answer the same question
several times from partial work sets. `dedupe-themes` assigns each string to the
theme whose copy cites the most works and unions the rest into it: **1,180 →
1,089 decisions**.

**Themes remain 35.** Three overlapping name pairs were proposed at cosine 0.55
and above, and all three were rejected once the model judged them as areas of
design rather than as questions — including `Agent Control Flow and
Orchestration | Agent Autonomy and Control | Agent Capability and
Specialization`. The name overlap is lexical, not conceptual.

**9,289 works are cited before and after. No evidence was lost.**

`build_taxonomy.py report` regenerates `taxonomy.json` from the lexical canon
and reverted every semantic merge once already. Each round is therefore appended
to `semantic/merge-<level>-rounds.jsonl`, and `cluster_semantic.py replay`
reapplies the whole log plus the theme dedup. **After any `report`, run
`replay`.** The rebuild is deterministic: 1,579 → 1,180 → 1,089.

## Known limitation, carried forward

The **options** under each decision are not clustered. One node holds 933 works
across hundreds of option strings, most of which are near-duplicate wordings of
"a multi-agent system with specialised roles". Clustering ran at the decision
level and the theme level, not the option level.

This matters to any statement about what the field converges on: a share
computed over unclustered wordings measures the wording, not the field.
Stage 7 therefore derives settled-versus-open from the options **its own reduce
merged**, not from the raw counts in `taxonomy.json`. No number in
`taxonomy.json` about option shares may be quoted as a finding.
