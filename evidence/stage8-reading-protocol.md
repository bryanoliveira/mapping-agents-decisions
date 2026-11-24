# Stage 8 — reading protocol

Fixed 2026-09-03 before the first paper was read. The sampling rule is in
`stage8-sampling-rule.md`; this file says how each sampled paper is read and how
the comparison is recorded so that the agreement figure measures the literature
and not the reader.

## Inputs, and what the reader may see when

Per theme, two files in `$SURVEY_STORE/deep-dives/`:

- `manifests/<theme>.json` — the works to read: id, title, date, citations,
  stratum, and the path of the full text (`text/<id>.txt`, extracted from the
  PDF with `pdftotext -layout`). It carries **none** of the abstract-level
  extraction.
- `sealed/<theme>.json` — the abstract-level extraction for the same works
  (context, mechanism, experimental setup, results, takeaways, has_evaluation,
  controls, base models, evidence role, confidence) from `screening5`.

The reader opens `sealed/` only after the reading record for every work in the
theme is written to disk. The record is what the reader concluded from the paper
alone; the comparison is then made against that record, not against a reading
shaped by knowing what the abstract had been taken to say.

## What is read

The full text, end to end. A paper whose extracted text is under about 1,500
words is a short paper or an extended abstract, and is read and recorded like
any other, with `short: true` on its record; a two-page paper cannot disagree
with its own abstract by much, and the figure should not hide that.

## The reading record

One JSON object per work, appended to `$SURVEY_STORE/deep-dives/reads/<theme>.jsonl`
as each paper is finished, so what is on disk when the reader stops is what is
kept:

```
{"id": "W...", "theme": "...", "stratum": "seminal|frontier|typical",
 "short": false,
 "what_it_does": "one or two sentences, from the body not the abstract",
 "setup": "what was built or run, with the base models named if any",
 "evidence": "what was measured, against which baseline or control; 'none' if it asserts without measuring",
 "main_result": "the paper's central claim as its body supports it, with the number if there is one",
 "peer_review_observed": "venue as seen in the document itself, or 'preprint'",
 "decision_positions": ["the engineering positions the paper takes, one per string"]}
```

Every field is filled from the body of the paper. Where the body does not
support a field, the record says so in that field rather than leaving it empty.

## The comparison record

After the theme's reads are all on disk, the reader opens `sealed/<theme>.json`
and appends one object per work to `$SURVEY_STORE/deep-dives/compare/<theme>.jsonl`:

```
{"id": "W...", "theme": "...", "stratum": "...",
 "agrees": true|false,
 "direction": "overclaimed|undersold|null",
 "where": "which extraction field disagrees, and how, in one or two sentences",
 "severity": "material|minor"}
```

- `agrees` is true when the abstract-level extraction's `takeaways` and
  `results` are what the full text supports: the same claim, at the same
  strength, with the same evidence status (measured vs asserted).
- `overclaimed`: the extraction asserts more than the paper shows — a result
  the body does not measure, a comparison that was not run, a stronger
  generality than the setup licenses, or `has_evaluation: true` where the
  paper asserts without measuring.
- `undersold`: the paper shows more than the extraction records — a measured
  result, a control, or a comparison the abstract did not mention.
- `material` means the disagreement changes what a reader would conclude about
  the decision the paper informs; `minor` means wording or emphasis. The
  agreement figure counts `agrees`; material and minor disagreements are both
  reported, separately.

The extraction being compared was produced from the abstract by a model. A
disagreement can therefore come from the abstract (the paper frames itself
differently from what it shows) or from the extraction (the model misread the
abstract). The `where` field says which, when the reader can tell; the report
counts both, because the survey's overview rests on the extraction as it is.

## The figure

Per theme with at least 10 open-access works (`agreement_min_oa` in
`sample.json`): agreement = agrees / N, with N stated, and the disagreements
listed by direction. Below the floor: N and the counts, no percentage. Both
computed by `search/stage8_report.py` from `reads/` and `compare/`, never typed
by hand.

## What the reader does not do

The reader records what the paper says and where it differs from the
extraction. It does not correct the extraction, the taxonomy or the synthesis;
those trees are final for this version, and a disagreement is a finding about
the field's framing of its own work, reported as such.
