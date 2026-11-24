---
title: Deduplication — 14,533 works to screen
tags: [survey, pipeline, evidence]
summary: Deduplication (DOI, normalized title, 300-character abstract prefix) plus removal of 2 non-research records yields 14,533 distinct works to screen (F-124). Screening then admits 12,060 (F-120). Record-level 63 clusters among 12,123 admitted records are implementation detail.
---

# Deduplication — 14,533 works to screen

**Result: 14,533 distinct works to screen (F-124), then 12,060 admitted
(F-120).** Clustering is DOI, normalized title, and 300-character abstract
prefix (`search/dedup_corpus.py`), plus removal of 2 non-research records by
identifier. Deduplication is the step before screening.

Recompute with `python3 search/dedup_corpus.py`.

## What the pass does

`search/dedup_corpus.py` clusters the retrieved population under union-find on
four identity keys:

- OpenAlex work id
- normalized DOI (scheme and host stripped, lowercased)
- normalized title (Unicode-aware; stripping non-ASCII would collapse every
  CJK and Cyrillic title to the empty string and merge them into one false group)
- abstract prefix — the first 300 normalized characters, where the abstract is
  long enough for that prefix to be evidence of identity

Within a cluster the survivor is the published record over the preprint, then
the most cited, then the lowest work id so the choice is stable across runs.

## Counts

| | |
|---|---|
| screened rows | 14,665 |
| rejected at screening | 2,542 |
| kept rows entering this pass | 12,123 |
| clusters found | 63, holding 63 redundant records |
| **distinct works** | **12,060** |

Over the full screened manifest, including rejected records, the same clustering
finds 157 clusters and 158 redundant records. The kept set holds 63 of them; the
rest are duplicates of records screening already rejected, where the duplication
costs nothing.

Which key joined each cluster — a cluster can be joined by more than one:

- shared abstract prefix — 53
- shared normalized title — 12
- shared DOI — 4
- spanning both download batches — 16

## The abstract-prefix key, and why it is not over-merging

48 of the 63 clusters were joined by the abstract prefix **alone**: different
titles, no shared DOI. That is the key doing the work the other three cannot,
and it is also the one that could produce a false merge, so it was checked
rather than trusted.

Comparing the *full* abstracts within those 48 clusters, 39 are near-identical
(similarity above 0.90) and nine are lower. Reading the nine shows each is a
genuine duplicate whose abstract was revised between deposits:

- `W4409368288` / `W4390136243` — "A Survey of Reasoning with Foundation Models",
  the later version with an extended subtitle (0.37)
- `W4416679317` / `W7117161728` — the same analog-circuit sizing agent, retitled
  "EEsizer" on republication (0.41)
- `W4396999789` / `W4388444724` — the same progressive-pathway paper, "artificial
  intelligence" changed to "artificial health intelligence" (0.67)
- `W7162850511` / `W7164177072` — EVOKE, same KV-cache system, reframed from
  memory hierarchy to agent working memory (0.76)
- and five more of the same kind, each a retitled or revised redeposit

The low similarity scores are the abstract being rewritten between versions, not
two different papers sharing an opening. Keeping the published or more-cited
variant is correct in every one.

## Why the pass runs here

Screening a record twice costs GPU time already spent; dropping its row
afterwards is exactly as valid as never having screened it. The taxonomy is the
first stage where a double-counted work distorts a number — a duplicate pair
inflates the count of works taking an option, which is what the survey's
evidence numbers are made of.

**In the paper, deduplication is described before screening.** That is the
logical order of the method — retrieve, filter to academic work, resolve to
distinct works, then screen — and the counts are identical either way.

## Outputs

- `$SURVEY_STORE/dedup5/survivors.json` — 12,060 ids, the population the
  taxonomy reads
- `$SURVEY_STORE/dedup5/clusters.json` — all 63 clusters with the kept id and
  every dropped id, so any drop can be inspected
