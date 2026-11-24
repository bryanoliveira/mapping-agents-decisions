#!/usr/bin/env python3
"""Measure each AutoMLR part against its own page limit, from PDF geometry.

AutoMLR gives Part 1 four pages, Part 2 four and Part 3 one, and the limits do
not trade against each other. Character-count proxies misplace a heading on any
page carrying a figure, because a figure occupies height without contributing
characters, so this reads real word coordinates from `pdftotext -bbox` instead.

Part 1 includes the title, abstract, and floats on physical pages 1–4.
Later parts use fractional pages from their heading to the next part.
Blank space after a part's final page does not count as content.

    python3 check_parts.py [pdf]        (default: main.pdf, beside this script)

Exits nonzero if any part is over its limit. The heading strings below are the
venue template's own (`neurips_2026.tex` in the template archive), including
their capitalization, because the match is on the PDF text.
"""

from __future__ import annotations

import re
import subprocess
import sys

# Heading text -> page limit. Appendices and references sit after the counted
# body and are unlimited, so the first heading after Part 3 only marks where
# Part 3 stops. The bibliography is printed before the appendix, so that
# boundary is "References", not the appendix's first section.
PARTS = [
    ("Autonomous research result", 4),
    ("System Design and Meta-Analysis", 4),
    ("Broader Impact", 1),
    ("References", None),
]
# NeurIPS does not count acknowledgments toward the page limit; when the
# camera-ready carries them, Part 3 ends at their heading, not at References.
ACK = "Acknowledgments and Disclosure of Funding"

# This comparison table belongs inside Part 1's four-page allowance, even if
# LaTeX moves it beyond the Part 2 heading.
PART1_FLOATS = ("Table 1:",)

WORD = re.compile(
    r'<word xMin="[\d.]+" yMin="([\d.]+)" xMax="[\d.]+" yMax="([\d.]+)">([^<]*)</word>'
)

# The usable column, not the paper. Dividing by the full 792pt page height would
# understate usage, because the margins and the page-number line carry no body
# text. Measured from the compiled PDF: body runs 72pt to 720pt.
TEXT_TOP = 72.0
TEXT_BOTTOM = 720.0
BLOCK = TEXT_BOTTOM - TEXT_TOP


def heading_positions(pdf):
    xml = subprocess.run(
        ["pdftotext", "-bbox", pdf, "-"], capture_output=True, text=True, check=True
    ).stdout
    pages = re.findall(r'<page width="[\d.]+" height="([\d.]+)">(.*?)</page>', xml, re.S)

    found = {}
    body_lines = {}
    for page_no, (height, body) in enumerate(pages, start=1):
        words = [(float(y), float(bottom), text) for y, bottom, text in WORD.findall(body)]
        # Ignore page numbers and running headers outside the body block.
        body_lines[page_no] = [(y, bottom) for y, bottom, _ in words
                              if TEXT_TOP <= y <= TEXT_BOTTOM]
        for title in [t for t, _ in PARTS] + list(PART1_FLOATS) + [ACK]:
            if title in found:
                continue
            tokens = title.split()
            for i, (y, _, _) in enumerate(words):
                span = words[i:i + len(tokens)]
                if ([text for _, _, text in span] == tokens
                        and all(abs(wy - y) < 2 for wy, _, _ in span)):
                    found[title] = (page_no, y, float(height))
                    break
    return found, body_lines, len(pages)


def main():
    pdf = sys.argv[1] if len(sys.argv) > 1 else "main.pdf"
    found, body_lines, n_pages = heading_positions(pdf)
    if ACK in found:
        found["References"] = found[ACK]

    print(f"{pdf}: {n_pages} pages")
    missing = [title for title, _ in PARTS if title not in found]
    if missing:
        print("FAIL: missing part headings: " + ", ".join(missing))
        return 1
    positions = [found[title][:2] for title, _ in PARTS]
    if positions != sorted(positions) or len(set(positions)) != len(positions):
        print("FAIL: part headings are out of order")
        return 1

    failed = False
    for i, (title, limit) in enumerate(PARTS[:-1]):
        page, y, _ = found[title]
        if i == 0:
            page, y = 1, TEXT_TOP  # Front matter belongs to Part 1.
        npage, ny, _ = found[PARTS[i + 1][0]]
        # A heading starts a fresh page only if no body text precedes it.
        # Its y coordinate alone cannot distinguish a top float from a margin.
        preceding = [bottom for top, bottom in body_lines[npage] if bottom <= ny]
        if npage > page and not preceding:
            epage = npage - 1
            ey = max((bottom for _, bottom in body_lines[epage]), default=TEXT_BOTTOM)
        else:
            epage, ey = npage, ny
        # A last line's descenders reach a few points below the nominal text
        # bottom; a part that exactly fills its final page is a full page.
        ey = min(ey, TEXT_BOTTOM)
        used = (epage - page) + (ey - y) / BLOCK
        over = used > limit + 1e-9 or (i == 0 and epage > limit)
        flag = "OVER" if over else "ok"
        failed |= over
        print(f"  {title:34} {used:5.2f} pp / {limit} pp"
              f"   (p{page} y{y:.0f} -> p{epage} y{ey:.0f})  {flag}")

    for caption in PART1_FLOATS:
        if caption not in found:
            print(f"FAIL: required Part 1 float not found: {caption}")
            failed = True
        elif found[caption][0] > PARTS[0][1]:
            print(f"  {caption} on physical page {found[caption][0]}; must be on pages 1–4  OVER")
            failed = True

    if failed:
        print("\nFAIL: a part exceeds its non-reallocatable limit")
    else:
        print("\nPASS: every part within its limit")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
