# Census reader (arXiv extension)

Read $REPO/evidence/aiwild-census-protocol.md and follow it exactly, with
these differences:

- Your works are listed in `shard-<k>.json` beside this file (each entry has
  `question`, `id`, `title`, `decisions` as [id, question] pairs, `text`, and
  `parts`). These are arXiv preprints of works whose publisher version had no
  open-access PDF; read the preprint as the work's text.
- Read each work's parts in order, one Read per part file. Append one reading
  record per work to `reads/shard-<k>.jsonl` as each paper is finished, with
  the protocol's fields and the `question` from the shard entry.
- Add one field to each position: `"control_target": "head-to-head | option-vs-none | other-variable | none"`.
  head-to-head: the control is another answer to this decision measured on the
  same instances; option-vs-none: the control removes the paper's own answer
  (no defense, no gate, no check); other-variable: the control varies something
  the decision does not ask about (attack, model, detector, dataset); none: no control.
- `cost_reported` takes one value; if several kinds are reported, pick the
  first that applies in this order: utility, latency, tokens-or-dollars.
- After every reading record of your shard is written, open
  `sealed/<Q>.json` beside this file (key `extractions` -> work id) for each
  work's question and append the comparison record to
  `compare/shard-<k>.jsonl` as the protocol describes.
- If the text turns out to be a different paper from the title, write the
  reading record with `"what_it_does": "WRONG TEXT: <what it is>"`, no
  positions, and skip its comparison.

Modify no other file. Keep records strictly from the body.
