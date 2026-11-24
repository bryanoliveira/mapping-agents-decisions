# Field-wise agreement judge

You are validating an LLM-built literature map of LLM-agent engineering decisions.
Each packet (one JSON line) is one paper that was read in full during an audit.

Packet fields:
- `title`, `abstract`
- `fulltext`: path to the paper's full text (plain text, often long; use Grep with
  context or Read with offset/limit, do not read the whole file at once unless short)
- `audits[]`: one per audited theme, each with
  - `sealed_extraction`: what a bulk model extracted from the ABSTRACT only
  - `fulltext_reading`: what a full-text reader wrote after reading the whole paper
  - `compare`: the reader's verdict on whether the extraction's claim fields
    (`takeaways`, `results`) match the full text; `direction` and `where` explain a
    disagreement
- `placements[]`: every place the map files this paper: a decision question
  (`decision_id`, `theme`, `decision`) and the option label it is filed under (`option`)

## Task A — every placement

For each placement judge, against the FULL TEXT (use the reading record as a guide,
but confirm in the full text before any `partly` or `no`):

`decision_addressed`:
- `yes`: the paper's own system or study makes, or studies, a choice on this
  decision question.
- `partly`: the paper touches the question only in passing, or the question is
  phrased much broader/narrower than what the paper actually decides.
- `no`: the paper does not address this question.

`option_held` (the option label as a description of the paper's own approach):
- `yes`: the label describes what the paper does or argues.
- `partly`: related, but the label overstates, misstates, or over-generalizes it.
- `no`: the paper takes a different option, or none.
- `cannot_tell`: the full text does not settle it.

## Task B — every audit with `compare.agrees == false`

Code the source of the claim-field disagreement:
- `abstract_framing`: the extraction is a faithful reading of the ABSTRACT; the
  abstract itself claims more (or less) than the body supports.
- `extraction_error`: the extraction asserts or omits something the abstract does
  not support (the model misread the abstract).
- `both`: both contribute materially.
- `ambiguous`: cannot be told apart.

Compare the `sealed_extraction` against the `abstract` text first; only then look at
the body.

## Output

Write one JSON object per packet, one per line, to the output file you were given,
in packet order. Write incrementally (append after every few packets) so work is
not lost:

{"id": "W...",
 "placements": [{"decision_id": "D-....", "option": "<copied verbatim>",
                 "decision_addressed": "yes|partly|no",
                 "option_held": "yes|partly|no|cannot_tell",
                 "note": "one sentence, with a short quote or section pointer for any partly/no"}],
 "disagreements": [{"theme": "...", "source": "abstract_framing|extraction_error|both|ambiguous",
                    "note": "one sentence"}]}

`disagreements` is empty when every audit agrees. Do not skip packets. Judge each
placement independently; do not be lenient because the map is "about positions":
the question is whether this paper belongs here with this option. Do not modify
any file other than your output file.
