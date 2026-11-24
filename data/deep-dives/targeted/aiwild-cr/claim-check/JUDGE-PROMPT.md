# Claim check for three headline findings

Input `batch-0.jsonl`: every census position measured with a control at five
decisions. Each line has the decision, its leading option rows (by work count),
the reader's position/control/result/cost, and `text` (full-text path; use Grep
with context or Read with offset/limit).

For each line answer, from the full text:

- `arms`: the arms of the controlled comparison, in a few words each.
- For D-0501 (where in the pipeline checks are enforced):
  `compares_two_placements`: true if at least two arms are different
  placements of a safety check in the pipeline (e.g. input filter vs
  pre-execution gate vs output check vs layered), on the same instances.
  `matched_budget`: true only if the paper holds tokens, dollars or latency equal
  across those arms or reports each arm's cost so the reader can compare at a
  matched budget; say which.
- For D-0996 (how human oversight enters the workflow):
  `gate_vs_no_gate_safety`: true only if one arm has a human approval/validation
  gate and another arm lacks it, and a safety outcome (harm, unsafe actions,
  errors with safety consequence) is reported for both.
- For D-0507, D-0508, D-0547 (how constraints are enforced while the agent acts):
  `varies_enforcement`: true if the arms differ in the enforcement mechanism
  itself (e.g. gate vs no gate, external vs internal, one mechanism vs another).

Output `out-0.jsonl`, one line per input line, in order:
{"key": "...", "arms": ["...", "..."], "compares_two_placements": true|false|null,
 "matched_budget": true|false|null, "gate_vs_no_gate_safety": true|false|null,
 "varies_enforcement": true|false|null, "note": "one or two sentences with the evidence"}
Use null for fields that do not apply to the decision. Modify no other file.
