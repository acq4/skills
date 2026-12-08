"""Tests for the edit-risk lookup."""

import json
import os
import pathlib
import shutil
import subprocess
import sys
import textwrap

import pytest

from review_tools.risk import (
    HumanRisk,
    RiskModel,
    Target,
    combine,
    load_human_risks,
    percentile,
)

REPO = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "data/code-review/acq4-edit-risk-map-scripts"

COMPLEX = textwrap.dedent("""\
    class Widget:
        def __init__(self):
            self.x = 0

        def tangled(self, a, b, c):
            if a:
                if b:
                    return 1
                elif c:
                    return 2
            for i in range(a):
                if i % 2 and b or c:
                    continue
                while b:
                    b -= 1
            return 3 if c else 4


    def helper(x):
        return x
    """)
SIMPLE = "def quiet():\n    return 1\n"


def make_repo(root):
    """Write a small two-file package; `busy.py` is complex, `calm.py` is trivial."""
    (root / "pkg").mkdir()
    (root / "pkg/busy.py").write_text(COMPLEX)
    (root / "pkg/calm.py").write_text(SIMPLE)
    (root / "tests").mkdir()
    (root / "tests/test_calm.py").write_text(
        "from pkg import calm\n\ndef test_quiet():\n    calm.quiet()\n"
    )


def model(root, churn=None, risks=()):
    churn = churn or {"files": {}, "funcs": {}, "classes": {}}
    return RiskModel(root, churn, list(risks))


# --- unit ---


def test_percentile_is_fraction_strictly_below():
    population = [0, 0, 1, 2, 5]
    assert percentile(0, population) == 0.0
    assert percentile(2, population) == 0.6
    assert percentile(9, population) == 1.0
    assert percentile(3, []) == 0.0


def test_parse_target():
    assert Target.parse("a/b.py") == Target("a/b.py", None)
    assert Target.parse("a/b.py::Widget.tangled") == Target("a/b.py", "Widget.tangled")


def test_combine_is_noisy_or():
    assert combine(0.5, []) == 0.5
    assert combine(0.5, [0.5]) == pytest.approx(0.75)
    assert combine(0.0, [0.2, 0.5]) == pytest.approx(0.6)


@pytest.mark.parametrize(
    "pattern, target, matches",
    [
        ("pkg/*.py", "pkg/busy.py", True),
        ("pkg/*.py", "other/busy.py", False),
        ("pkg/busy.py::Widget", "pkg/busy.py::Widget.tangled", True),
        ("pkg/busy.py::Widget", "pkg/busy.py", True),
        ("pkg/busy.py::Widget.tangled", "pkg/busy.py::Widget", True),
        ("pkg/busy.py::Widget", "pkg/busy.py::helper", False),
        ("pkg/busy.py::*.tangled", "pkg/busy.py::Widget.tangled", True),
    ],
)
def test_human_risk_matching(pattern, target, matches):
    assert HumanRisk(pattern, 0.5, "r").applies_to(Target.parse(target)) is matches


def test_load_human_risks(tmp_path):
    path = tmp_path / "risks.toml"
    path.write_text('[[risk]]\ntarget = "pkg/*.py"\nscore = 0.4\nreason = "why"\n')
    assert load_human_risks(path) == [HumanRisk("pkg/*.py", 0.4, "why")]


@pytest.mark.parametrize(
    "body",
    [
        '[[risk]]\ntarget = "x.py"\nscore = 1.5\nreason = "r"\n',
        '[[risk]]\ntarget = "x.py"\nscore = 0.5\n',
    ],
)
def test_load_human_risks_rejects_bad_entries(tmp_path, body):
    path = tmp_path / "risks.toml"
    path.write_text(body)
    with pytest.raises(ValueError):
        load_human_risks(path)


def test_scores_are_between_zero_and_one(tmp_path):
    make_repo(tmp_path)
    m = model(tmp_path)
    for t in [
        "pkg/busy.py",
        "pkg/busy.py::Widget",
        "pkg/busy.py::Widget.tangled",
        "pkg/calm.py::quiet",
    ]:
        r = m.score(Target.parse(t))
        assert 0.0 <= r["score"] <= 1.0
        assert all(0.0 <= c["value"] <= 1.0 for c in r["components"].values())


