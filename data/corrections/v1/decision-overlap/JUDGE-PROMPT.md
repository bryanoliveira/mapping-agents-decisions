# Decision-overlap judge

Input: `batch-0.jsonl`, the safety-facing decisions of an LLM-agent decision
map, one per line: `decision_id`, `theme`, `subtheme`, `question`, `works`,
`status`, `top_options` (up to three option rows).

The taxonomy was induced once, and some decisions ask nearly the same question
at different levels of specificity, e.g. "Where should the policy enforcement
logic for agent actions reside?" and "Where is the security policy enforced to
prevent unauthorized tool execution?".

Task: cluster decisions that ask the **same question**: a builder who has
answered one has answered the other, and the option rows answer both. A
narrower question that is a sub-case of a broader one belongs in the broader
one's cluster only when its options are a subset of the broader options. Be
conservative; most decisions stay alone.

Output file `out-0.json`: {"clusters": [{"ids": ["D-...", "D-..."], "shared_question": "one sentence", "note": "why these are one question"}]}
List only clusters of two or more decisions. Modify no other file.
