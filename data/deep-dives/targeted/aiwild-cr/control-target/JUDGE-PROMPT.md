# Control-target judge

Input: `batch-0.jsonl`, one census position per line that a full-text reader
classed `measured-with-control`: the work id, the census `decision` (question)
and `decision_id`, the taxonomy option the work was `filed_option` under, the
reader's `position`, `control`, `result`, and `text` (path to the full text;
use Grep with context or Read with offset/limit; do not read the whole file).

Task: say what the control arm varies relative to the treatment, for this
decision:
- `head-to-head`: the control is another answer to this decision (another
  option a builder could choose for the same question), and both are measured
  on the same instances.
- `option-vs-none`: the control removes or disables the paper's own answer
  (no defense, no gate, no check), so the result shows the answer helps but
  does not compare it with another answer.
- `other-variable`: the control varies something the decision does not ask
  about (attack type, base model, detector, dataset, prompt), so the result
  does not test the mapped answer.
Confirm in the full text before choosing `other-variable`.

Output file `out-0.jsonl`, one line per input line, in order:
{"key": "...", "control_target": "head-to-head|option-vs-none|other-variable", "note": "one sentence naming the arms"}
Modify no other file.
