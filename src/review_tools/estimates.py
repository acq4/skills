"""Eval helpers for the effort estimator: render dataset concerns as review findings and score estimates.

Run `python -m review_tools.estimates findings DATA.md` or `... score DATA.md ESTIMATES.json`.
"""

from __future__ import annotations

import argparse
import json
import sys

from review_tools.dataset import Dataset, parse_dataset
from review_tools.score import _calibration


def findings_from_dataset(dataset: Dataset) -> str:
    entries = []
    for c in dataset.concerns:
        where = ", ".join(f"[{link.label}]({link.url})" for link in c.where)
        lines = [f"### F{c.id}. {c.title}", "", f"- **Where:** {where}"]
        lines.append(f"- **Problem:** {c.problem}")
        if c.solutions:
            lines.append("- **Solutions:**")
            lines += [f"  - **F{s.id}** {s.summary}" for s in c.solutions]
        else:
            lines.append("- **Solutions:** none proposed.")
        entries.append("\n".join(lines))
    return "\n\n".join(entries) + "\n"


def _id_number(finding_id: str) -> str:
    return finding_id.removeprefix("F")


def score_estimates(dataset: Dataset, estimates: dict) -> dict:
    concerns = {str(c.id): c for c in dataset.concerns}
    difficulty_pairs, effort_pairs = [], []
    for f in estimates["findings"]:
        key = _id_number(f["id"])
        if key not in concerns:
            raise ValueError(f"estimate for unknown finding {f['id']}")
        concern = concerns[key]
        if f.get("difficulty") is not None and concern.difficulty.is_rated:
            difficulty_pairs.append([f["difficulty"], concern.difficulty.score])
        by_id = {s.id: s for s in concern.solutions}
        for s in f.get("solutions", []):
            solution = by_id.get(_id_number(s["id"]))
            if solution is None:
                raise ValueError(f"estimate for unknown solution {s['id']}")
            actual = concern.effort_of(solution)
            if s.get("effort") is not None and actual.is_rated:
                effort_pairs.append([s["effort"], actual.score])
    return {
        "difficulty": _calibration(difficulty_pairs),
        "effort": _calibration(effort_pairs),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("findings").add_argument("data")
    score_parser = sub.add_parser("score")
    score_parser.add_argument("data")
    score_parser.add_argument("estimates")
    args = parser.parse_args(argv)
    try:
        with open(args.data, encoding="utf-8") as fh:
            dataset = parse_dataset(fh.read())
        if args.command == "findings":
            sys.stdout.write(findings_from_dataset(dataset))
            return 0
        with open(args.estimates, encoding="utf-8") as fh:
            estimates = json.load(fh)
        json.dump(score_estimates(dataset, estimates), sys.stdout, indent=2)
        print()
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
