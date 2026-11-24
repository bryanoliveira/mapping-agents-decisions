#!/usr/bin/env python3
"""Derive a safe request concurrency from the served model's KV cache budget.

vLLM reserves `max_tokens` of KV cache per sequence when it schedules, so the
number of requests that can actually run at once is a property of the server,
not a number to carry over from another stage. Sending more than fits does not
add throughput: the extra requests queue, or they are admitted and preempted,
and per-request latency stretches until batches time out.

    python3 search/kv_budget.py 12000        # for a stage using max_tokens=12000

The capacity is read from the engine's own startup line, "GPU KV cache size:
N tokens", in the vLLM container log. It is the only place the server states
the figure. /metrics exposes num_gpu_blocks and block_size, but for a hybrid
model (Qwen3.8 mixes attention and Mamba layers) the blocks are split across
several KV-cache groups, so blocks x block_size overstates the real capacity by
that group count -- about 4x here, 1,246,560 against a true 311,248. Deriving
from the product gave a concurrency the server could not honour.

The metrics product is kept only as a fallback, and is labelled an upper bound
when used. The live queue figures still come from /metrics.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
import urllib.request

BASE = os.environ.get("SCREEN_BASE", "$LLM_ENDPOINT")
# The engine states its KV capacity once, in its startup log. Reading that log
# needs shell access to the serving host: set SCREEN_LOG_HOST to an ssh target
# and SCREEN_CONTAINER to the vLLM container name. With SCREEN_LOG_HOST unset
# the script uses the /metrics fallback below and labels the figure an upper
# bound. Neither is on the reproduction path; the concurrencies that were used
# and measured are recorded in evidence/concurrency-calibration.md.
LOG_HOST = os.environ.get("SCREEN_LOG_HOST", "")
CONTAINER = os.environ.get("SCREEN_CONTAINER", "vllm-qwen")

# Fraction of KV capacity to reserve for in-flight sequences. Below 1.0 because
# a sequence also holds its prompt, the scheduler needs headroom to admit new
# work, and running at the edge is what produces preemptions.
SAFETY = 0.6


def metric(text: str, name: str) -> float | None:
    m = re.search(rf'^{re.escape(name)}\{{[^}}]*\}}\s+(\S+)', text, re.M)
    return float(m.group(1)) if m else None


def label(text: str, key: str) -> float | None:
    m = re.search(rf'{re.escape(key)}="(\d+)"', text)
    return float(m.group(1)) if m else None


def capacity_from_log() -> int | None:
    """The engine's own statement of its KV cache, in tokens."""
    if not LOG_HOST:
        return None
    try:
        out = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10", LOG_HOST,
             f"docker logs {CONTAINER} 2>&1 | grep 'GPU KV cache size' | tail -1"],
            capture_output=True, text=True, timeout=40).stdout
    except (subprocess.TimeoutExpired, OSError):
        return None
    m = re.search(r"GPU KV cache size:\s*([\d,]+)\s*tokens", out)
    return int(m.group(1).replace(",", "")) if m else None


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    max_tokens = int(sys.argv[1])

    text = urllib.request.urlopen(f"{BASE}/metrics", timeout=30).read().decode()
    max_seqs = label(text, "max_num_seqs")

    capacity = capacity_from_log()
    source = f"engine log on {LOG_HOST}/{CONTAINER}"
    if capacity is None:
        blocks, block_size = label(text, "num_gpu_blocks"), label(text, "block_size")
        if not blocks or not block_size:
            sys.exit(f"could not read the KV cache size from the engine log "
                     f"(SCREEN_LOG_HOST/SCREEN_CONTAINER), and {BASE}/metrics does "
                     f"not report num_gpu_blocks and block_size")
        capacity = int(blocks * block_size)
        source = (f"UPPER BOUND: {blocks:,.0f} blocks x {block_size:,.0f} from "
                  f"/metrics; overstates a hybrid model by its KV-group count")

    conc = max(int(SAFETY * capacity / max_tokens), 1)
    if max_seqs and conc > max_seqs:
        conc = int(max_seqs)

    running = metric(text, "vllm:num_requests_running")
    waiting = metric(text, "vllm:num_requests_waiting")
    preempt = metric(text, "vllm:num_preemptions_total")

    print(f"KV capacity     {capacity:,} tokens   ({source})")
    print(f"stage max_tokens {max_tokens:,}")
    print(f"concurrency      {conc}   "
          f"(={SAFETY} x capacity / max_tokens, reserving "
          f"{conc * max_tokens:,} tokens"
          + (f"; server cap --max-num-seqs {max_seqs:.0f}" if max_seqs else "")
          + ")")
    print(f"server now       running {running:.0f}, waiting {waiting:.0f}, "
          f"preemptions {preempt:.0f}")
    if waiting and waiting > 0:
        print("  note: requests are already queueing; another stage is running.")


if __name__ == "__main__":
    main()
