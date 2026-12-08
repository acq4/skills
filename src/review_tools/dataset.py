"""Parse a code-review evaluation data file into concerns, solutions and ratings.

The file format and metric scales are described in the repository README, under
"Code review evaluation data". Run as `python -m review_tools.dataset FILE` to print JSON.
"""

from __future__ import annotations

import argparse
import dataclasses
import json
import re
import sys
import textwrap
from dataclasses import dataclass, field

TITLE_RE = re.compile(r"^# (.+)$")
HEADING_RE = re.compile(r"^#{1,3} ")
CONCERN_RE = re.compile(r"^### (\d+)\. (.+)$")
FIELD_RE = re.compile(r"^- \*\*(\w+):\*\*\s*(.*)$")
SOLUTION_RE = re.compile(r"^  - \*\*(\d+)\.(\d+)\*\* (.+)$")
SOLUTION_FIELD_RE = re.compile(r"^    - \*\*(\w+):\*\*\s*(.*)$")
LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
METRIC_RE = re.compile(r"^(\?|[0-5])(?:(?:, | — | – | -- | - )(.+))?$")

SOURCE_OPEN = "<details><summary>Source</summary>"
DETAILS_OPEN = "    <details><summary>Details</summary>"
DETAILS_CLOSE = "    </details>"
CONCERN_FIELDS = ("Where", "Problem", "Importance", "Difficulty", "Solutions")
NO_SOLUTIONS = ("", "none proposed.")


@dataclass(frozen=True)
class Metric:
    """A 0–5 human rating; `score` is None when the file says `?`."""

    score: int | None
    explanation: str | None

    @property
    def is_rated(self) -> bool:
        return self.score is not None


UNRATED = Metric(None, None)


@dataclass
class Link:
    label: str
    url: str


@dataclass
class Solution:
    id: str
    summary: str
    quality: Metric = UNRATED
    effort: Metric | None = None
    details: str | None = None


@dataclass
class Concern:
    id: int
    title: str
    where: list[Link]
    problem: str
    importance: Metric
    difficulty: Metric
    solutions: list[Solution]
    source: str

    def effort_of(self, solution: Solution) -> Metric:
        """A solution's effort, which defaults to the concern's difficulty."""
        return solution.effort if solution.effort is not None else self.difficulty


@dataclass
class Dataset:
    title: str | None
    concerns: list[Concern] = field(default_factory=list)

    def to_json(self) -> dict:
        return dataclasses.asdict(self)


def parse_metric(text: str) -> Metric:
    m = METRIC_RE.match(text.strip())
    if not m:
        raise ValueError(
            f"expected a 0–5 score or '?', optionally followed by ' — ', got {text!r}"
        )
    score = None if m.group(1) == "?" else int(m.group(1))
    return Metric(score, m.group(2))


def parse_dataset(text: str) -> Dataset:
    lines = text.splitlines()
    title = next((m.group(1) for m in map(TITLE_RE.match, lines) if m), None)
    concerns = []
    i = 0
    while i < len(lines):
        if CONCERN_RE.match(lines[i]):
            end = i + 1
            while end < len(lines) and not HEADING_RE.match(lines[end]):
                end += 1
            concerns.append(_parse_concern(lines, i, end))
            i = end
        else:
            i += 1
    return Dataset(title, concerns)


def _fail(lineno: int, message: str):
    raise ValueError(f"line {lineno + 1}: {message}")


def _metric_at(lineno: int, text: str) -> Metric:
    try:
        return parse_metric(text)
    except ValueError as exc:
        _fail(lineno, str(exc))


def _parse_concern(lines: list[str], start: int, end: int) -> Concern:
    head = CONCERN_RE.match(lines[start])
    cid = int(head.group(1))
    fields: dict[str, str] = {}
    field_lines: dict[str, int] = {}
    solutions: list[Solution] = []
    source: str | None = None
    state = "fields"
    i = start + 1
    while i < end:
        line = lines[i]
        if state == "done":
            if line.strip() not in ("", "---"):
                _fail(i, f"unexpected text after concern {cid}'s Source block")
        elif line == SOURCE_OPEN:
            close = _find(lines, i + 1, end, "</details>")
            if close is None:
                _fail(i, f"concern {cid}'s Source block is never closed")
            source = "\n".join(lines[i + 1 : close]).strip()
            state, i = "done", close
        elif not line.strip():
            pass
        elif state == "fields" and (m := FIELD_RE.match(line)):
            name, value = m.groups()
            if name not in CONCERN_FIELDS:
                _fail(i, f"unknown field {name!r} in concern {cid}")
            fields[name], field_lines[name] = value, i
            if name == "Solutions":
                if value.strip() not in NO_SOLUTIONS:
                    _fail(i, f"expected solutions as a nested list, got {value!r}")
                state = "solutions"
        elif state == "solutions" and (m := SOLUTION_RE.match(line)):
            if int(m.group(1)) != cid:
                _fail(
                    i,
                    f"solution {m.group(1)}.{m.group(2)} is listed under concern {cid}",
                )
            solutions.append(Solution(f"{m.group(1)}.{m.group(2)}", m.group(3).strip()))
        elif (
            state == "solutions" and solutions and (m := SOLUTION_FIELD_RE.match(line))
        ):
            name, value = m.groups()
            if name == "Quality":
                solutions[-1].quality = _metric_at(i, value)
            elif name == "Effort":
                solutions[-1].effort = _metric_at(i, value)
            else:
                _fail(i, f"unknown solution field {name!r}")
        elif state == "solutions" and solutions and line == DETAILS_OPEN:
            close = _find(lines, i + 1, end, DETAILS_CLOSE)
            if close is None:
                _fail(i, f"solution {solutions[-1].id}'s Details block is never closed")
            solutions[-1].details = textwrap.dedent(
                "\n".join(lines[i + 1 : close])
            ).strip()
            i = close
        else:
            _fail(i, f"unexpected line in concern {cid}: {line.strip()[:60]!r}")
        i += 1

    for name in CONCERN_FIELDS:
        if name not in fields:
            _fail(start, f"concern {cid} has no {name} field")
    if source is None:
        _fail(start, f"concern {cid} has no Source block")
    return Concern(
        id=cid,
        title=head.group(2).strip(),
        where=[Link(label, url) for label, url in LINK_RE.findall(fields["Where"])],
        problem=fields["Problem"].strip(),
        importance=_metric_at(field_lines["Importance"], fields["Importance"]),
        difficulty=_metric_at(field_lines["Difficulty"], fields["Difficulty"]),
        solutions=solutions,
        source=source,
    )


def _find(lines: list[str], start: int, end: int, target: str) -> int | None:
    return next((j for j in range(start, end) if lines[j] == target), None)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("path", help="evaluation data file (markdown)")
    args = parser.parse_args(argv)
    try:
        with open(args.path, encoding="utf-8") as fh:
            data = parse_dataset(fh.read())
    except ValueError as exc:
        print(f"{args.path}: {exc}", file=sys.stderr)
        return 1
    json.dump(data.to_json(), sys.stdout, indent=2, ensure_ascii=False)
    print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
