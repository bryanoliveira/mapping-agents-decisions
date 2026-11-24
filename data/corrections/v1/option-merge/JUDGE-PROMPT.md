# Option-merge judge

Input: JSONL, one decision per line: `decision_id`, `question`, `works`,
`status`, and `options` (each `i`, `n` = works under the row, `text`). The rows
were written by a synthesis model that merged partial syntheses; some pairs
stayed unmerged, so a decision can list the same answer twice in different
words (example: two rows that both say the policy is enforced outside the model
by a deterministic layer, one naming BPF and silicon gates, the other "an
external logic engine decoupled from the LLM").

Task: for each decision, find groups of rows that give the **same answer to
this decision's question**. Judge relative to the question: two rows that
differ only in examples, wording, emphasis or mechanism detail the question does
not ask about are the same answer. Rows that a builder would choose between when
answering the question are different answers, even if related. A catch-all row
("no explicit mechanism") is never merged with a mechanism row.

Be conservative: merge only when you are confident a reader of the paper's
decision table would call the rows duplicates. Most decisions have no group.

Output: one JSON object per input line, in input order, appended to your output
file as you go:
{"decision_id": "D-xxxx", "groups": [[i, j, ...], ...], "note": "one sentence per group: the shared answer, or empty"}
`groups` lists only groups of two or more row indices; `[]` when none. Every
index appears in at most one group. Modify no other file. When done, check that
the output has one line per input line, in order.
