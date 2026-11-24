#!/usr/bin/env python3
"""Stage 8 report: per-theme agreement between abstract-level extraction and
full-text reading, computed from the reading and comparison records.

    python3 search/stage8_report.py            # writes deep-dives/report.md
    python3 search/stage8_report.py --json     # prints the figures as JSON

Reads $SURVEY_STORE/deep-dives/{sample.json,reads/*.jsonl,compare/*.jsonl}.
A theme's percentage is printed only when its open-access pool reaches
sample.json's agreement_min_oa; below that the counts are given without one.
Nothing here is typed by hand: every number is a count over the records.
"""
import argparse
import json
import os
from collections import Counter
from pathlib import Path

STORE = Path(os.environ.get("SURVEY_STORE", os.path.expanduser("$SURVEY_STORE")))
DD = STORE / "deep-dives"
STRATA = ("seminal", "frontier", "typical")


def slug(theme: str) -> str:
    return theme.lower().replace(",", "").replace(" ", "-")


def load_jsonl(path: Path) -> list:
    if not path.exists():
        return []
    return [json.loads(l) for l in path.open(encoding="utf-8") if l.strip()]


def direction(c: dict) -> str | None:
    """A comparison's direction. The protocol names a `direction` field; a
    record that carries `overclaimed` / `undersold` booleans instead says the
    same thing and is read the same way."""
    if c.get("agrees"):
        return None
    if c.get("direction") in ("overclaimed", "undersold"):
        return c["direction"]
    if c.get("overclaimed"):
        return "overclaimed"
    if c.get("undersold"):
        return "undersold"
    return None


def figures() -> dict:
    sample = json.load((DD / "sample.json").open())
    floor = sample["agreement_min_oa"]
    out = {"agreement_min_oa": floor, "themes": {}, "totals": {}}
    tot = Counter()
    for theme, t in sample["themes"].items():
        sampled = {w["id"]: st for st in STRATA for w in t["selected"].get(st, [])}
        reads = {r["id"]: r for r in load_jsonl(DD / "reads" / f"{slug(theme)}.jsonl")}
        comps = {c["id"]: c for c in load_jsonl(DD / "compare" / f"{slug(theme)}.jsonl")}
        # Only a sampled work with both records counts; a read without a
        # comparison, or a comparison of an unsampled id, is reported as such.
        both = [i for i in sampled if i in reads and i in comps]
        agree = sum(1 for i in both if comps[i]["agrees"])
        direction_c = Counter(direction(comps[i]) for i in both if not comps[i]["agrees"])
        severity = Counter(comps[i].get("severity") for i in both if not comps[i]["agrees"])
        by_stratum = {st: {"n": sum(1 for i in both if sampled[i] == st),
                           "agree": sum(1 for i in both if sampled[i] == st and comps[i]["agrees"])}
                      for st in STRATA}
        rec = {"n_works": t["n_works"], "oa_pool": t["oa_pool"],
               "eligible": t["oa_pool"] >= floor,
               "sampled": len(sampled), "read": len(reads), "compared": len(both),
               "agree": agree, "disagree": len(both) - agree,
               "overclaimed": direction_c.get("overclaimed", 0),
               "undersold": direction_c.get("undersold", 0),
               "undirected": direction_c.get(None, 0),
               "material": severity.get("material", 0), "minor": severity.get("minor", 0),
               "short": sum(1 for i in both if reads[i].get("short")),
               "by_stratum": by_stratum,
               "unread": sorted(set(sampled) - set(reads)),
               "stray_compare": sorted(set(comps) - set(sampled))}
        rec["agreement"] = round(agree / len(both), 3) if rec["eligible"] and both else None
        out["themes"][theme] = rec
        for k in ("sampled", "read", "compared", "agree", "disagree", "overclaimed",
                  "undersold", "material", "minor", "short"):
            tot[k] += rec[k]
        tot["eligible_themes"] += rec["eligible"]
    out["totals"] = dict(tot)
    elig = [r for r in out["themes"].values() if r["eligible"] and r["compared"]]
    out["totals"]["pooled_agreement_eligible"] = (
        round(sum(r["agree"] for r in elig) / sum(r["compared"] for r in elig), 3) if elig else None)
    return out


def render(f: dict) -> str:
    t = f["totals"]
    pooled = t["pooled_agreement_eligible"]
    pooled_s = "—" if pooled is None else f"{pooled:.0%}"
    lines = ["# Stage 8 — abstract-level extraction against the full text", "",
             f"Works sampled {t['sampled']}, read {t['read']}, compared {t['compared']}. "
             f"Agree {t['agree']}, disagree {t['disagree']} "
             f"(overclaimed {t['overclaimed']}, undersold {t['undersold']}; "
             f"material {t['material']}, minor {t['minor']}). "
             f"Short papers among the compared: {t['short']}.", "",
             f"A percentage is given only for a theme whose open-access pool holds at "
             f"least {f['agreement_min_oa']} works ({t['eligible_themes']} themes). "
             f"Pooled agreement over those themes: {pooled_s}.", "",
             "## Themes with a reported figure", "",
             "| Theme | OA pool | N compared | Agree | Overclaimed | Undersold | Material | Agreement |",
             "|---|---|---|---|---|---|---|---|"]
    for th, r in sorted(f["themes"].items(), key=lambda kv: -kv[1]["oa_pool"]):
        if r["eligible"]:
            pct = "—" if r["agreement"] is None else f"{r['agreement']:.0%}"
            lines.append(f"| {th} | {r['oa_pool']} | {r['compared']} | {r['agree']} | "
                         f"{r['overclaimed']} | {r['undersold']} | {r['material']} | {pct} |")
    lines += ["", "## Themes below the floor — counts only, no percentage", "",
              "| Theme | Works | OA pool | N compared | Agree | Overclaimed | Undersold |",
              "|---|---|---|---|---|---|---|"]
    for th, r in sorted(f["themes"].items(), key=lambda kv: -kv[1]["oa_pool"]):
        if not r["eligible"]:
            lines.append(f"| {th} | {r['n_works']} | {r['oa_pool']} | {r['compared']} | "
                         f"{r['agree']} | {r['overclaimed']} | {r['undersold']} |")
    gaps = [(th, r) for th, r in f["themes"].items() if r["unread"] or r["stray_compare"]]
    if gaps:
        lines += ["", "## Records missing or stray", ""]
        for th, r in gaps:
            if r["unread"]:
                lines.append(f"- {th}: sampled but not read — {', '.join(r['unread'])}")
            if r["stray_compare"]:
                lines.append(f"- {th}: compared but not sampled — {', '.join(r['stray_compare'])}")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true", help="print the figures as JSON")
    args = parser.parse_args()

    f = figures()
    if args.json:
        print(json.dumps(f, indent=1))
    else:
        report = render(f)
        (DD / "report.md").write_text(report, encoding="utf-8")
        print(report)


if __name__ == "__main__":
    main()
