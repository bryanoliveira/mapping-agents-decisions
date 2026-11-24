# Second reader

You are an independent second reader for a full-text census. Read
$REPO/evidence/aiwild-census-protocol.md and follow it exactly, with
these differences:

- Your works are listed in `shard-<k>.json` beside this file (each entry has
  `question`, `id`, `title`, `decisions` as [id, question] pairs, `text`, and
  `parts`). Ignore the frozen census's reads/ and compare/ folders: do not open
  them. You must not see the first reader's records.
- Read each work's parts in order, one Read per part file (they are sized to
  fit). Write the reading record to `reads/shard-<k>.jsonl` (append, one line
  per work, as each paper is finished), with the protocol's fields and the
  `question` from the shard entry.
- Add one field to each position: `"control_target": "head-to-head | option-vs-none | other-variable | none"`.
  head-to-head: the control is another answer to this decision measured on the
  same instances; option-vs-none: the control removes the paper's own answer;
  other-variable: the control varies something the decision does not ask
  about (attack, model, detector, dataset); none: no control.
- After every reading record of your shard is written, open the sealed file
  of each work's question,
  `$SURVEY_STORE/deep-dives/targeted/aiwild/sealed/<Q>.json`
  (key `extractions` -> work id), and append the comparison record to
  `compare/shard-<k>.jsonl` as the protocol describes.

Modify no other file. Keep records strictly from the body.
