# Field-wise agreement: does the map file each audited paper correctly?

*Run 2026-11-13 for the AutoMLR camera-ready, in response to the venue reviews
(`reviews/v18/venue-reviews-automlr.md`, issues A and B). Facts F-3630–F-3653.*

## Why

The stage-8 audit scored only an extraction's claim fields (`takeaways`,
`results`), not the fields that build the map. All three reviewers read the 41.2%
agreement as possibly a placement error rate. This run measures placement directly
and codes the source of each claim-field disagreement, which the audit had left
uncounted.

## Method

- Packets: `python3 search/fieldwise_agreement.py prepare` writes one packet per
  audited paper (201 papers, 445 placements, 128 disagreements) to
  `$SURVEY_STORE/camera-ready-validation/fieldwise/batch-{0..5}.jsonl`. Each packet
  holds the paper's title and abstract, the path to its full text, its sealed
  extraction, its full-text reading record and compare verdict for each audited
  theme, and every placement in `taxonomy5/taxonomy.json`.
- Judge: claude-opus-5.5 (default effort). Six parallel subagents, one batch each,
  all following the same protocol, `JUDGE-PROMPT.md` in the same store directory.
  Each placement gets `decision_addressed` (yes / partly / no) and `option_held`
  (yes / partly / no / cannot_tell). The judge confirmed every partly or no in the
  full text. Each disagreement gets `source`: abstract_framing, extraction_error,
  both or ambiguous. The judge compared the extraction with the abstract before
  reading the body.
- Output: `out-{0..5}.jsonl`. A script checked every output against its batch:
  same ids, the same (decision, option) pairs, and one source code per failed
  audit. All six pass. Tally: `python3 search/fieldwise_agreement.py report`.
  Facts: `python3 search/facts.py --check F-3630`.

## Result

| Field | yes | partly | no | cannot tell |
|---|---:|---:|---:|---:|
| decision addressed | 340 | 84 | 21 | — |
| option held | 296 | 111 | 37 | 1 |

- 424 of 445 placements (95.3%) address their decision at least in part, and 407
  (91.5%) hold their option at least in part.
- 251 (56.4%) are fully right on both fields. 50 (11.2%) are wrong on at least
  one field.
- Disagreement source, out of 128: abstract_framing 109 (85.2%),
  extraction_error 9, both 9, ambiguous 1.

The judges reported recurring patterns:

- **"Partly" option labels.** Most come from a label that generalizes beyond the
  paper, or one that answers a neighbouring question. This fits the reviewers'
  concern about near-duplicate decisions.
- **Labels filed under the wrong question.** Example: an attack method placed
  under output verification (W7163565354, five of its seven placements).
- **The option the paper argues against.** Examples: APPL filed under "ad-hoc
  prompt chaining", and ReAct-as-baseline filed under "standard ReAct loop".
- **Vacuous labels.** Labels of the form "no explicit X" that are true only
  because the paper ignores X.
- **Quirks in the audited set.** Two papers are only two-page extended abstracts.
  One full text is in Portuguese. One paper (W7154694279) states that Claude wrote
  it and that its results are illustrative synthetic figures.
- **Compare verdicts overridden.** In several packets the judge disagreed with the
  original reader's compare, finding that the wording blamed on the extraction is
  in the abstract.

## Threats

- **Not a human gold standard.** The judge is a model, and the successor of
  claude-opus-5, one of the three stage-8 readers.
- **Not independent of the audit.** The judge saw the compare `where` notes when
  coding the source of each disagreement.
- **Narrow sample.** The judged papers are open access and were sampled by
  stratum (seminal, frontier, typical), not drawn at random from the 9,289 placed
  works.
- **Not used to correct the map.** The sealed map is unchanged. The 50 misfiled
  placements are recorded in `out-*.jsonl` and have not been applied.
