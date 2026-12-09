"""Tests for scoring a graded review against the rated concerns."""

import json
import pathlib
import subprocess
import sys
import textwrap

import pytest

from review_tools.dataset import parse_dataset
from review_tools.score import load_matches, score

REPO = pathlib.Path(__file__).resolve().parents[1]
PR652 = REPO / "data/code-review/pr-652-camera-suggestions.md"


def concern(cid, importance, difficulty, solutions=""):
    body = solutions or "- **Solutions:** none proposed."
    return textwrap.dedent(f"""\
        ### {cid}. Concern {cid}

        - **Where:** [x.py:1](https://example.com)
        - **Problem:** problem {cid}
        - **Importance:** {importance}
        - **Difficulty:** {difficulty}
        """) + body + "\n\n<details><summary>Source</summary>\n\nsrc\n\n</details>\n\n"


SOL1 = (
    "- **Solutions:**\n"
    "  - **1.1** Good fix.\n    - **Quality:** 4\n"
    "  - **1.2** Weak fix.\n    - **Quality:** 2\n    - **Effort:** 1\n"
)
SOL4 = "- **Solutions:**\n  - **4.1** Bad fix.\n    - **Quality:** 0\n"
DATA = parse_dataset(
    "# T\n\n"
    + concern(1, 5, 3, SOL1)
    + concern(2, 5, 4)
    + concern(3, 3, 1)
    + concern(4, 0, 2, SOL4)
    + concern(5, 2, 3)
    + concern(6, 4, 2)
)


def finding(fid, matches, importance=None, difficulty=None, action=None, solutions=()):
    return {
        "id": fid,
        "location": "x.py:1",
        "problem": "p",
        "importance": importance,
        "difficulty": difficulty,
        "action": action,
        "solutions": list(solutions),
        "matches": [{"concern": c, "credit": cr, "note": ""} for c, cr in matches],
    }


def sol(matches, credit=1, effort=None):
    return {"summary": "s", "effort": effort, "matches": matches, "credit": credit}


MATCHES = {
    "findings": [
        finding(
            "F1",
            [(1, 1)],
            importance=4,
            difficulty=2,
            action="fix",
            solutions=[sol("1.2", effort=3), sol(None)],
        ),
        finding("F2", [(1, 0.5), (3, 0.5)], importance=3, action="ignore"),
        finding("F3", [(4, 1)], importance=2, action="fix", solutions=[sol("4.1")]),
        finding("F4", [(5, 1)], importance=2, action="fix"),
        finding("F5", [(6, 1)], importance=4, action="ignore"),
        finding("F6", [], importance=3, action="fix"),
    ]
}


@pytest.fixture
def s():
    return score(DATA, MATCHES)


def test_weighted_recall_uses_best_credit_over_importance_3_and_up(s):
    # concerns 1 (5, best 1), 2 (5, 0), 3 (3, 0.5), 6 (4, 1)
    assert s["weighted_recall"] == {
        "value": pytest.approx(10.5 / 17),
        "numerator": 10.5,
        "denominator": 17,
    }


def test_missed_must_catch_fails_the_run(s):
    assert s["missed_must_catch"] == [2]
    assert s["failed"] is True


def test_zero_violations(s):
    assert s["zero_violations"] == {"concerns": [4], "solutions": ["4.1"]}


def test_action_fit(s):
    assert s["over_action"] == [5]
    assert s["under_action"] == [6]


def test_solution_quality(s):
    # concern 4's only solution is rated 0, so it has no ratio (it counts as a zero violation)
    assert s["solution_quality"]["per_concern"] == {"1": 0.5}
    assert s["solution_quality"]["not_top_rated"] == [1]
    assert s["solution_quality"]["mean"] == pytest.approx(0.5)


def test_calibration(s):
    imp = s["calibration"]["importance"]
    # F1 4 vs 5, F2 3 vs 5, F3 2 vs 0, F4 2 vs 2, F5 4 vs 4
    assert imp["mae"] == pytest.approx(1.0)
    assert imp["bias"] == pytest.approx(-0.2)
    assert s["calibration"]["difficulty"]["pairs"] == [[2, 3]]
    assert s["calibration"]["effort"]["pairs"] == [[3, 1]]


def test_recall_bands(s):
    assert s["recall_by_difficulty"] == {
        "1": {"caught": 0.5, "total": 1},
        "2": {"caught": 1, "total": 1},
        "3": {"caught": 1, "total": 1},
        "4": {"caught": 0, "total": 1},
    }
    assert s["recall_by_importance"]["5"] == {"caught": 1, "total": 2}
    assert s["recall_by_importance"]["0"] == {"caught": 1, "total": 1}


def test_weighted_recall_by_difficulty_uses_importance():
    data = parse_dataset(
        "# T\n\n" + concern(1, 5, 2) + concern(2, 3, 2) + concern(3, 4, 1)
    )
    matches = {"findings": [finding("F1", [(1, 1)]), finding("F2", [(3, 0.5)])]}
    s = score(data, matches)
    assert s["recall_by_difficulty"]["2"] == {"caught": 1, "total": 2}
    assert s["weighted_recall_by_difficulty"] == {
        "1": pytest.approx(0.5),
        "2": pytest.approx(5 / 8),
    }


def test_weighted_recall_by_difficulty_real_dataset():
    data = parse_dataset(PR652.read_text(encoding="utf-8"))
    s = score(data, {"findings": []})
    assert s["weighted_recall_by_difficulty"]
    assert set(s["weighted_recall_by_difficulty"]) == set(s["recall_by_difficulty"])
    assert all(v == 0 for v in s["weighted_recall_by_difficulty"].values())


def test_unmatched_and_count(s):
    assert s["unmatched"] == ["F6"]
    assert s["n_findings"] == 6


def test_empty_calibration_is_null():
    out = score(DATA, {"findings": []})
    assert out["calibration"]["importance"] == {"mae": None, "bias": None, "pairs": []}
    assert out["weighted_recall"]["value"] == 0


def test_match_to_unknown_concern_is_rejected():
    with pytest.raises(ValueError, match="99"):
        score(DATA, {"findings": [finding("F1", [(99, 1)])]})


@pytest.mark.parametrize(
    "bad", [{}, {"findings": [{"id": "F1"}]}, {"findings": [finding("F1", [(1, 0.7)])]}]
)
def test_load_matches_validates_shape(tmp_path, bad):
    path = tmp_path / "m.json"
    path.write_text(json.dumps(bad))
    with pytest.raises(ValueError):
        load_matches(path)


def test_scores_against_the_pr652_file():
    data = parse_dataset(PR652.read_text())
    out = score(
        data, {"findings": [finding("F1", [(17, 1)], importance=5, action="fix")]}
    )
    assert 17 not in out["missed_must_catch"]
    assert out["failed"] is True


def test_cli(tmp_path):
    path = tmp_path / "m.json"
    path.write_text(json.dumps({"findings": [finding("F1", [(17, 1)], importance=5)]}))
    out = subprocess.run(
        [sys.executable, "-m", "review_tools.score", str(PR652), str(path)],
        capture_output=True,
        text=True,
        check=True,
        env={"PYTHONPATH": str(REPO / "src")},
    )
    assert out.stderr == ""
    assert "weighted_recall" in json.loads(out.stdout)
