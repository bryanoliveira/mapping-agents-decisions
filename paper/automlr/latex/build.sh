#!/usr/bin/env bash
# build.sh -- regenerate every generated file from the store, then build main.pdf.
#   ./build.sh            full build; prints the page count and any ?? / undefined warnings
#   ./build.sh --check    regenerate nothing; fail if any generated file is stale
set -euo pipefail
cd "$(dirname "$0")"

if [[ "${1:-}" == "--check" ]]; then
  python3 make_macros.py --check
  python3 make_figs.py --check
  python3 make_bib.py --check
  python3 make_facets.py --check
  python3 check_narrative.py             # the pipeline is described in method order, in the sources and the PDF text
  exit 0
fi

python3 make_macros.py
python3 make_figs.py
python3 make_facets.py
python3 make_bib.py || true          # unresolved works are reported, and fail verify_paper.py
cp -f ../../../latex/neurips_2026.sty .   # the shared style; copies under versions/ are gitignored

pdflatex -interaction=nonstopmode -halt-on-error main.tex > build.log 2>&1 || { tail -40 build.log; exit 1; }
bibtex main >> build.log 2>&1 || true
pdflatex -interaction=nonstopmode -halt-on-error main.tex >> build.log 2>&1 || { tail -40 build.log; exit 1; }
pdflatex -interaction=nonstopmode -halt-on-error main.tex >> build.log 2>&1 || { tail -40 build.log; exit 1; }

pages=$(pdfinfo main.pdf | awk '/^Pages:/ {print $2}')
echo "main.pdf: ${pages} pages"
grep -n "Warning--\|undefined\|multiply defined\|Overfull" build.log | grep -v "^.*natbib.*" | head -20 || true
if pdftotext main.pdf - | grep -q "??"; then echo "WARNING: '??' in the PDF text (unresolved reference)"; fi
python3 check_parts.py main.pdf || true   # AutoMLR: 4 + 4 + 1 pages, measured per part; verify_paper.py fails on OVER
python3 check_narrative.py || true        # the pipeline is described in method order; build.sh --check fails on a hit
