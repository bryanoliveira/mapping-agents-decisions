# Evidence index

This directory contains the evidence files used to reproduce the paper. The
top-level `README.md` defines the pipeline and its commands.

| File | Status | Purpose |
|---|---|---|
| [`facts.json`](facts.json) | current, generated | Contains the 2,978 fact objects that the paper can quote. `python3 search/facts.py --check` recomputes them from `data/`. |
| [`decisions.json`](decisions.json) | current, generated | Contains the 1,141 decision nodes and their leading options. |
| [`read-quotes.json`](read-quotes.json) | current | Declares the full-text quotations that the paper can use. |
| [`concurrency-calibration.md`](concurrency-calibration.md) | current | Records the measured concurrency settings for the model stages. |
| [`screening5-reject-audit.md`](screening5-reject-audit.md) | current | Audits a seeded sample of anchor-gap rejections from `screening5`. |
| [`stage5-deduplication.md`](stage5-deduplication.md) | current | Describes deduplication to 14,533 works before screening, then 12,060 admitted. |
| [`stage6-taxonomy.md`](stage6-taxonomy.md) | current | Describes the taxonomy passes and the final 35 themes and 1,141 decisions. |
| [`stage8-sampling-rule.md`](stage8-sampling-rule.md) | current | Defines the full-text sample before the readings start. |
| [`stage8-reading-protocol.md`](stage8-reading-protocol.md) | current | Defines the reading and sealed-comparison records. |
| [`stage8-unreachable.md`](stage8-unreachable.md) | current | Lists sampled works that the automated open-access fetch could not retrieve. |
