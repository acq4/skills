"""Score a graded review (matches JSON) against an evaluation data file's rated concerns.

Run `python -m review_tools.score DATA.md MATCHES.json` to print the scores as JSON.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict

from review_tools.dataset import Dataset, parse_dataset

ACTIONS = {"fix", "log_friction", "ignore", "ask_human", None}
ACTED = {"fix", "log_friction", "ask_human"}
CREDITS = {1, 0.5}


def load_matches(path) -> dict:
    with open(path, encoding="utf-8") as fh:
        matches = json.load(fh)
    if not isinstance(matches, dict) or not isinstance(matches.get("findings"), list):
        raise ValueError(f"{path}: expected an object with a 'findings' list")
    for f in matches["findings"]:
        missing = {
            "id",
            "importance",
            "difficulty",
            "action",
            "solutions",
            "matches",
        } - set(f)
        if missing:
            raise ValueError(f"{path}: finding {f.get('id')} lacks {sorted(missing)}")
        if f["action"] not in ACTIONS:
            raise ValueError(
                f"{path}: finding {f['id']} has unknown action {f['action']!r}"
            )
        for m in f["matches"] + [s for s in f["solutions"] if s.get("matches")]:
            if m.get("credit") not in CREDITS:
                raise ValueError(
                    f"{path}: finding {f['id']} has credit {m.get('credit')!r}"
                )
    return matches


def calibration(pairs: list[list[int]]) -> dict:
    if not pairs:
        return {"mae": None, "bias": None, "pairs": []}
    diffs = [a - b for a, b in pairs]
    return {
        "mae": sum(abs(d) for d in diffs) / len(diffs),
        "bias": sum(diffs) / len(diffs),
        "pairs": pairs,
    }


def score(dataset: Dataset, matches: dict) -> dict:
    concerns = {c.id: c for c in dataset.concerns}
    solutions = {s.id: (c, s) for c in dataset.concerns for s in c.solutions}
    best: dict[int, float] = defaultdict(float)
    by_concern: dict[int, list[dict]] = defaultdict(list)
    for f in matches["findings"]:
        for m in f["matches"]:
            if m["concern"] not in concerns:
                raise ValueError(
                    f"finding {f['id']} matches unknown concern {m['concern']}"
                )
            best[m["concern"]] = max(best[m["concern"]], m["credit"])
            by_concern[m["concern"]].append(f)

    rated = [c for c in dataset.concerns if c.importance.is_rated]
    wanted = [c for c in rated if c.importance.score >= 3]
    numerator = sum(c.importance.score * best[c.id] for c in wanted)
    denominator = sum(c.importance.score for c in wanted)

    proposed = [
        s for f in matches["findings"] for s in f["solutions"] if s.get("matches")
    ]
    per_concern = {}
    for cid in sorted(by_concern):
        top = max(
            (s.quality.score for s in concerns[cid].solutions if s.quality.is_rated),
            default=None,
        )
        if not top:
            continue
        got = [
            solutions[s["matches"]][1].quality.score * s["credit"]
            for s in proposed
            if s["matches"] in solutions
            and solutions[s["matches"]][0].id == cid
            and solutions[s["matches"]][1].quality.is_rated
        ]
        per_concern[str(cid)] = max(got, default=0) / top

    imp_pairs, diff_pairs, effort_pairs = [], [], []
    for f in matches["findings"]:
        if not f["matches"]:
            continue
        c = concerns[f["matches"][0]["concern"]]
        if f["importance"] is not None and c.importance.is_rated:
            imp_pairs.append([f["importance"], c.importance.score])
        if f["difficulty"] is not None and c.difficulty.is_rated:
            diff_pairs.append([f["difficulty"], c.difficulty.score])
        for s in f["solutions"]:
            if s.get("effort") is not None and s.get("matches") in solutions:
                owner, ref = solutions[s["matches"]]
                if owner.effort_of(ref).is_rated:
                    effort_pairs.append([s["effort"], owner.effort_of(ref).score])

    def bands(group, key):
        out: dict[str, dict] = {}
        for c in group:
            band = out.setdefault(str(key(c)), {"caught": 0, "total": 0})
            band["caught"] += best[c.id]
            band["total"] += 1
        return dict(sorted(out.items()))

    def weighted_bands(group, key):
        out: dict[str, list[float]] = {}
        for c in group:
            band = out.setdefault(str(key(c)), [0, 0])
            band[0] += c.importance.score * best[c.id]
            band[1] += c.importance.score
        return {k: num / den for k, (num, den) in sorted(out.items())}

    missed = [c.id for c in rated if c.importance.score == 5 and not best[c.id]]
    return {
        "weighted_recall": {
            "value": numerator / denominator if denominator else 0,
            "numerator": numerator,
            "denominator": denominator,
        },
        "missed_must_catch": missed,
        "zero_violations": {
            "concerns": [c.id for c in rated if c.importance.score == 0 and best[c.id]],
            "solutions": sorted(
                {
                    s["matches"]
                    for s in proposed
                    if s["matches"] in solutions
                    and solutions[s["matches"]][1].quality.score == 0
                }
            ),
        },
        "over_action": [
            c.id
            for c in rated
            if c.importance.score in (1, 2)
            and best[c.id]
            and c.difficulty.is_rated
            and c.difficulty.score >= 2
            and any(f["action"] == "fix" for f in by_concern[c.id])
        ],
        "under_action": [
            c.id
            for c in rated
            if c.importance.score >= 4
            and best[c.id]
            and not any(f["action"] in ACTED for f in by_concern[c.id])
        ],
        "solution_quality": {
            "mean": (
                sum(per_concern.values()) / len(per_concern) if per_concern else None
            ),
            "per_concern": per_concern,
            "not_top_rated": [int(k) for k, v in per_concern.items() if v < 1],
        },
        "calibration": {
            "importance": calibration(imp_pairs),
            "difficulty": calibration(diff_pairs),
            "effort": calibration(effort_pairs),
        },
        "recall_by_difficulty": bands(
            [c for c in wanted if c.difficulty.is_rated], lambda c: c.difficulty.score
        ),
        "weighted_recall_by_difficulty": weighted_bands(
            [c for c in wanted if c.difficulty.is_rated], lambda c: c.difficulty.score
        ),
        "recall_by_importance": bands(rated, lambda c: c.importance.score),
        "unmatched": [f["id"] for f in matches["findings"] if not f["matches"]],
        "n_findings": len(matches["findings"]),
        "failed": bool(missed),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("data", help="evaluation data file (markdown)")
    parser.add_argument("matches", help="matches JSON written by the grader")
    args = parser.parse_args(argv)
    try:
        with open(args.data, encoding="utf-8") as fh:
            dataset = parse_dataset(fh.read())
        result = score(dataset, load_matches(args.matches))
    except (OSError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    json.dump(result, sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
