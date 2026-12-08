"""Tests for token-cost accounting over workflow agent transcripts."""

import json

from review_tools.cost import run_usage, transcript_usage


def assistant(request, out, model="claude-opus-5-5", effort="high"):
    usage = {
        "input_tokens": 2,
        "cache_creation_input_tokens": 100,
        "cache_read_input_tokens": 1000,
        "output_tokens": out,
    }
    return {
        "type": "assistant",
        "requestId": request,
        "requestedModel": model,
        "effort": effort,
        "message": {"role": "assistant", "usage": usage},
    }


def write_jsonl(path, rows):
    path.write_text("".join(json.dumps(r) + "\n" for r in rows))


def test_transcript_usage_counts_each_request_once(tmp_path):
    path = tmp_path / "agent-a1.jsonl"
    write_jsonl(
        path,
        [
            {"type": "user"},
            assistant("r1", 30),
            assistant("r1", 30),
            assistant("r2", 5),
        ],
    )
    assert transcript_usage(path) == {
        "input": 4,
        "cache_creation": 200,
        "cache_read": 2000,
        "output": 35,
        "requests": 2,
        "models": ["claude-opus-5-5"],
        "efforts": ["high"],
    }


def test_run_usage_maps_labels_through_the_journal(tmp_path):
    write_jsonl(
        tmp_path / "journal.jsonl",
        [
            {"type": "launched"},
            {"type": "started", "agentId": "a1", "label": "review:x", "key": "k1"},
            {"type": "started", "agentId": "a2", "label": "grade:x", "key": "k2"},
            {"type": "result", "agentId": "a1", "key": "k1", "result": "ok"},
        ],
    )
    write_jsonl(
        tmp_path / "agent-a1.jsonl",
        [assistant("r1", 7, "claude-sonnet-5-5", "medium")],
    )
    write_jsonl(tmp_path / "agent-a2.jsonl", [assistant("r9", 9)])
    usage = run_usage(tmp_path)
    assert usage["review:x"]["output"] == 7
    assert usage["review:x"]["models"] == ["claude-sonnet-5-5"]
    assert usage["grade:x"]["efforts"] == ["high"]


def test_run_usage_skips_agents_without_transcripts(tmp_path):
    write_jsonl(
        tmp_path / "journal.jsonl",
        [{"type": "started", "agentId": "gone", "label": "review:y"}],
    )
    assert run_usage(tmp_path) == {}
