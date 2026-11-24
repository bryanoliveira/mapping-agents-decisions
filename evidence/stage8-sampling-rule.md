# Stage 8 — deep-dive sampling rule

**Fixed 2026-09-02, before any paper was read.** This file exists so the sample
cannot be adjusted after seeing which papers agree with the abstract-level
extraction. `search/sample_deep_dives.py` implements it; the counts below come
from `sample_deep_dives.py plan` against `taxonomy5` and `screening5`.

## What the stage measures

How much of what we concluded from an abstract survives reading the paper. The
figure is per taxonomy theme, with its N, and every disagreement records its
direction — whether the abstract overclaimed or undersold.

A disagreement is a finding about the literature, not a defect in the method.
Abstract-level overviews are useful, and a gap between abstract and full text
says the field is not describing its own work accurately. In a field growing
faster than anyone can read it, what it costs to decide from an abstract alone
is exactly what a survey should quantify. The agreement rate qualifies the
synthesis as a stated confidence; it is never a veto. A low rate in one theme
narrows what that theme may assert without invalidating the overview.

## The strata

Ranking by citation count alone prefers work that has had time to accumulate
citations — older, already-canonical papers. Much of the interesting recent work
is a preprint from the last few months with no citations at all. **Recency and a
low citation count are not filters.** Each theme's pool of open-access works is
partitioned **sequentially** into three strata, in this order:

1. **seminal** — the most cited, with **no age floor**. The canon of the theme.
2. **frontier** — the newest by publication date, drawn from what seminal did
   not take. No citation condition of any kind, in either direction.
3. **typical** — the interquartile range by citations, drawn from the remainder.
   The ordinary case.

The partition is sequential, so **each work belongs to exactly one stratum** and
no rule is needed to break ties between them. It also means `frontier` is the
recent end of the literature that the canon did not already claim, rather than a
paper that happens to be both new and heavily cited.

`seminal` carries no age floor because in this field the floor is nearly inert.
Checked against the corpus: in three of the four largest themes, removing a
two-year floor changes neither of the top two picks, because the most-cited work
is already from 2023–2024. Where it does act it excludes genuinely seminal
recent work — in Evaluation and Measurement it was suppressing a 141-citation
paper from September 2024. An age condition that mostly does nothing, and
otherwise removes the right paper, is not worth defending in print.

`frontier` carries no citation condition because it does not need one. Work
published in the last months has not had time to be cited, so ranking the recent
end by date alone admits uncited work in the proportion the literature actually
produces it. An explicit "uncited" quota would instead decide that proportion in
advance, which is a thumb on the scale rather than a sample.

Peer-review status is a confidence marker on the evidence, never a selection
gate. Preprints are sampled on the same terms as published work.

## Eligibility

Only open-access records with a reachable PDF are eligible, and the OA rate is
reported per theme rather than hidden. A theme with a low rate yields a weaker
estimate and the report says so.

Five works are excluded as citation-inheriting deposits — records whose citation
count is inherited from a parent deposit rather than earned, which would
otherwise put the wrong paper in the `seminal` stratum. Verified against the
arXiv API; see `evidence/citation-inheriting-deposits.md`.

## Sample size, and what the threshold actually gates

`--per-stratum 3` — up to three works per stratum per theme, so at most nine per
theme.

**Every one of the 35 themes is sampled.** The threshold below governs only
which themes get their own *reported agreement figure*; it never removes a theme
from the corpus, the taxonomy, the evidence export, or the reading.

A theme's agreement figure is reported when the theme has **at least 10 works
with a reachable OA PDF**. The threshold is set here, before reading, and it
follows from the measurement: an agreement percentage computed over one or two
papers looks like a finding and is not — "100% agreement (N=1)" carries no
information about the theme. Themes below the floor are named in the report with
their OA count, and their reads still inform the qualitative discussion.

This is the same rule already applied to thin decisions in the taxonomy: **the
floor governs what may be asserted, not what is kept.**

The tail is genuinely thin. Eight themes hold four or fewer works in total, and
Observability and Debugging, Output Formatting and Integration, and
Domain-Specific Application Design hold exactly one each.

Two themes have **no** OA PDF at all and so contribute no full-text read:
Long-Horizon Stability and Alignment (7 works), Domain-Specific Application
Design (1 work).

The open-access PDFs of the below-threshold themes are downloaded regardless, so
the material is on hand if a theme needs qualitative examination later.

## The qualifying themes, with their OA depth

| Theme | Works | With OA PDF |
|---|---|---|
| Agent Control Flow and Orchestration | 2,542 | 1,034 |
| Planning and Reasoning | 1,509 | 648 |
| Memory and Context Management | 1,937 | 585 |
| Evaluation and Measurement | 1,553 | 568 |
| Safety, Security, and Compliance | 1,347 | 384 |
| Input and Interface Design | 968 | 378 |
| Knowledge Integration and Representation | 601 | 249 |
| Failure Handling and Recovery | 854 | 231 |
| Learning and Adaptation | 541 | 213 |
| System Architecture and Configuration | 415 | 179 |
| Model Selection and Routing | 274 | 136 |
| Human Oversight and Interaction | 273 | 113 |
| Resource Allocation and Efficiency | 305 | 101 |
| Output Validation and Safety | 304 | 96 |
| Model Training and Optimization | 184 | 62 |
| Deployment and Infrastructure | 64 | 23 |
| Feedback and Self-Correction | 49 | 18 |
| Interpretability and Auditability | 53 | 15 |
| Uncertainty and Error Management | 36 | 14 |
| Input Interpretation and Intent Handling | 23 | 14 |

## Reading procedure

The full text is read **without the abstract-derived extraction in view**, and
the two are compared afterwards. Reading the extraction first would let it
anchor the reading, and the number this stage produces would measure the anchor
rather than the literature.

Each comparison records: the work id, the theme, the stratum it was drawn from,
whether the full text agrees with the abstract-level conclusion, and where it
does not, the direction — **overclaimed** (the abstract asserts more than the
paper shows) or **undersold** (the paper shows more than the abstract claims).