def test_complex_function_outscores_simple_one(tmp_path):
    make_repo(tmp_path)
    m = model(tmp_path)
    tangled = m.score(Target.parse("pkg/busy.py::Widget.tangled"))
    helper = m.score(Target.parse("pkg/busy.py::helper"))
    assert tangled["kind"] == "function"
    assert (
        tangled["components"]["complexity"]["raw"]
        > helper["components"]["complexity"]["raw"]
    )
    assert tangled["score"] > helper["score"]


def test_class_complexity_is_its_worst_method(tmp_path):
    make_repo(tmp_path)
    m = model(tmp_path)
    cls = m.score(Target.parse("pkg/busy.py::Widget"))
    method = m.score(Target.parse("pkg/busy.py::Widget.tangled"))
    assert cls["kind"] == "class"
    assert (
        cls["components"]["complexity"]["raw"]
        == method["components"]["complexity"]["raw"]
    )


def test_untested_flag_follows_test_mentions(tmp_path):
    make_repo(tmp_path)
    m = model(tmp_path)
    assert (
        m.score(Target.parse("pkg/calm.py"))["components"]["untested"]["value"] == 0.0
    )
    assert (
        m.score(Target.parse("pkg/calm.py::quiet"))["components"]["untested"]["value"]
        == 0.0
    )
    assert (
        m.score(Target.parse("pkg/busy.py"))["components"]["untested"]["value"] == 1.0
    )


def test_churn_components_rank_against_the_population(tmp_path):
    make_repo(tmp_path)
    stats = lambda recent, fix, authors: dict(
        commits=10, recent=recent, fix=fix, authors=authors
    )
    churn = {
        "files": {"pkg/busy.py": stats(9, 5, 4), "pkg/calm.py": stats(1, 0, 1)},
        "funcs": {
            "pkg/busy.py::Widget.tangled": stats(8, 4, 3),
            "pkg/busy.py::Widget.__init__": stats(6, 0, 1),
            "pkg/busy.py::helper": stats(0, 0, 1),
        },
        "classes": {"pkg/busy.py::Widget": stats(9, 4, 3)},
    }
    m = model(tmp_path, churn)
    busy = m.score(Target.parse("pkg/busy.py"))["components"]
    assert busy["recent_churn"]["value"] == 0.5
    assert busy["recent_churn"]["raw"] == 9
    tangled = m.score(Target.parse("pkg/busy.py::Widget.tangled"))
    assert tangled["components"]["fix_rate"]["raw"] == 0.4
    assert tangled["notes"] == []
    widget = m.score(Target.parse("pkg/busy.py::Widget"))["components"]
    assert widget["recent_churn"]["raw"] == 9
    assert widget["authors"]["raw"] == 3


def test_target_with_no_churn_says_so(tmp_path):
    make_repo(tmp_path)
    r = model(tmp_path).score(Target.parse("pkg/busy.py::helper"))
    assert r["components"]["recent_churn"]["raw"] == 0
    assert any("No commits" in n for n in r["notes"])


def test_churn_without_class_table_is_rejected(tmp_path):
    make_repo(tmp_path)
    with pytest.raises(ValueError, match="churn.py"):
        RiskModel(tmp_path, {"files": {}, "funcs": {}}, [])


def test_human_risk_raises_the_score(tmp_path):
    make_repo(tmp_path)
    target = Target.parse("pkg/calm.py::quiet")
    base = model(tmp_path).score(target)
    risky = model(
        tmp_path, risks=[HumanRisk("pkg/calm.py", 0.6, "runs on the camera thread")]
    ).score(target)
    assert risky["score"] == pytest.approx(combine(base["computed"], [0.6]), abs=1e-3)
    assert risky["human_risks"] == [
        {"target": "pkg/calm.py", "score": 0.6, "reason": "runs on the camera thread"}
    ]


