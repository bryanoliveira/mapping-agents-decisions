---
title: Concurrency calibration for the GPU stages
tags: [survey, pipeline, evidence]
summary: Measured throughput at two concurrency settings for the taxonomy map pass. The KV formula's 27 leaves two thirds of the cache idle; 54 is 25% faster at 61% cache. Calibration procedure and numbers for each parallel stage.
---

# Concurrency calibration for the GPU stages

Every concurrent stage derives its concurrency from `search/kv_budget.py` and
then **measures** it, because the formula is a safe starting point rather than an
operating point. This page records what was measured.

Recompute the starting point with `python3 search/kv_budget.py <max_tokens>`.
Measure by watching `vllm:num_requests_running`, `vllm:num_requests_waiting` and
`vllm:kv_cache_usage_perc` on `$SCREEN_BASE/metrics` while counting completed
batches over a fixed interval.

## Why the formula under-shoots

`kv_budget.py` computes `0.6 × KV capacity ÷ max_tokens`. It assumes each
sequence holds `max_tokens` of cache, which is the worst case: vLLM reserves
against that ceiling, but a real generation releases its blocks when it finishes,
and map responses finish far short of the 12,000-token budget they are allowed.

The result is a setting that is safe and idle. Measured on the live server, the
derived 27 ran 27 sequences with **zero** queued and the KV cache steady at
**34%** — two thirds of the cache doing nothing, and the client, not the server,
setting the pace.

## Taxonomy map pass — measured

Server: Qwen/Qwen3.8-27B-FP8 on the GPU host, KV capacity 553,504 tokens (706 blocks
× 784), `max_model_len` 16,384. Stage `max_tokens` 12,000, `MAP_BATCH` 25.

| concurrency | throughput | KV cache | running / waiting |
|---|---|---|---|
| 27 (formula) | 240 batches/h | 34% | 27 / 0 |
| 54 (chosen) | 300 batches/h | 61% | 48 / 6 |

Doubling the concurrency bought **25% more throughput**, not 100%: past the point
where the server's batch is full, extra requests wait rather than run. The small
standing queue at 54 (six waiting) is the sign that the client is now slightly
ahead of the server, which is where a stage should sit — the GPU never idles
waiting for the next request, and the queue is short enough not to stretch
per-request latency into timeouts.

**54 is the operating point for the map pass.** Preemptions stayed at 16 across
both settings, the count from before either run, so nothing was preempted at
either level.

## Restarting a stage to change concurrency is cheap

The map pass resumes by batch index against `map.jsonl`, and the pool is
deterministic — the same survivors in the same order produce the same batches.
Interrupting the 27-run after 51 batches and restarting at 54 resumed with "434
batches, 383 to do", losing only the requests in flight at the moment of the
interrupt. Calibration therefore costs a few batches, not a run.

## Procedure for the remaining stages

Each parallel stage repeats this before its production run:

1. `python3 search/kv_budget.py <the stage's max_tokens>` for the starting point.
2. Run at that value for a few minutes; record batches/hour, cache percentage,
   running and waiting.
3. Run at double; record the same three.
4. Take the higher value if throughput improved and the queue stays small;
   otherwise keep the lower. Record both measurements here.

The clustering passes (`canon`, `parent`) use `max_tokens` 4,000, for which the
formula gives 83. They will be measured the same way when they run.

## Where the capacity figure comes from — corrected 2026-09-02

`kv_budget.py` originally computed capacity as `num_gpu_blocks × block_size`
from `/metrics`. For this model that is wrong. Qwen3.8 is a hybrid — attention
layers and Mamba layers — and vLLM splits its blocks across several KV-cache
groups, so the product counts each block once per group. After the retune to
`--gpu-memory-utilization 0.90 --max-num-seqs 128`, `/metrics` reported 1,590
blocks × 784, or 1,246,560 tokens; the engine's own startup line read **"GPU KV
cache size: 311,248 tokens"**. The product overstated capacity about 4×, and the
"124" it derived for the Stage 7 merge was a number the server could not honour.

The tool now reads the engine's startup line from the container log, which is
the only place the server states the figure, and caps the result at
`--max-num-seqs`. The `/metrics` product remains only as a fallback and is
labelled an upper bound when used.

Note also that the retune **reduced** the KV cache, from 553,504 tokens at 0.55
to 311,248 at 0.90. The attention block is padded to 784 tokens so its page
matches the Mamba page (3.2 MB), and that padding grows with the allocation. The
throughput gain from the retune comes entirely from `--max-num-seqs 48 → 128`,
not from memory. Prefix caching was tried and dropped: it forces Mamba "align"
mode, which vLLM flags as experimental, and did not increase the cache.

## Stage 7 merge — measured on the retuned server

Server after retune: KV capacity 311,248 tokens, `max-num-seqs` 128. Stage
`max_tokens` 6,000. Corrected formula gives **31**.

Run at 120 (from the inflated figure, before the correction): 58 running,
62 waiting, KV cache 35%, preemptions 0 — for its first fifteen minutes.

### 0.90 is too high on a unified-memory host — measured failure

At 21:27 the engine stalled. Generation throughput fell to 0.0 tokens/s, the
`EngineCore` process sat in state **D (disk sleep)**, and `free -m` showed
**124,497 of 124,610 MB used with 112 MB available** and zero swap in use. The
kernel log carried repeated `NVRM: Out of memory [NV_ERR_NO_MEMORY]` from the
NVIDIA driver, and `/proc/pressure/memory` read `full avg60=7.56` — the host
was spending 7% of wall time with every task blocked on memory. `vmstat`
showed 1.7 GB/s of block reads with no swap: the kernel was evicting and
re-faulting the model's own memory-mapped weights. Stopping the container
returned the host to 120,298 MB available at once.

The cause is the GB10's unified memory. `--gpu-memory-utilization 0.90` lets
vLLM claim 109.5 GB of the 121.7 GB pool, but that pool is also the host's RAM,
page cache and every other process. The 12 GB left over was not enough once the
driver needed to allocate on top of it. The 0.55 setting the server ran at for
three days never hit this; 0.90 hit it in 15 minutes under load.

**Operating rule: on unified memory, treat the utilization figure as the share
of ALL memory, not GPU memory, and leave the OS at least 25 GB.** Relaunched at
**0.72** (87.6 GB to vLLM, 34 GB to everything else). The KV cache figure at
0.72 is recorded below once read from the startup log.

Nothing was lost: phase two appends to `nodes.jsonl` and skips what is already
merged, so the restart resumes where the stall began.
