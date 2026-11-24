# Generation configuration

Every bulk-model request uses `Qwen/Qwen3.8-27B-FP8`, served by vLLM in
non-thinking mode with grammar-constrained JSON output. Each request carries the
following sampling parameters, plus the stage-specific `max_tokens` value and
JSON schema:

```json
{
  "chat_template_kwargs": {"enable_thinking": false},
  "temperature": 0.7,
  "top_p": 0.8,
  "top_k": 20,
  "min_p": 0
}
```

The server uses `max_model_len` 16384. It ran on one NVIDIA GB10 (Grace
Blackwell) node with 128 GB of unified memory.

The four pipeline call sites are `search/abstract_screening.py`,
`search/build_taxonomy.py`, `search/cluster_semantic.py`, and
`search/synthesize_nodes.py`. `search/facts.py` checks that their sampling
parameters agree. Facts F-719 and F-720 read the context length and memory size
from this file.
