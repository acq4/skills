"""Tests for the code-review evaluation data parser."""

import json
import pathlib
import subprocess
import sys
import textwrap

import pytest

from review_tools.dataset import Metric, parse_dataset, parse_metric

REPO = pathlib.Path(__file__).resolve().parents[1]
PR652 = REPO / "data/code-review/pr-652-camera-suggestions.md"

SAMPLE = textwrap.dedent("""\
    # Some PR: review concerns

    Intro text that is not data.

    ---

    ## A. A topic group

    ### 1. First concern

    - **Where:** [Camera.py:10–12](https://example.com/a), [test_x.py:5](https://example.com/b)
    - **Problem:** Something is wrong.
    - **Importance:** 4 — matters a lot
    - **Difficulty:** ?
    - **Solutions:**
      - **1.1** Do the obvious thing.
        - **Quality:** 3
        - **Effort:** 1 — trivial here

        <details><summary>Details</summary>

        Extra detail.

        ```python
        x = 1
        ```

        </details>

      - **1.2** Do a worse thing.
        - **Quality:** ? — meh. Action: ignore.

    <details><summary>Source</summary>

    - Reviewers: CC1

    **CC1:**
    > quoted text

    </details>

    ## B. Another group

    ### 2. Second concern

    - **Where:** [Camera.py:1](https://example.com/c)
    - **Problem:** Another problem.
    - **Importance:** 0
    - **Difficulty:** 5 — needs a human
    - **Solutions:** none proposed.

    <details><summary>Source</summary>

    - Reviewers: B5

    </details>

    ---

    ## Questions about the reviews themselves

    - **Not a concern.** Ignore me.
    """)


# --- unit ---


def test_parse_metric_score_only():
    assert parse_metric("4") == Metric(score=4, explanation=None)


def test_parse_metric_unrated_with_explanation():
    assert parse_metric("? — good. Action: fix.") == Metric(
        score=None, explanation="good. Action: fix."
    )


@pytest.mark.parametrize("separator", [" — ", " - ", " -- ", " – ", ", "])
def test_parse_metric_accepts_dash_variants(separator):
    assert parse_metric(f"2{separator}why") == Metric(2, "why")


@pytest.mark.parametrize("bad", ["6", "-1", "high", "4-no spaces", ""])
def test_parse_metric_rejects_malformed(bad):
    with pytest.raises(ValueError):
        parse_metric(bad)


def test_metric_is_rated():
    assert Metric(0, None).is_rated
    assert not Metric(None, "later").is_rated


def test_parses_concerns_and_ignores_non_concern_sections():
    data = parse_dataset(SAMPLE)
    assert [c.id for c in data.concerns] == [1, 2]
    assert data.title == "Some PR: review concerns"


def test_parses_concern_fields():
    c = parse_dataset(SAMPLE).concerns[0]
    assert c.title == "First concern"
    assert [(w.label, w.url) for w in c.where] == [
        ("Camera.py:10–12", "https://example.com/a"),
        ("test_x.py:5", "https://example.com/b"),
    ]
    assert c.problem == "Something is wrong."
    assert c.importance == Metric(4, "matters a lot")
    assert c.difficulty == Metric(None, None)


def test_parses_solutions():
    s1, s2 = parse_dataset(SAMPLE).concerns[0].solutions
    assert s1.id == "1.1"
    assert s1.summary == "Do the obvious thing."
    assert s1.quality == Metric(3, None)
    assert s1.effort == Metric(1, "trivial here")
    assert s1.details == "Extra detail.\n\n```python\nx = 1\n```"
    assert s2.id == "1.2"
    assert s2.quality == Metric(None, "meh. Action: ignore.")
    assert s2.effort is None
    assert s2.details is None


def test_none_proposed_means_no_solutions():
    c = parse_dataset(SAMPLE).concerns[1]
    assert c.solutions == []
    assert c.importance == Metric(0, None)
    assert c.difficulty == Metric(5, "needs a human")


def test_keeps_source_as_raw_markdown():
    c = parse_dataset(SAMPLE).concerns[0]
    assert c.source.startswith("- Reviewers: CC1")
    assert "> quoted text" in c.source


def test_solution_effort_falls_back_to_concern_difficulty():
    c = parse_dataset(SAMPLE).concerns[0]
    assert c.effort_of(c.solutions[0]) == Metric(1, "trivial here")
    assert c.effort_of(c.solutions[1]) == c.difficulty


def test_rejects_solution_numbered_for_another_concern():
    bad = SAMPLE.replace("**1.2**", "**2.2**")
    with pytest.raises(ValueError, match="2.2"):
        parse_dataset(bad)


def test_rejects_concern_missing_a_required_field():
    bad = SAMPLE.replace("- **Problem:** Something is wrong.\n", "")
    with pytest.raises(ValueError, match="Problem"):
        parse_dataset(bad)


def test_error_names_the_line():
    bad = SAMPLE.replace("**Importance:** 0", "**Importance:** lots")
    with pytest.raises(ValueError, match=r"line \d+"):
        parse_dataset(bad)


def test_to_json_round_trips_through_json():
    out = json.loads(json.dumps(parse_dataset(SAMPLE).to_json()))
    first = out["concerns"][0]
    assert first["importance"] == {"score": 4, "explanation": "matters a lot"}
    assert first["solutions"][1]["effort"] is None


# --- integration: the real PR 652 data file ---


def test_parses_the_pr652_file():
    data = parse_dataset(PR652.read_text())
    ids = [c.id for c in data.concerns]
    assert ids == list(range(1, len(ids) + 1))
    assert len(ids) >= 39
    c17 = data.concerns[16]
    assert c17.importance.score == 5
    assert c17.difficulty.score == 4
    assert [s.id for s in c17.solutions] == ["17.1", "17.2"]
    assert c17.solutions[0].details
    assert all(c.where and c.problem and c.source for c in data.concerns)


# --- end to end: the command line ---


def test_cli_prints_json(tmp_path):
    path = tmp_path / "sample.md"
    path.write_text(SAMPLE)
    out = subprocess.run(
        [sys.executable, "-m", "review_tools.dataset", str(path)],
        capture_output=True,
        text=True,
        check=True,
        env={"PYTHONPATH": str(REPO / "src")},
    )
    assert out.stderr == ""
    assert [c["id"] for c in json.loads(out.stdout)["concerns"]] == [1, 2]


def test_cli_reports_malformed_file_without_traceback(tmp_path):
    path = tmp_path / "bad.md"
    path.write_text(SAMPLE.replace("**Importance:** 0", "**Importance:** lots"))
    out = subprocess.run(
        [sys.executable, "-m", "review_tools.dataset", str(path)],
        capture_output=True,
        text=True,
        env={"PYTHONPATH": str(REPO / "src")},
    )
    assert out.returncode == 1
    assert "Traceback" not in out.stderr
    assert "line" in out.stderr
