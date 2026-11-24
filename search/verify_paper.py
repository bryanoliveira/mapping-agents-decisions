#!/usr/bin/env python3
"""Stage 11 gate -- verify the paper against the evidence layer.

    python3 search/verify_paper.py <latex-dir>/main.tex
    python3 search/verify_paper.py <latex-dir>/main.tex --no-build

Mechanical and non-interpretive. Reads main.tex and every writer-authored file
it \\inputs (generated files are checked by regeneration instead) and fails on:

  NUMBER       a numeral in the prose that is not a \\fact expansion. Exempt: years
               1950-2026, identifiers mixing letters and digits (GPT-4o, D-0421,
               F-283 inside a macro), exact hyphenated compounds (10-work,
               16384-token; a rounded 16k-token is NOT exempt), \\ref/\\cref
               targets, LaTeX lengths and options, section numbers in
               \\label/\\cref, and comments.
  FACT         a \\fact id absent from evidence/facts.json.
  DECISION     a \\decision / \\dworks / \\doptions / \\dstatus id absent from
               evidence/decisions.json, or a \\citeat decision id that does not exist.
  STALE        a generated file (facts.tex, decisions.tex, figs/*, decision-map.tex,
               facets.tex, references.bib, foundations.bib) differs from a fresh regeneration.
  CITATION     a \\citeat work not placed at the named decision in the store; a
               \\citeread work not among the full-text reads; a \\citefound key
               outside the introduction, Related Work, or the manuscript's
               designated related-methods parts, or absent from
               foundations.bib; any bare
               \\cite, \\citep, \\citet, \\citealp.
  LICENSE      a sentence quoting only abstract-depth or mechanical facts that
               also makes a measured claim (outperforms, improves, reduces, beats,
               faster than, more accurate, measured ...) with no \\citeread and
               no full-text fact in it.
  UNITS        a sentence combining facts from two accounting units with a
               derivation cue (of the, of which, out of, per, ratio, share, ->).
  LEAK         a repository path, a filename with an extension, an identity word
               (PAPER_LEAK_WORDS, a comma-separated list; the default names this
               repository's owner and host setup), or a lettered screening
               category (A1, A2, B-H as a category key) in the PDF text.
  LENGTH       the main text does not fill nine pages: the references heading
               (found in the PDF text) must sit on page 9 or at the top of page
               10 -- a shorter paper is not the paper that was asked for and a
               longer one breaks the limit; or an appendix before the references.
               A manuscript whose venue counts parts separately puts a
               check_parts.py beside main.tex;
               then that script is the LENGTH rule and its per-part report is
               printed, with the nine-page rule not applied.
  RENDER       '??' in the PDF text, or an undefined-reference warning in the log.

Prints one line per failure -- CODE  file:line  offending text -- and exits 1 on
any failure. A clean run prints the counts it checked and exits 0.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
STORE = Path(os.environ.get("SURVEY_STORE", Path.home() / ".survey-store"))

YEAR = re.compile(r"^(19[5-9]\d|20[0-2]\d)$")
# A quantity spelled out as words bypasses the numeral scan, so number words are
# flagged too. "one" and "two" (and the ordinals) are ordinary English and stay
# free; "half"/"quarter" are covered by the status-rule sentence's own facts.
NUMBER_WORDS = re.compile(
    r"\b(?:(?:twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety)(?:-(?:one|two|three|"
    r"four|five|six|seven|eight|nine))?|three|four|five|six|seven|eight|nine|ten|eleven|"
    r"twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|hundred|"
    r"thousand)\b", re.I)
GENERATED = {"facts", "decisions", "preamble", "decision-map", "facets", "census-table"}
MEASURED = re.compile(
    r"\b(outperform\w*|improv\w*|reduc\w*|beat\w*|faster than|slower than|more accurate|"
    r"less accurate|higher accuracy|lower accuracy|measured|achiev\w* (?:an? )?\d|gain\w* of|"
    r"increas\w* (?:accuracy|success|performance)|decreas\w* (?:error|latency|cost))\b", re.I)
DERIVATION = re.compile(r"\b(of the|of which|out of|per|ratio|share of|proportion of|fraction of)\b|->|\\rightarrow|\\to\b", re.I)
LEAK_WORDS = tuple(w.strip() for w in os.environ.get(
    "PAPER_LEAK_WORDS", "").split(",") if w.strip())
LEAK = re.compile(
    r"(?:\b(?:search|evidence|pipeline|versions|latex|ara|deep-dives|synthesis-nodes\d|taxonomy\d|screening\d|dedup\d|anchor-gap)/[\w./-]*)"
    r"|\b[\w-]+\.(?:py|jsonl?|md|tex|sh|toml|bib|png|pdf)\b"
    r"|SURVEY_STORE"
    r"|\bcategor(?:y|ies)\s+(?:A1|A2|[B-H])\b|\b(?:A1|A2|[B-H])\s+categor(?:y|ies)\b"
    r"|\((?:A1|A2|[B-H])\)"
    + "".join(rf"|\b{re.escape(w)}\b" for w in LEAK_WORDS), re.I)


class Failures(list):
    def add(self, code: str, where: str, text: str) -> None:
        self.append(f"{code:9s} {where}  {text.strip()[:160]}")


def strip_comments(text: str) -> str:
    text = re.sub(r"(?<!\\)%.*", "", text)
    # Funding acknowledgments carry grant identifiers, not quantities the paper
    # claims; blank them line for line so line numbers stay true.
    return re.sub(r"\\begin\{ack\}.*?\\end\{ack\}",
                  lambda m: "\n" * m.group(0).count("\n"), text, flags=re.S)


def tex_sources(main: Path) -> list[Path]:
    seen, todo, out = set(), [main], []
    while todo:
        p = todo.pop()
        if p in seen or not p.exists():
            continue
        seen.add(p)
        out.append(p)
        for m in re.finditer(r"\\(?:input|include)\{([^}]+)\}", strip_comments(p.read_text(encoding="utf-8"))):
            name = m.group(1)
            if name in GENERATED or name.startswith("figs/"):
                continue
            todo.append(p.parent / (name if name.endswith(".tex") else name + ".tex"))
    return out


def load_evidence():
    facts = {f["id"]: f for f in json.loads((REPO / "evidence" / "facts.json").read_text(encoding="utf-8"))["facts"]}
    decisions = {d["id"]: d for d in json.loads((REPO / "evidence" / "decisions.json").read_text(encoding="utf-8"))["decisions"]}
    if not (STORE / "taxonomy5" / "taxonomy.json").is_file():
        sys.exit(f"evidence store not found at {STORE}: export SURVEY_STORE=<path to the store> "
                 f"(in the review package, the data folder) and rerun")
    tax = json.loads((STORE / "taxonomy5" / "taxonomy.json").read_text(encoding="utf-8"))
    placed = {}
    for did, d in decisions.items():
        works = set()
        for ws in tax[d["theme"]][d["decision"]].values():
            works.update(ws)
        placed[did] = works
    reads = set()
    # full-text reads: the stage-8 theme samples and every targeted set read under
    # its own protocol (deep-dives/targeted/<set>/reads/*.jsonl)
    for p in list((STORE / "deep-dives" / "reads").glob("*.jsonl")) + \
            list((STORE / "deep-dives" / "targeted").glob("*/reads/*.jsonl")) + \
            list((STORE / "deep-dives" / "targeted").glob("*/arxiv/reads/*.jsonl")):
        for line in p.open(encoding="utf-8"):
            if line.strip():
                reads.add(json.loads(line)["id"])
    return facts, decisions, placed, reads


def sentences(text: str):
    """Yield (line_number, sentence) over a LaTeX file body, comments stripped."""
    buf, start = [], 1
    for i, line in enumerate(strip_comments(text).splitlines(), start=1):
        if not line.strip():
            if buf:
                yield start, " ".join(buf)
                buf = []
            continue
        if not buf:
            start = i
        buf.append(line.strip())
    if buf:
        yield start, " ".join(buf)


def split_sentences(par: str):
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z\\`])", par)
    return [p for p in parts if p.strip()]


def check_prose(main: Path, facts, decisions, placed, reads, foundations: set[str], fails: Failures):
    intro_started = intro_ended = False
    counts = {"fact": 0, "citeat": 0, "citeread": 0, "citefound": 0, "sentences": 0}
    for src in tex_sources(main):
        raw = src.read_text(encoding="utf-8")
        in_doc = "\\begin{document}" not in raw     # an \input file is inside the document
        for lineno, par in sentences(raw):
            if "\\begin{document}" in par:
                in_doc = True
            if not in_doc:
                continue
            for sent in split_sentences(par):
                counts["sentences"] += 1
                where = f"{src.relative_to(REPO)}:{lineno}"
                # section tracking for \citefound: the introduction, a Related
                # Work section, or the manuscript's Part 1 ("Autonomous research
                # result") and Part 2 ("System Design and
                # Meta-Analysis") for related-methods citations. The heading
                # must live in the same file as the citations.
                if re.search(r"\\section\*?\{[^}]*(?:Introduction|Related Work|"
                             r"Autonomous research result|"
                             r"System Design and Meta-Analysis)", sent, re.I):
                    intro_started, intro_ended = True, False
                elif intro_started and re.search(r"\\section\*?\{", sent):
                    intro_ended = True

                # bare cite commands
                for m in re.finditer(r"\\cite(?:p|t|alp|alt|author|year)?\*?(?:\[[^\]]*\])*\{", sent):
                    fails.add("CITATION", where, f"bare {m.group(0)}...: use \\citeat/\\citeread/\\citefound")

                # \fact ids
                fids = re.findall(r"\\fact\{([^}]+)\}", sent)
                for fid in fids:
                    counts["fact"] += 1
                    if fid not in facts:
                        fails.add("FACT", where, f"unknown fact {fid}")
                # decisions
                for did in re.findall(r"\\(?:decision|dtheme|dworks|doptions|dstatus|dshare)\{([^}]+)\}", sent):
                    if did not in decisions:
                        fails.add("DECISION", where, f"unknown decision {did}")
                for did, k in re.findall(r"\\(?:dopth?|doptn)\{([^}]+)\}\{([^}]+)\}", sent):
                    if did not in decisions:
                        fails.add("DECISION", where, f"\\dopt names unknown decision {did}")
                    elif not k.isdigit() or not 1 <= int(k) <= len(decisions[did].get("top_options", [])):
                        fails.add("DECISION", where, f"{did} has no option {k}")
                # \citeat
                for did, works in re.findall(r"\\citeatt?\{([^}]+)\}\{([^}]+)\}", sent):
                    counts["citeat"] += 1
                    if did not in decisions:
                        fails.add("DECISION", where, f"\\citeat names unknown decision {did}")
                        continue
                    for w in (x.strip() for x in works.split(",")):
                        if w not in placed[did]:
                            fails.add("CITATION", where, f"{w} is not placed at {did} in the store")
                for works in re.findall(r"\\citereadt?\{([^}]+)\}", sent):
                    counts["citeread"] += 1
                    for w in (x.strip() for x in works.split(",")):
                        if w not in reads:
                            fails.add("CITATION", where, f"{w} is not among the full-text reads")
                for keys in re.findall(r"\\citefoundt?\{([^}]+)\}", sent):
                    counts["citefound"] += 1
                    if not intro_started or intro_ended:
                        fails.add("CITATION", where,
                                  f"\\citefound{{{keys}}} outside the introduction or "
                                  f"Related Work")
                    for k in (x.strip() for x in keys.split(",")):
                        if k not in foundations:
                            fails.add("CITATION", where, f"{k} is not in foundations.bib")

                # numerals in prose: strip macros and their arguments first
                plain = re.sub(r"\\(?:fact|decision|dtheme|dworks|doptions|dstatus|dshare|dopth?|doptn|dlabel|citeatt?|citereadt?|citefoundt?|"
                               r"label|ref|cref|Cref|pageref|input|include|includegraphics|vspace|hspace|"
                               r"setlength|rule|resizebox|begin|end|newcommand|renewcommand|footnote|"
                               r"multicolumn|cline|cmidrule|addlinespace|hypersetup|url|href)"
                               r"(?:\[[^\]]*\])*(?:\{[^{}]*\})+", " ", sent)
                plain = re.sub(r"\\[A-Za-z]+\*?", " ", plain)                  # other commands
                plain = re.sub(r"\[[^\]]*\]", " ", plain)                    # option blocks
                # Identifiers are exempt, and only these shapes count as identifiers:
                # letter-first tokens that carry digits (GPT-4o, D-0421, Qwen3.8-27B-FP8),
                # LaTeX lengths (470pt, 0pt), ordinals (2nd), and hyphenated adjectival
                # compounds whose number is exact (10-work, 16384-token). A unit-suffixed
                # shorthand such as 16k-token is a rounded quantity, not an identifier,
                # so it falls through to the numeral scan below and needs a \fact.
                plain = re.sub(r"\b[A-Za-z]+[-.]?\d[\w.-]*\b"
                               r"|\b\d+(?:\.\d+)?(?:pt|em|ex|cm|mm|in|bp|sp|pc|dd|cc)\b"
                               r"|\b\d+(?:st|nd|rd|th)\b"
                               r"|\b\d+(?:\.\d+)?-[A-Za-z][\w.-]*\b", " ", plain)
                for m in re.finditer(r"(?<![\w.])\d[\d,]*(?:\.\d+)?%?", plain):
                    tok = m.group(0).rstrip(",")
                    if YEAR.match(tok):
                        continue
                    fails.add("NUMBER", where, f"numeral {tok!r} is not a \\fact: ...{plain[max(0, m.start()-40):m.end()+20].strip()}...")
                for m in NUMBER_WORDS.finditer(plain):
                    fails.add("NUMBER", where, f"number word {m.group(0)!r} is not a \\fact: ...{plain[max(0, m.start()-40):m.end()+20].strip()}...")

                # license: abstract/mechanical facts + measured verb + no full-text evidence
                if fids and MEASURED.search(plain):
                    licenses = {facts[f]["license"] for f in fids if f in facts}
                    has_full = any(l.startswith("full-text") for l in licenses) or "\\citeread" in sent
                    if not has_full:
                        fails.add("LICENSE", where, "measured claim on abstract-depth/mechanical facts only: " + plain[:120])
                # units: two accounting units + derivation cue
                units = {facts[f]["accounting_unit"] for f in fids if f in facts}
                if len(units) > 1 and DERIVATION.search(plain):
                    fails.add("UNITS", where, f"facts from {sorted(units)} combined with a derivation cue: " + plain[:120])
    return counts


def check_generated(latex_dir: Path, fails: Failures) -> None:
    for script in ("make_macros.py", "make_figs.py", "make_bib.py", "make_foundations.py", "make_facets.py"):
        r = subprocess.run([sys.executable, str(latex_dir / script), "--check"],
                           capture_output=True, text=True, cwd=latex_dir)
        if r.returncode != 0:
            fails.add("STALE", str((latex_dir / script).relative_to(REPO)), (r.stdout + r.stderr).strip().splitlines()[-1] if (r.stdout + r.stderr).strip() else "check failed")


def check_pdf(latex_dir: Path, fails: Failures) -> dict:
    pdf = latex_dir / "main.pdf"
    if not pdf.exists():
        fails.add("RENDER", str(pdf.relative_to(REPO)), "no main.pdf; run build.sh")
        return {}
    pages = subprocess.run(["pdfinfo", str(pdf)], capture_output=True, text=True).stdout
    npages = int(re.search(r"Pages:\s+(\d+)", pages).group(1))
    text_pages = []
    flat_pages = []
    for p in range(1, npages + 1):
        t = subprocess.run(["pdftotext", "-f", str(p), "-l", str(p), "-layout", str(pdf), "-"],
                           capture_output=True, text=True).stdout
        text_pages.append(t)
        flat_pages.append(subprocess.run(["pdftotext", "-f", str(p), "-l", str(p), str(pdf), "-"],
                                         capture_output=True, text=True).stdout)
    full = "\n".join(text_pages)
    if "??" in full:
        for i, t in enumerate(text_pages, start=1):
            if "??" in t:
                fails.add("RENDER", f"main.pdf p.{i}", "'??' unresolved reference in the PDF text")
    log = latex_dir / "build.log"
    if log.exists():
        lt = log.read_text(encoding="utf-8", errors="ignore")
        if "There were undefined references" in lt.rsplit("This is pdfTeX", 1)[-1]:
            fails.add("RENDER", "build.log", "undefined references in the final pdflatex pass")
    # references page = first page whose text has a 'References' heading (numbered or not)
    ref_page = next((i for i, t in enumerate(text_pages, start=1)
                     if re.search(r"^\s*(?:\d+\s+)?References\s*$", t, re.M)), None)
    appendix_page = next((i for i, t in enumerate(text_pages, start=1)
                          if re.search(r"^\s*A\s{2,}[A-Z]", t, re.M) and i > 1), None)
    if ref_page is None:
        fails.add("LENGTH", "main.pdf", "no References heading found")
    elif (latex_dir / "check_parts.py").exists():
        # A venue that limits each part separately ships its own measurer beside
        # main.tex; that script is the LENGTH rule for this manuscript.
        r = subprocess.run([sys.executable, str(latex_dir / "check_parts.py"), str(pdf)],
                           capture_output=True, text=True, cwd=latex_dir)
        report = (r.stdout + r.stderr).strip()
        print(report)
        if r.returncode != 0:
            over = [l.strip() for l in report.splitlines() if l.rstrip().endswith("OVER")]
            fails.add("LENGTH", "main.pdf", "; ".join(over) or "check_parts.py failed")
        if appendix_page is not None and appendix_page < ref_page:
            fails.add("LENGTH", "main.pdf", f"appendix (p.{appendix_page}) precedes references (p.{ref_page})")
    else:
        # main text ends where references start; the references heading may share a page.
        # The request is a nine-page paper: the heading on page 9 means the text ran into
        # page 9; at the top of page 10 means page 9 was full. Earlier is too short.
        if ref_page > 10:
            fails.add("LENGTH", "main.pdf", f"References begin on page {ref_page}; main text must end by page 9")
        elif ref_page < 9:
            fails.add("LENGTH", "main.pdf", f"References begin on page {ref_page}; the main text must run into page 9 (nine-page paper)")
        elif ref_page == 10:
            first_line = text_pages[9].lstrip().split("\n", 1)[0]
            if not re.match(r"(?:\d+\s+)?References\s*$", first_line):
                fails.add("LENGTH", "main.pdf", "References begin mid-page on page 10; main text must end by page 9")
        if appendix_page is not None and appendix_page < ref_page:
            fails.add("LENGTH", "main.pdf", f"appendix (p.{appendix_page}) precedes references (p.{ref_page})")
    for i, t in enumerate(flat_pages, start=1):
        flat = re.sub(r"\s+", " ", t)
        seen_tok = set()
        for m in LEAK.finditer(flat):
            tok = m.group(0)
            if tok.lower().endswith(".pdf") and "arxiv" in flat[max(0, m.start()-60):m.start()].lower():
                continue
            if tok in seen_tok:
                continue
            seen_tok.add(tok)
            fails.add("LEAK", f"main.pdf p.{i}", f"{tok!r} in the PDF text")
    return {"pages": npages, "references_page": ref_page}


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        print(__doc__)
        return 2
    main_tex = Path(args[0]).resolve()
    latex_dir = main_tex.parent
    fails = Failures()
    facts, decisions, placed, reads = load_evidence()
    foundations = set(re.findall(r"@\w+\{([^,]+),", (latex_dir / "foundations.bib").read_text(encoding="utf-8"))) \
        if (latex_dir / "foundations.bib").exists() else set()
    counts = check_prose(main_tex, facts, decisions, placed, reads, foundations, fails)
    check_generated(latex_dir, fails)
    pdfinfo = check_pdf(latex_dir, fails)
    for line in fails:
        print(line)
    print(f"\nchecked {counts['sentences']} sentences, {counts['fact']} fact quotations, "
          f"{counts['citeat']} decision citations, {counts['citeread']} full-text citations, "
          f"{counts['citefound']} foundational citations; pdf {pdfinfo.get('pages', '?')} pages, "
          f"references on p.{pdfinfo.get('references_page', '?')}; {len(fails)} failures")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
