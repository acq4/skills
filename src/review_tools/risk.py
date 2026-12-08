"""Score how risky it is to edit a file, class or function, from 0 (safe) to 1 (risky).

Combines git churn (from the edit-risk map's `churn.py`), radon complexity, size, a test
mention check, and human-written risks. Run `python -m review_tools.risk --help`.
"""

from __future__ import annotations

import argparse
import bisect
import json
import math
import pathlib
import re
import sys
import tomllib
from dataclasses import dataclass
from fnmatch import fnmatchcase

from radon.complexity import cc_visit
from radon.metrics import mi_visit
from radon.raw import analyze

WEIGHTS = {
    "recent_churn": 0.30,
    "fix_rate": 0.15,
    "authors": 0.10,
    "complexity": 0.25,
    "size": 0.10,
    "untested": 0.10,
}
# Cyclomatic complexity at which radon's rank reaches F ("very high").
MAX_COMPLEXITY = 40
# Lines at which a target counts as maximally large, per kind.
MAX_SIZE = {"file": 1500, "class": 1000, "function": 150}


@dataclass(frozen=True)
class Target:
    """A repo-relative path, optionally with `Name` or `Class.method`."""

    path: str
    symbol: str | None

    @classmethod
    def parse(cls, text: str) -> Target:
        path, _, symbol = text.partition("::")
        return cls(path, symbol or None)

    def __str__(self) -> str:
        return f"{self.path}::{self.symbol}" if self.symbol else self.path


@dataclass(frozen=True)
class HumanRisk:
    """A risk a person knows about; `target` is a `path-glob[::symbol-glob]` pattern."""

    target: str
    score: float
    reason: str

    def applies_to(self, target: Target) -> bool:
        path_pattern, _, symbol_pattern = self.target.partition("::")
        if not fnmatchcase(target.path, path_pattern):
            return False
        if not symbol_pattern or target.symbol is None:
            return True
        return (
            fnmatchcase(target.symbol, symbol_pattern)
            or target.symbol.startswith(symbol_pattern + ".")
            or symbol_pattern.startswith(target.symbol + ".")
        )


def load_human_risks(path: str | pathlib.Path) -> list[HumanRisk]:
    with open(path, "rb") as fh:
        entries = tomllib.load(fh).get("risk", [])
    risks = []
    for n, entry in enumerate(entries, 1):
        target, score, reason = (
            entry.get("target"),
            entry.get("score"),
            entry.get("reason"),
        )
        if (
            not isinstance(target, str)
            or not isinstance(reason, str)
            or not reason.strip()
        ):
            raise ValueError(f"{path}: risk {n} needs a string target and reason")
        if not isinstance(score, (int, float)) or not 0 <= score <= 1:
            raise ValueError(f"{path}: risk {n} ({target}) needs a score from 0 to 1")
        risks.append(HumanRisk(target, float(score), reason))
    return risks


def percentile(value: float, population: list[float]) -> float:
    """Fraction of a sorted population strictly below `value`."""
    if not population:
        return 0.0
    return bisect.bisect_left(population, value) / len(population)


def combine(computed: float, human_scores: list[float]) -> float:
    """Noisy-or: each human risk independently closes part of the remaining gap to 1."""
    return 1 - (1 - computed) * math.prod(1 - h for h in human_scores)


def _is_test_path(path: str) -> bool:
    p = pathlib.PurePosixPath(path)
    return "tests" in p.parts[:-1] or p.name.startswith("test_")


def _fix_rate(stats: dict) -> float:
    return stats["fix"] / stats["commits"] if stats["commits"] else 0.0


