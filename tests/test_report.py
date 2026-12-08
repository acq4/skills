"""Tests for the sweep run report."""

import json
import pathlib
import subprocess
import sys

from review_tools.dataset import parse_dataset
from review_tools.report import build_report, config_ok, main, summary_table

REPO = pathlib.Path(__file__).resolve().parent.parent
PR652 = REPO / "data/code-review/pr-652-camera-suggestions.md"


def usage(model="claude-sonnet-5-5", effort="medium", output=10):
    return {
        "input": 1,
        "cache_creation": 2,
        "cache_read": 3,
        "output": output,
        "requests": 1,
        "models": [model],
        "efforts": [effort],
    }


def finding(matches):
    return {
        "id": "F1",
        "importance": 5,
        "difficulty": 2,
        "action": "fix",
        "solutions": [],
        "matches": [{"concern": c, "credit": 1} for c in matches],
    }


def write_run(tmp_path):
    for key, findings in [
        ("sonnet-medium-split-r1", [finding([17])]),
        ("opus-high-combined-r1", []),
    ]:
        (tmp_path / f"{key}.matches.json").write_text(
            json.dumps({"findings": findings})
        )
    return {
        "review:sonnet-medium-split-r1-correctness": usage(),
        "review:sonnet-medium-split-r1-code-health": usage(),
        "review:opus-high-combined-r1-all": usage("claude-sonnet-5-5", "high", 7),
    }


def dataset():
    return parse_dataset(PR652.read_text())


def test_scores_and_sums_usage_per_key(tmp_path):
    report = build_report(tmp_path, dataset(), write_run(tmp_path))
    assert set(report) == {"sonnet-medium-split-r1", "opus-high-combined-r1"}
    split = report["sonnet-medium-split-r1"]
    assert 17 not in split["scores"]["missed_must_catch"]
    assert split["usage"]["output"] == 20
    assert split["usage"]["requests"] == 2
    assert split["usage"]["models"] == ["claude-sonnet-5-5"]


def test_usage_prefix_does_not_cross_reps(tmp_path):
    (tmp_path / "opus-high-split-r1.matches.json").write_text('{"findings": []}')
    labels = {
        "review:opus-high-split-r1-correctness": usage(output=1),
        "review:opus-high-split-r10-correctness": usage(output=100),
    }
    report = build_report(tmp_path, dataset(), labels)
    assert report["opus-high-split-r1"]["usage"]["output"] == 1


def test_cli_writes_scores_and_summary(tmp_path):
    labels = write_run(tmp_path)
    transcripts = tmp_path / "tx"
    transcripts.mkdir()
    journal = []
    for i, (label, u) in enumerate(labels.items()):
        journal.append(json.dumps({"type": "started", "label": label, "agentId": i}))
        row = {
            "type": "assistant",
            "requestId": f"r{i}",
            "requestedModel": u["models"][0],
            "effort": u["efforts"][0],
            "message": {
                "usage": {
                    "input_tokens": 1,
                    "cache_creation_input_tokens": 2,
                    "cache_read_input_tokens": 3,
                    "output_tokens": u["output"],
                }
            },
        }
        (transcripts / f"agent-{i}.jsonl").write_text(json.dumps(row) + "\n")
    (transcripts / "journal.jsonl").write_text("\n".join(journal) + "\n")
    out = subprocess.run(
        [
            sys.executable,
            "-m",
            "review_tools.report",
            str(tmp_path),
            str(PR652),
            "--transcripts",
            str(transcripts),
        ],
        capture_output=True,
        text=True,
        check=True,
        env={"PYTHONPATH": str(REPO / "src")},
    )
    assert out.stderr == ""
    assert set(json.loads((tmp_path / "scores.json").read_text())) == {
        "sonnet-medium-split-r1",
        "opus-high-combined-r1",
    }
    summary = (tmp_path / "summary.md").read_text()
    print(summary)
    lines = summary.strip().splitlines()
    assert lines[0] == (
        "| key | recall | missed 5s | zero hits | over | under | sol. quality "
        "| imp. MAE | findings | output tok | input tok | config ok |"
    )
    rows = {line.split("|")[1].strip(): line for line in lines[2:]}
    assert set(rows) == {"sonnet-medium-split-r1", "opus-high-combined-r1"}
    assert rows["sonnet-medium-split-r1"].split("|")[-2].strip() == "yes"
    assert rows["sonnet-medium-split-r1"].split("|")[11].strip() == "12"
    assert rows["opus-high-combined-r1"].split("|")[-2].strip() == "no"


def test_without_usage_shows_unknowns(tmp_path):
    write_run(tmp_path)
    report = build_report(tmp_path, dataset(), {})
    assert report["opus-high-combined-r1"]["usage"] == {}


def test_summary_without_usage_renders_dashes(tmp_path):
    write_run(tmp_path)
    report = build_report(tmp_path, dataset(), {})
    for line in summary_table(report).splitlines()[2:]:
        cells = [c.strip() for c in line.strip("|").split("|")]
        assert cells[-3:-1] == ["—", "—"]
        assert cells[-1] == "?"


def test_config_ok_unknown_when_models_or_efforts_empty():
    empty_models = {"models": [], "efforts": ["medium"]}
    empty_efforts = {"models": ["claude-sonnet-5-5"], "efforts": []}
    assert config_ok("sonnet-medium-split-r1", empty_models) == "?"
    assert config_ok("sonnet-medium-split-r1", empty_efforts) == "?"


def test_main_reports_malformed_matches_file(tmp_path, capsys):
    (tmp_path / "bad-key.matches.json").write_text(json.dumps({"findings": [{}]}))
    assert main([str(tmp_path), str(PR652)]) == 1
    assert capsys.readouterr().err.startswith("error:")
