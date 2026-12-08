"""Summarize a finished sweep run directory into scores.json and summary.md.

Run `python -m review_tools.report RUN_DIR DATA.md [--transcripts DIR]`.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys

from review_tools.cost import run_usage
from review_tools.dataset import Dataset, parse_dataset
from review_tools.score import load_matches, score

NUMERIC = ("input", "cache_creation", "cache_read", "output", "requests")
COLUMNS = [
    "key",
    "recall",
    "missed 5s",
    "zero hits",
    "over",
    "under",
    "sol. quality",
    "imp. MAE",
    "findings",
    "output tok",
    "input tok",
    "config ok",
]


def key_usage(key: str, usage_by_label: dict[str, dict]) -> dict:
    prefix = f"review:{key}-"
    parts = [u for label, u in usage_by_label.items() if label.startswith(prefix)]
    if not parts:
        return {}
    total = {name: sum(u[name] for u in parts) for name in NUMERIC}
    total["models"] = sorted({m for u in parts for m in u["models"]})
    total["efforts"] = sorted({e for u in parts for e in u["efforts"]})
    return total


def config_ok(key: str, usage: dict) -> str:
    if not usage or not usage["models"] or not usage["efforts"]:
        return "?"
    model, effort = key.split("-")[:2]
    ok = all(model in m for m in usage["models"]) and all(
        e == effort for e in usage["efforts"]
    )
    return "yes" if ok else "no"


def build_report(
    run_dir, dataset: Dataset, usage_by_label: dict[str, dict]
) -> dict[str, dict]:
    report = {}
    for path in sorted(pathlib.Path(run_dir).glob("*.matches.json")):
        key = path.name.removesuffix(".matches.json")
        report[key] = {
            "scores": score(dataset, load_matches(path)),
            "usage": key_usage(key, usage_by_label),
        }
    return report


def _fmt(value) -> str:
    if value is None:
        return "—"
    if isinstance(value, float):
        return f"{value:.2f}"
    return str(value)


def summary_table(report: dict[str, dict]) -> str:
    lines = [
        "| " + " | ".join(COLUMNS) + " |",
        "|" + "|".join("---" for _ in COLUMNS) + "|",
    ]
    for key, entry in sorted(report.items()):
        s, u = entry["scores"], entry["usage"]
        zero = s["zero_violations"]
        cells = [
            key,
            s["weighted_recall"]["value"],
            len(s["missed_must_catch"]),
            len(zero["concerns"]) + len(zero["solutions"]),
            len(s["over_action"]),
            len(s["under_action"]),
            s["solution_quality"]["mean"],
            s["calibration"]["importance"]["mae"],
            s["n_findings"],
            u.get("output"),
            u and u["input"] + u["cache_creation"] + u["cache_read"] or None,
            config_ok(key, u),
        ]
        lines.append("| " + " | ".join(_fmt(c) for c in cells) + " |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("run_dir")
    parser.add_argument("data", help="evaluation data file (markdown)")
    parser.add_argument("--transcripts", help="workflow transcript directory")
    args = parser.parse_args(argv)
    try:
        with open(args.data, encoding="utf-8") as fh:
            dataset = parse_dataset(fh.read())
        usage = run_usage(args.transcripts) if args.transcripts else {}
        report = build_report(args.run_dir, dataset, usage)
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    run_dir = pathlib.Path(args.run_dir)
    (run_dir / "scores.json").write_text(json.dumps(report, indent=2) + "\n")
    (run_dir / "summary.md").write_text(summary_table(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
