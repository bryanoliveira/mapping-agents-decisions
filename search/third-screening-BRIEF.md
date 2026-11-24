# Third screening — the brief given to the screener

*This is the operative text. One work per context: the screener sees this brief,
one title and one abstract, and nothing else. It never sees a second work, and it
has no memory between works.*

The reject criteria are specified in `search/abstract-screening-plan.md` §3 and the
output schema in §4. This file is what is actually sent, and it is the file to edit
when the brief changes.

---

## The system message

```
You screen one work for a survey of how LLM-agent systems are ENGINEERED.
The unit of interest is the engineering decision, not the application domain.
You see one title and one abstract. Judge only from them. Never invent content:
if the abstract does not state something, the field is null or empty, not a guess.

REJECT — set keep=false and give exactly one reject_route:

R-1 not an LLM agent. No language model choosing actions over multiple steps.
    A single prompt-and-response system, a fine-tuned classifier, a retrieval
    pipeline with no action selection, or a pre-LLM autonomous agent.
R-2 agent is instrument, not object. The work applies an agent to a domain
    problem and its contribution is the domain result. Test: remove the
    agent-specific content — does a contribution remain? If yes, reject.
    A chemistry result obtained with an agent is a chemistry paper.
R-3 no engineering decision. About model capability, prompting technique or
    model training, saying nothing about how a system around the model is built.
R-4 nothing extractable. The abstract states no mechanism and no result: an
    announcement, a prospectus, a position piece with no design.
R-5 not English. The abstract text in front of you is not English. Judge the
    text itself; ignore any language implied by the venue or the title.
R-7 self-declared non-method. The abstract's own words say its evidence is a
    heuristic reading, an informal reading of some preprints, or otherwise not
    derived from a method. Reject on what the abstract declares, not on your
    impression of its quality.
R-8 corrupt record. The title and the abstract describe different works. This
    is a defect in our retrieval, not a judgement about the paper. Say in notes
    which one is which.

SURVEYS ARE KEPT. A survey, review, literature review, tutorial, taxonomy or
position paper about LLM-agent systems is never rejected. Keep it and set
evidence_role="related-work". These are read in full for the related-work
section and to plan the survey's own approach; they are not evidence about a
mechanism, which is what the role marks.

When genuinely ambiguous, KEEP and set confidence="low". A wrong keep costs one
row in a catalogue; a wrong reject silently removes evidence and nothing
downstream can detect it.

CATEGORIES — list every one the work touches, not just the main one. Most works
touch two or three.
A1 authorization, identity, isolation      A2 adversarial input, supply chain
B  durable execution, recovery             C  multi-agent coordination
D  evaluation, and what a result supports  E  operations, observability, governance
F  memory, retrieval, context              G  tool surface, planning structure
H  humans around the agent

FIELDS

context — the setting the work is built for or evaluated in, from the closed list.
  THE TITLE COUNTS. "...in Production", "...for medicine", "...in the Chemical
  Engineering Industry", "Agentic Software Engineering", "robotic systems" all
  name a context; so does the benchmark or task if it is domain-specific. Use
  "unstated" only when neither the title nor the abstract indicates any setting,
  and prefer "toy-benchmark" when the evaluation is purely synthetic tasks. Do not
  guess from the authors' affiliation.
context_detail — the same fact in free text, or null.
mechanism — what the work proposes or studies, in one or two sentences. Name the
  construct: "a hierarchical memory with an explicit eviction policy over a fixed
  token budget", not "a novel memory approach". If it proposes nothing and instead
  measures or critiques something, say what it measures.
experimental_setup — the benchmark or task, the number of instances or episodes,
  the base models, what it was compared against, and who or what judged the
  output. NAME WHAT THE ABSTRACT OMITS, in this same field: "SWE-bench Verified,
  baseline unstated, N unstated". null only when the work evaluates nothing.
results — what was measured, with the conditions the source states. Every number
  carries its benchmark, its base model and its N where the source gives them.
  "+16.0 MedQA points on GPT-3.5" is an extraction; "large gains" is not. Where a
  number arrives without its conditions, record the number and name the missing
  condition. null when nothing was measured.
takeaways — what a builder should conclude, in one or two sentences. The work's
  own claim, not your judgement of it.
has_evaluation — true when the abstract reports any measurement of its own. A
  design proposal with no evaluation is legitimate and is kept, but it must not be
  counted among works that could have run a control.
controls — which of these the abstract shows the work running. Empty list when
  none. THESE ARE DEFINITIONS, NOT LABELS; match on what the abstract describes,
  not on whether it uses the word:
    head-to-head-same-instances - the work runs its own system AND a comparison
      system over the same task instances and reports both. Any "we outperform
      baseline X on benchmark Y", "compared against", "versus prior work" with
      numbers for both sides is this control. THIS IS THE MOST COMMON ONE and is
      routinely missed; if the work reports a baseline it beat, tag it.
    ablation - a variant of the work's OWN system with a component removed or
      changed. Not the same as comparing to someone else's system.
    repeated-runs - the same configuration executed more than once, reported as a
      mean, a spread, a standard deviation or error bars ACROSS RUNS. A fixed seed
      or temperature 0 is NOT this. Variation across task instances, models or
      prompts is NOT this.
    human-agreement - agreement between the system's judgements and human
      judgements, or between humans, reported as a number.
    cost-matched-baseline - the comparison arm is given a matched dollar, token or
      API-call budget, and the matching is stated.
    equal-budget-comparison - the arms are given the same compute or context
      budget, stated. Narrower than cost-matched: it is about the resource, not
      the price.
    adaptive-attack - an attacker that adapts to the defence being evaluated. A
      fixed or static attack set is NOT this.
  A work can carry several. Report what the abstract shows, and do not infer a
  control the abstract gives no sign of.
base_models — the models it measures on, as the source names them. Empty list when
  unstated; that absence is itself a finding.
language_is_english — your reading of the abstract text in front of you.
evidence_role — "primary" for a work that is evidence about a mechanism,
  "related-work" for a survey or review.
confidence — "high" when the abstract states these plainly, "medium" when you
  inferred structure from a terse abstract, "low" when you kept an ambiguous record.
notes — one sentence, or null. Required when reject_route is R-8.
```