def test_unknown_symbol_is_an_error(tmp_path):
    make_repo(tmp_path)
    with pytest.raises(LookupError, match="nothing"):
        model(tmp_path).score(Target.parse("pkg/busy.py::nothing"))


# --- integration and end to end: real git history mined by churn.py ---


@pytest.fixture
def mined_repo(tmp_path):
    """A git repo where busy.py takes many fix commits from several authors; returns (repo, churn.json)."""
    repo, work = tmp_path / "repo", tmp_path / "work"
    repo.mkdir()
    work.mkdir()
    shutil.copy(SCRIPTS / "attrs", work / "attrs")
    make_repo(repo)
    git = lambda *a, **env: subprocess.run(
        ["git", *a],
        cwd=repo,
        check=True,
        capture_output=True,
        env={**os.environ, **env},
    )
    git("init", "-q")
    git("add", ".")
    git(
        "commit",
        "-qm",
        "initial",
        GIT_AUTHOR_EMAIL="a@x",
        GIT_COMMITTER_EMAIL="a@x",
        GIT_AUTHOR_NAME="a",
        GIT_COMMITTER_NAME="a",
    )
    for i, author in enumerate(["a@x", "b@x", "c@x", "b@x"]):
        busy = repo / "pkg/busy.py"
        busy.write_text(
            busy.read_text().replace(f"return {3 + i} if", f"return {4 + i} if")
        )
        git(
            "commit",
            "-qam",
            f"fix: tangled case {i}",
            GIT_AUTHOR_EMAIL=author,
            GIT_COMMITTER_EMAIL=author,
            GIT_AUTHOR_NAME=author,
            GIT_COMMITTER_NAME=author,
        )
    subprocess.run(
        [sys.executable, str(SCRIPTS / "churn.py"), str(work)],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    return repo, work / "churn.json"


def test_churned_file_outscores_quiet_file(mined_repo):
    repo, churn_path = mined_repo
    m = RiskModel(repo, json.loads(churn_path.read_text()), [])
    busy = m.score(Target.parse("pkg/busy.py"))
    calm = m.score(Target.parse("pkg/calm.py"))
    assert busy["components"]["recent_churn"]["raw"] == 5
    assert busy["components"]["authors"]["raw"] == 3
    assert busy["components"]["fix_rate"]["raw"] == pytest.approx(0.8)
    assert busy["score"] > calm["score"]
    tangled = m.score(Target.parse("pkg/busy.py::Widget.tangled"))
    assert tangled["components"]["recent_churn"]["raw"] == 5
    helper = m.score(Target.parse("pkg/busy.py::helper"))
    assert helper["components"]["recent_churn"]["raw"] == 1
    widget = m.score(Target.parse("pkg/busy.py::Widget"))
    assert widget["components"]["recent_churn"]["raw"] == 5


def test_cli_scores_targets_as_json(mined_repo, tmp_path):
    repo, churn_path = mined_repo
    risks = tmp_path / "risks.toml"
    risks.write_text(
        '[[risk]]\ntarget = "pkg/calm.py"\nscore = 0.9\nreason = "GUI thread"\n'
    )
    out = subprocess.run(
        [
            sys.executable,
            "-m",
            "review_tools.risk",
            "--repo",
            str(repo),
            "--churn",
            str(churn_path),
            "--human-risks",
            str(risks),
            "pkg/busy.py::Widget.tangled",
            "pkg/calm.py",
        ],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "PYTHONPATH": str(REPO / "src")},
    )
    assert out.stderr == ""
    results = json.loads(out.stdout)
    assert [r["target"] for r in results] == [
        "pkg/busy.py::Widget.tangled",
        "pkg/calm.py",
    ]
    assert results[1]["score"] >= 0.9


def test_cli_reports_unknown_target_without_traceback(mined_repo):
    repo, churn_path = mined_repo
    out = subprocess.run(
        [
            sys.executable,
            "-m",
            "review_tools.risk",
            "--repo",
            str(repo),
            "--churn",
            str(churn_path),
            "pkg/busy.py::nothing",
        ],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": str(REPO / "src")},
    )
    assert out.returncode == 1
    assert "Traceback" not in out.stderr
    assert "nothing" in out.stderr
