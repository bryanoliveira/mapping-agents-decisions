#!/usr/bin/env python3
"""check_narrative.py -- the pipeline is described once, in method order.

    python3 check_narrative.py            # scan sections/*.tex, main.tex and main.pdf
    python3 check_narrative.py --no-pdf   # sources only

The method is one anchor query over OpenAlex, deduplication to distinct works,
screening, taxonomy induction, per-decision synthesis, sealed reading, the fact
table. The paper states that sequence and nothing about how the download was
batched or in which order the scripts happened to run. This gate fails on any
phrase that describes the download batches as a retrieval method, a second
retrieval channel, deduplication after screening, or a stage restarted on an
earlier tree. Prints one line per hit -- file:line  phrase -- and exits 1.
"""
from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent

PHRASES = [
    r"\bfacet(?:s|ed)?\b",
    r"\banchor[- ]gap\b",
    r"\btwo channels\b",
    r"\bsecond channel\b",
    r"\bboth channels\b",
    r"\bwhole-corpus\b",
    r"\bthen dropped\b",
    r"\bdeduplicat\w+ (?:then|after|following) (?:the )?screen",
    r"\bscreen\w+ (?:then|before) (?:the )?deduplicat",
    r"\bafter screening\b",
    r"\b(?:earlier|second|previous|first) pass\b",
    r"\bpre-?split\b",
    r"\bbroad manifest\b",
    r"\bmildly\b",   # R31: prominence is carried by where the finding sits, not by an adverb
]
PATTERN = re.compile("|".join(PHRASES), re.I)


def strip_comments(text: str) -> str:
    text = re.sub(r"(?<!\\)%.*", "", text)
    return re.sub(r"\\(?:input|include)\{[^}]*\}", " ", text)   # generated file names are not prose


def scan_sources() -> list[str]:
    hits = []
    for src in sorted(HERE.glob("sections/*.tex")) + [HERE / "main.tex"]:
        for i, line in enumerate(strip_comments(src.read_text(encoding="utf-8")).splitlines(), start=1):
            for m in PATTERN.finditer(line):
                hits.append(f"{src.relative_to(HERE)}:{i}  {m.group(0)!r}")
    return hits


def scan_pdf() -> list[str]:
    pdf = HERE / "main.pdf"
    if not pdf.exists():
        return [f"{pdf.name}: missing; run build.sh"]
    text = subprocess.run(["pdftotext", str(pdf), "-"], capture_output=True, text=True).stdout
    hits = []
    for i, line in enumerate(text.splitlines(), start=1):
        for m in PATTERN.finditer(line):
            hits.append(f"main.pdf text line {i}  {m.group(0)!r}: {line.strip()[:100]}")
    return hits


def main() -> int:
    hits = scan_sources()
    if "--no-pdf" not in sys.argv:
        hits += scan_pdf()
    for h in hits:
        print(h)
    if hits:
        print(f"check_narrative.py: {len(hits)} phrase(s) describe the pipeline by its batches or its run order")
        return 1
    print("check_narrative.py: the pipeline is described in method order (0 hits)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