class RiskModel:
    def __init__(
        self, repo: str | pathlib.Path, churn: dict, human_risks: list[HumanRisk]
    ):
        self.repo = pathlib.Path(repo)
        self.churn = churn
        self.human_risks = human_risks
        self._populations = {
            kind: self._population(
                [v for k, v in churn[kind].items() if not _is_test_path(k)]
            )
            for kind in ("files", "funcs")
        }
        self._test_texts = [
            p.read_text(errors="replace")
            for p in self.repo.rglob("*.py")
            if ".git" not in p.parts
            and _is_test_path(p.relative_to(self.repo).as_posix())
        ]

    @staticmethod
    def _population(entries: list[dict]) -> dict[str, list[float]]:
        return {
            "recent_churn": sorted(e["recent"] for e in entries),
            "fix_rate": sorted(_fix_rate(e) for e in entries),
            "authors": sorted(e["authors"] for e in entries),
        }

    def score(self, target: Target) -> dict:
        source = (self.repo / target.path).read_text(errors="replace")
        notes: list[str] = []
        if target.symbol is None:
            kind = "file"
            complexity = 1 - mi_visit(source, multi=True) / 100
            complexity_raw = round(mi_visit(source, multi=True), 1)
            size = analyze(source).sloc
            churn_keys, population = [target.path], "files"
        else:
            kind, block = self._locate(source, target)
            members = block.methods if kind == "class" else [block]
            complexity_raw = max((m.complexity for m in members), default=0)
            complexity = min(complexity_raw / MAX_COMPLEXITY, 1.0)
            size = block.endline - block.lineno + 1
            names = [m.name for m in members] + (
                [block.name] if kind == "class" else []
            )
            churn_keys, population = [f"{target.path}::{n}" for n in names], "funcs"
            notes.append(self._churn_note(kind, block))

        components = self._churn_components(churn_keys, population)
        components["complexity"] = {"value": complexity, "raw": complexity_raw}
        components["size"] = {"value": min(size / MAX_SIZE[kind], 1.0), "raw": size}
        untested = not self._mentioned_in_tests(target)
        components["untested"] = {"value": float(untested), "raw": untested}

        computed = sum(WEIGHTS[name] * c["value"] for name, c in components.items())
        human = [r for r in self.human_risks if r.applies_to(target)]
        for c in components.values():
            c["value"] = round(c["value"], 3)
        return {
            "target": str(target),
            "kind": kind,
            "score": round(combine(computed, [r.score for r in human]), 3),
            "computed": round(computed, 3),
            "components": components,
            "human_risks": [
                {"target": r.target, "score": r.score, "reason": r.reason}
                for r in human
            ],
            "notes": notes,
        }

    @staticmethod
    def _locate(source: str, target: Target):
        blocks = cc_visit(source)
        owner, _, name = target.symbol.rpartition(".")
        for b in blocks:
            is_class = not hasattr(b, "classname")
            if owner and not is_class and b.classname == owner and b.name == name:
                return "function", b
            if not owner and b.name == name and (is_class or b.classname is None):
                return ("class" if is_class else "function"), b
        raise LookupError(f"{target.path} defines no {target.symbol}")

    @staticmethod
    def _churn_note(kind: str, block) -> str:
        if kind == "class":
            return (
                f"Churn for class {block.name} is its busiest member's; member names in the "
                "churn data aren't class-qualified, so same-named defs in the file are merged."
            )
        if block.classname:
            return (
                f"Churn for {block.name} comes from git hunk headers, which aren't class-qualified: "
                f"it includes every def named {block.name} in this file."
            )
        return "Churn is attributed by git hunk headers to the nearest preceding def."

    def _churn_components(self, keys: list[str], population: str) -> dict:
        stats = [self.churn[population].get(k) for k in keys]
        stats = [s for s in stats if s] or [dict(commits=0, recent=0, fix=0, authors=0)]
        raws = {
            "recent_churn": max(s["recent"] for s in stats),
            "fix_rate": round(max(_fix_rate(s) for s in stats), 3),
            "authors": max(s["authors"] for s in stats),
        }
        pops = self._populations[population]
        return {
            name: {"value": percentile(raw, pops[name]), "raw": raw}
            for name, raw in raws.items()
        }

    def _mentioned_in_tests(self, target: Target) -> bool:
        module = target.path.removesuffix(".py").replace("/", ".")
        stem = module.rpartition(".")[2]
        if stem == "__init__":
            return False
        stem_re = re.compile(rf"\b{re.escape(stem)}\b")
        texts = [t for t in self._test_texts if module in t or stem_re.search(t)]
        if target.symbol is None:
            return bool(texts)
        leaf = re.compile(rf"\b{re.escape(target.symbol.rpartition('.')[2])}\b")
        return any(leaf.search(t) for t in texts)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--repo", required=True, help="root of the repository being edited"
    )
    parser.add_argument(
        "--churn", required=True, help="churn.json written by churn.py for that repo"
    )
    parser.add_argument(
        "--human-risks", help="TOML file of [[risk]] entries (target, score, reason)"
    )
    parser.add_argument(
        "targets", nargs="+", help="path, path::Name or path::Class.method"
    )
    args = parser.parse_args(argv)
    try:
        with open(args.churn) as fh:
            churn = json.load(fh)
        risks = load_human_risks(args.human_risks) if args.human_risks else []
        model = RiskModel(args.repo, churn, risks)
        results = [model.score(Target.parse(t)) for t in args.targets]
    except (OSError, ValueError, LookupError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    json.dump(results, sys.stdout, indent=2)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
