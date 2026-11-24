---
title: screening5 anchor-gap reject audit
tags: [survey, screening, evidence]
summary: Audit of 30 sampled anchor-gap rejects against the rules that produced them, testing whether the 21.9% reject rate on that population is correct rather than over-strict. 29 correct, 1 borderline, 0 wrong.
---

# screening5 anchor-gap reject audit

## Why this audit exists

screening5 rejects **17.3%** of the corpus overall, against 3.2% in screening3
and 9.4% in screening4. A rate that moves by that much is either a finding or a
fault, and the difference matters: the taxonomy is built from what survives.

The rate is not uniform. Split by the manifest's own `source` field:

| Population | Rejected | Screened | Rate |
|---|---|---|---|
| facet corpus | 745 | 6,473 | 11.5% |
| anchor gap | 1,797 | 8,192 | 21.9% |

The anchor-gap population matched the anchor phrase but no topical facet, so a
higher irrelevance rate is what one would predict. Predicting it is not
measuring it, so 30 of its rejects were sampled and read against the rules that
produced them.

**A correction, recorded because it changed the number.** The first version of
this analysis split the corpus by "was this record also in screening3" and
reported 6.0% against 22.1%. That split was wrong: 2,153 facet records were also
new to screening5, so "not previously screened" and "anchor-gap" are different
sets. Reading the sample is what exposed it — seven of the thirty had no abstract
in the anchor-gap manifest, which is impossible for a record actually from that
source. The sampler now reads `source` from `broad-manifest.jsonl`. The corrected
facet rate is 11.5%, not 6.0%.

## Method

`python3 search/audit_reject_sample.py 30` draws a seeded sample (seed
20260901) of rejected records whose manifest source is `anchor-gap`, and prints
each with its assigned route, the rule that route names, and its abstract. This
audit was drawn when that population held 1,796 records; one more anchor-gap
record has since been rejected, so the same command now draws a different
sample of 30 from 1,797. The 30 records audited here are named below and can be
re-read individually.

Each was judged against the rule text in `search/abstract-screening-plan.md:160-208`.
The question asked was not "would I have rejected this" but "does the abstract
support the route the screener assigned" — the screener applies a rule, and the
audit checks the application, not the taste.

## Sample composition

- R-2 (agent is instrument, not object) — 15
- R-3 (no engineering decision) — 8
- R-4 (nothing extractable) — 6
- R-1 (not an LLM agent) — 1

This tracks the population's route distribution, where R-2, R-1 and R-4 dominate.

## Verdicts

**29 of 30 correct. 1 borderline. 0 wrong.**

### R-2 — the agent is the instrument (15 of 15 correct)

The rule's test is: remove the agent-specific content, does a contribution
remain? Every one of the fifteen passes it cleanly. `W4393924139` uses an LLM to
fly spacecraft in Kerbal Space Program and its result is a competition ranking.
`W7110902571` predicts 30-day heart-failure readmission from clinical notes.
`W4415303928` evaluates library FAQ responses. `W4413145476` (OmniDrive, 24
citations, the most-cited record in the sample) contributes a driving dataset.
`W7135087749` designs urban logistics. Strip the agent from any of these and a
cardiology, library-science, driving or logistics paper remains.

This is the route most likely to be contested by a reviewer, because several of
these works *are* about agents in the colloquial sense. The rule is narrower on
purpose: the survey is about engineering decisions that recur across agent
systems, and a paper whose contribution is a domain result does not report one
even when an agent produced it.

### R-3 — no engineering decision (8 of 8 correct)

These study what a model can do rather than how a system around it is built.
`W4412889565` measures whether LLMs syntactically adapt to a conversational
partner. `W4399510509` proposes a Theory-of-Mind benchmark. `W4414844087` probes
internal activations during grid-world navigation. `W4415868064` and
`W7161718936` propose training methods — self-play finetuning and private
fine-tuning — which are model-training contributions, not decisions about the
system surrounding a model.

`W7128956037` ("Alignment Is the Disease") is the **one borderline case**. It
reports 262 runs across 42 cells with effect sizes, which is real measurement,
and it concerns multi-agent LLM environments. It was rejected as analysing the
behavioural consequences of alignment rather than proposing an engineering
mechanism. That reading is defensible and I would not overturn it, but a second
screener could reasonably have kept it. Counted as borderline, not as an error.

### R-4 — nothing extractable (6 of 6 correct)

Three are unambiguous: `W4412887700` and `W7166806039` have abstracts consisting
only of author lists and proceedings metadata, and `W7169869370` is a journal
call for submissions. `W4411326089` ("AI Agents: Agent GPT") is a generic
description of what an agent is. `W7148785496` opens "Let's get one thing
straight: I am a builder, not a researcher" and describes an "Executive Function
Prosthetic" with no mechanism. `W7169781538` is a finance prospectus.

These are exactly the records the survey should not read, and the abstract text
settles each without judgement.

### R-1 — not an LLM agent (1 of 1 correct)

`W7129755003` studies sycophancy in single-turn LLM responses with 557 human
participants. No agent chooses actions over multiple steps.

## Finding

The 21.9% anchor-gap reject rate is **correct and expected**, not a symptom of an
over-strict screener. The sample shows the rule set doing what it was written to
do on a population that is genuinely noisier: works that mention LLM agents while
contributing to another field, works that study model capability rather than
system construction, and records with no extractable content at all.

The one-directional disagreement with screening3 supports the same conclusion
from the other side. On the 4,370 records both screened, screening5 flips 129
keep→reject and only 6 reject→keep, and the sampled flips are records the rules
should always have caught — a continual-pretraining paper, a position essay with
no mechanism, a nursing-education workflow, a Korean-language abstract the
English-only rule covers. The greedy configuration under-rejected; the corrected
configuration does not over-reject.

## What the paper may say from this

The reject rate is reportable as a property of the retrieval channels, with its
decomposition: an anchor-only query recovers roughly twice the irrelevance of a
faceted query, measured at 21.9% against 11.5% under one instrument at one
configuration. That is a methodological finding about broad bibliographic
queries, and it is licensed by this audit at abstract depth.

The audit's own limit belongs with it: 30 of 1,797 is a 1.7% sample, sufficient
to detect a systematic misapplication of the rules and not sufficient to
estimate the error rate to a tight interval. No claim of the form "the screener
is N% accurate" is licensed by it.
