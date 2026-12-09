"""Tests for the estimator's eval helpers: findings rendering and estimate scoring."""

from pathlib import Path

import pytest

from review_tools.dataset import Concern, Dataset, Metric, Solution, parse_dataset
from review_tools.estimates import findings_from_dataset, score_estimates

DATA = Path(__file__).parent.parent / "data/code-review/pr-652-camera-suggestions.md"


def test_findings_from_real_dataset():
    text = findings_from_dataset(parse_dataset(DATA.read_text(encoding="utf-8")))
    assert text.count("### F") == 39
    assert "### F17. " in text
    assert "  - **F17.1** " in text
    for banned in ("Importance:", "Difficulty:", "Quality:", "Effort:", "Action:"):
        assert banned not in text
    assert "- **Solutions:** none proposed." in text


def _concern(cid, difficulty, solutions):
    return Concern(
        id=cid,
        title=f"t{cid}",
        where=[],
        problem="p",
        importance=Metric(3, None),
        difficulty=Metric(difficulty, None),
        solutions=solutions,
        source="",
    )


def test_score_estimates_by_hand():
    dataset = Dataset(
        None,
        [
            _concern(
                1,
                3,
                [Solution("1.1", "a", effort=Metric(2, None)), Solution("1.2", "b")],
            ),
            _concern(2, 4, [Solution("2.1", "c")]),
        ],
    )
    estimates = {
        "findings": [
            {
                "id": "F1",
                "difficulty": 4,
                "solutions": [
                    {"id": "F1.1", "effort": 3},
                    {"id": "F1.2", "effort": 1},
                ],
            },
            {"id": "F2", "difficulty": 2, "solutions": [{"id": "F2.1", "effort": 4}]},
        ]
    }
    result = score_estimates(dataset, estimates)
    # difficulty: (4-3, 2-4) -> mae 1.5, bias -0.5
    assert result["difficulty"]["mae"] == pytest.approx(1.5)
    assert result["difficulty"]["bias"] == pytest.approx(-0.5)
    # effort vs effort_of: (3-2, 1-3 via fallback, 4-4 via fallback) -> mae 1, bias -1/3
    assert result["effort"]["mae"] == pytest.approx(1.0)
    assert result["effort"]["bias"] == pytest.approx(-1 / 3)
    assert len(result["effort"]["pairs"]) == 3


def test_score_estimates_skips_null_and_unrated():
    dataset = Dataset(None, [_concern(1, None, [Solution("1.1", "a")])])
    estimates = {
        "findings": [
            {"id": "F1", "difficulty": 3, "solutions": [{"id": "F1.1", "effort": None}]}
        ]
    }
    result = score_estimates(dataset, estimates)
    assert result["difficulty"] == {"mae": None, "bias": None, "pairs": []}
    assert result["effort"]["pairs"] == []