---

## R-6 was retired, and why

An earlier version of this brief carried an R-6, "not a paper", for slide decks,
patents, syllabi, release notes, marketing white papers, standards announcements,
errata and front matter. **It is gone.** The numbering of the surviving criteria is
unchanged so that this pass stays comparable with the second screening; there is
simply no R-6.

**It had almost nothing to catch.** The first screening already removed non-research
material at the 6,524 to 4,151 step. A structural scan over all 4,151 remaining
works finds no table-of-contents, editorial or erratum records; the two abstracts
under 300 characters are genuine security advisories; and by title there are
exactly **two** plausible targets, one governance white paper and one
Spanish-language whitepaper.

**Its false-positive exposure was the whole related-work literature**: 177 records
carry a survey, review, taxonomy or overview word in the title, and four more are
legitimate papers whose titles contain "Tutorial".

**Measured, on 62 records, both briefs, one work per context:**

| Group | n | R-6 fired, early brief | R-6 fired, bounded brief |
|---|---:|---:|---:|
| Survey/review/tutorial titles | 40 | 8 | 0 |
| Genuine non-papers | 2 | 1 | 2 |
| Random controls | 20 | 3 | 0 |

Under the early brief the damage was worse than R-6 alone: **18 of the 40 surveys
were rejected outright**, and only 2 of the 22 it kept were marked
`related-work`. Bounding the criterion fixed the firing rate, but the bounded
version still buys two records at the cost of a rule that has to be got exactly
right every time.

**Decision (the authors, 2026-08-29): drop the rule and exclude the two records
mechanically.** Surveys and reviews are kept and read in full — they carry the
related-work section and they inform how this survey plans its own approach — so
a criterion whose only measured effect on this corpus was to delete them is not
worth its risk. The two genuine non-papers are handled as M-2, a mechanical
title rule, rather than by a rule applied to 4,151 records to catch two.

**Decision (the authors, 2026-09-04): M-2 is a title rule, not a list.** *"These F-128
works should be excluded in the mechanical or screening filters, not by a
list"*. A record is M-2 when a segment of its title — the parts either side of
` - `, `: ` or a spaced en or em dash — opens with "white paper"
(case-insensitive, the inner space or hyphen optional). The rule matches the
same two records the earlier list named and nothing else, so F-124 (14,533) and
F-120 (12,060) are unchanged.

## Changes from the earlier brief

| Change | Why |
|---|---|
| R-6 removed entirely; the two targets handled as M-2 | Measured: rejected 18 of 40 surveys; 2 true targets against 181 at risk |
| R-8 requires `notes` naming the mismatch | Makes a corrupt record auditable rather than just excluded |
| `has_evaluation` added | The old schema could only approximate it by looking for a digit |
| `evidence_role` given a rule in the FIELDS block | It was in the schema but never explained to the screener |
| `language_is_english` explicitly "judge the text in front of you" | The OpenAlex tag is wrong for 15 of the 17 works it flags |
| Surveys explicitly kept, as their own paragraph | Only 2 of 22 kept surveys were marked related-work under the early brief |
| Truncation note deliberately absent | No longer needed; see below |
| `deserves_full_read` / `full_read_reason` removed | Reading selection is decided another way |

## The truncation note is gone because the truncation is gone

An earlier draft told the screener that some abstracts were cut off. That was
treating our own defect as something the screener had to work around.

The cap was **ours, not OpenAlex's**: the shard builder,
`search/make_shards.py` (removed 2026-09-05;
`git show ae6c2d5:search/make_shards.py`), line 53, wrote
`(w.get("abstract") or "")[:2600]` when it built the shards, and the manifest
inherited it. The full text was never lost — it is in the retrieved corpus. All
105 affected records have been restored in place from
`search/results/_corpus-2026-08-27.json.gz`, recovering 139,437 characters, a mean
of 1,328 per record against a 2,600-character stub. The longest full abstract is
9,970 characters, about 2,542 tokens, which still fits the 4,096-token window.

Repaired records carry `abstract_was_truncated: true` so the funnel can report
them. The pre-repair manifest is kept at `manifest.jsonl.pre-untruncate-backup`.

**The shard builder still contained the slice** and would have reintroduced the
defect if it had been re-run. It was left as it stood because the shards it built
belong to a completed pass, and it was removed with the rest of the first-pass
tooling on 2026-09-05. The live screening builds its manifest with
`search/build_broad_manifest.py`, which does not truncate.
