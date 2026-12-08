"""Tests for the edit-risk map's churn miner."""

import importlib.util
import os
import pathlib
import shutil
import subprocess
import sys
import textwrap
import warnings

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
SCRIPTS = REPO / "data/code-review/acq4-edit-risk-map-scripts"
_spec = importlib.util.spec_from_file_location("churn", SCRIPTS / "churn.py")
churn = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(churn)

SOURCE = textwrap.dedent("""\
    import os


    class A:
        x = 1

        def __init__(self):
            def inner():
                return 2
            self.y = inner()

        @property
        async def prop(self):
            return 3

        class Inner:
            def m(self):
                return 4


    if os.name:
        def helper():
            return 5
    """)
A = ("A", "class")


def scope_at(source, text):
    """The scope chain of the first line of `source` containing `text`."""
    lines = source.split("\n")
    lineno = next(i for i, line in enumerate(lines, 1) if text in line)
    return churn.line_scopes(source)[lineno]


# --- unit ---


@pytest.mark.parametrize(
    "text, chain",
    [
        ("import os", ()),
        ("x = 1", (A,)),
        ("self.y = inner()", (A, ("A.__init__", "def"))),
        ("return 2", (A, ("A.__init__", "def"))),
        ("@property", (A, ("A.prop", "def"))),
        ("return 3", (A, ("A.prop", "def"))),
        ("return 4", (A, ("A.Inner", "class"), ("A.Inner.m", "def"))),
        ("return 5", (("helper", "def"),)),
    ],
)
def test_line_scopes(text, chain):
    assert scope_at(SOURCE, text) == chain


def test_line_scopes_is_silent_about_invalid_escapes_in_old_source():
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert churn.line_scopes('def f():\n    return "\\d+"\n')[2] == (("f", "def"),)
    assert caught == []


def test_line_scopes_falls_back_to_indentation_for_python2():
    py2 = "class A:\n    def m(self):\n        print 'hi'\n\n    y = 2\n\ndef f():\n    def g():\n        exec 'x'\n"
    assert scope_at(py2, "print") == (A, ("A.m", "def"))
    assert scope_at(py2, "y = 2") == (A,)
    assert scope_at(py2, "exec") == (("f", "def"),)


# --- integration: real git history ---

TWO_INITS = textwrap.dedent("""\
    class A:
        def __init__(self):
            self.a = 0


    class B:
        def __init__(self):
            self.b = 0

        def other(self):
            return 0
    """)


@pytest.fixture
def mined(tmp_path):
    repo, work = tmp_path / "repo", tmp_path / "work"
    repo.mkdir()
    work.mkdir()
    shutil.copy(SCRIPTS / "attrs", work / "attrs")
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "a",
        "GIT_AUTHOR_EMAIL": "a@x",
        "GIT_COMMITTER_NAME": "a",
        "GIT_COMMITTER_EMAIL": "a@x",
    }
    git = lambda *a: subprocess.run(
        ["git", *a], cwd=repo, check=True, capture_output=True, env=env
    )
    x = repo / "x.py"

    def commit(text, message):
        x.write_text(text)
        git("add", ".")
        git("commit", "-qm", message)

    git("init", "-q")
    commit("class A:\n    def __init__(self):\n        print 'old'\n", "python 2 era")
    commit(TWO_INITS, "rewrite")
    text = TWO_INITS
    for i in (1, 2):
        text = text.replace(f"self.b = {i - 1}", f"self.b = {i}")
        commit(text, f"fix: b {i}")
    text = text.replace("self.b = 2", "self.b = 3").replace("return 0", "return 1")
    commit(text, "both B methods")
    commit(text.replace("        return 1\n", ""), "delete a line")
    cwd = os.getcwd()
    os.chdir(repo)
    try:
        return churn.mine(str(work))
    finally:
        os.chdir(cwd)


def test_same_named_methods_are_kept_apart(mined):
    funcs = mined["funcs"]
    assert funcs["x.py::A.__init__"]["commits"] == 2
    assert funcs["x.py::B.__init__"]["commits"] == 4
    assert funcs["x.py::B.__init__"]["fix"] == 2
    assert "x.py::__init__" not in funcs


def test_class_counts_each_commit_once(mined):
    classes = mined["classes"]
    assert classes["x.py::B"]["commits"] == 5
    assert classes["x.py::A"]["commits"] == 2


def test_deletion_only_hunk_goes_to_its_enclosing_def(mined):
    assert mined["funcs"]["x.py::B.other"]["commits"] == 3


def test_command_line_writes_churn_json(tmp_path):
    repo, work = tmp_path / "repo", tmp_path / "work"
    repo.mkdir()
    work.mkdir()
    shutil.copy(SCRIPTS / "attrs", work / "attrs")
    (repo / "x.py").write_text(TWO_INITS)
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "a",
        "GIT_AUTHOR_EMAIL": "a@x",
        "GIT_COMMITTER_NAME": "a",
        "GIT_COMMITTER_EMAIL": "a@x",
    }
    for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "initial"]):
        subprocess.run(
            ["git", *args], cwd=repo, check=True, capture_output=True, env=env
        )
    out = subprocess.run(
        [sys.executable, str(SCRIPTS / "churn.py"), str(work)],
        cwd=repo,
        check=True,
        capture_output=True,
        text=True,
    )
    assert out.stderr == ""
    assert (work / "churn.json").exists()
