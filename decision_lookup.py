#!/usr/bin/env python3
"""Show a complete decision record or one supporting work from a release."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path


def load_jsonl(root: Path, relative: Path) -> list[dict]:
    path = root / relative
    if not path.exists():
        raise SystemExit(f"missing required package file: {relative.as_posix()}")
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def load_package(root: Path) -> tuple[dict[str, dict], dict[tuple[str, str], dict], dict[str, dict]]:
    decisions_path = root / "evidence" / "decisions.json"
    if not decisions_path.exists():
        raise SystemExit("missing required package file: evidence/decisions.json")
    decisions_data = json.loads(decisions_path.read_text(encoding="utf-8"))
    decisions = {row["id"]: row for row in decisions_data["decisions"]}
    nodes = {
        (row["theme"], row["decision"]): row
        for row in load_jsonl(root, Path("data/synthesis-nodes5/nodes.jsonl"))
    }
    works = {
        row["id"]: row for row in load_jsonl(root, Path("data/broad-manifest.jsonl"))
    }
    return decisions, nodes, works


def print_work(work_id: str, work: dict, prefix: str = "") -> None:
    title = work.get("title") or "[title unavailable]"
    print(f"{prefix}{work_id} — {title}")
    details = []
    if work.get("publication_date"):
        details.append(str(work["publication_date"]))
    if work.get("doi"):
        doi = str(work["doi"])
        details.append(doi if doi.startswith(("http://", "https://")) else f"doi:{doi}")
    if work.get("source"):
        details.append(f"source:{work['source']}")
    if details:
        print(f"{prefix}  {' | '.join(details)}")


def show_decision(decision_id: str, decisions: dict[str, dict],
                  nodes: dict[tuple[str, str], dict], works: dict[str, dict]) -> None:
    summary = decisions.get(decision_id)
    if summary is None:
        raise SystemExit(f"unknown decision id: {decision_id}")
    key = (summary["theme"], summary["decision"])
    node = nodes.get(key)
    if node is None:
        raise SystemExit(f"complete node record not found for {decision_id}")

    options = node["fields"]["option"]
    print(f"{decision_id}: {summary['decision']}")
    print(f"Theme: {summary['theme']}")
    print(f"Subtheme: {summary['subtheme']}")
    print(f"Status: {summary['status']}")
    print(f"Decision-level works: {summary['n_works']}")
    print(f"Complete option rows: {len(options)}")
    print()

    for index, option in enumerate(options, start=1):
        work_ids = option["work_ids"]
        print(f"Option row {index}: {option['text']}")
        print(f"Supporting works: {len(work_ids)}")
        for work_id in work_ids:
            work = works.get(work_id)
            if work is None:
                raise SystemExit(f"metadata not found for supporting work {work_id}")
            print_work(work_id, work, prefix="  ")
        print()


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Show complete option rows for a D id, or metadata for a W id.")
    parser.add_argument("identifier", help="a decision id such as D-0501 or a work id such as W4401043616")
    args = parser.parse_args()

    root = Path(__file__).resolve().parent
    decisions, nodes, works = load_package(root)
    identifier = args.identifier.upper()
    if re.fullmatch(r"D-\d{4}", identifier):
        show_decision(identifier, decisions, nodes, works)
        return 0
    if re.fullmatch(r"W\d+", identifier):
        work = works.get(identifier)
        if work is None:
            raise SystemExit(f"unknown work id: {identifier}")
        print_work(identifier, work)
        return 0
    raise SystemExit("identifier must be a D-#### decision id or a W########## work id")


if __name__ == "__main__":
    raise SystemExit(main())
