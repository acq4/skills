"""Token usage of Claude Code workflow agents, read from their transcripts."""

from __future__ import annotations

import json
import pathlib

FIELDS = {
    "input": "input_tokens",
    "cache_creation": "cache_creation_input_tokens",
    "cache_read": "cache_read_input_tokens",
    "output": "output_tokens",
}


def transcript_usage(path) -> dict:
    totals = dict.fromkeys(FIELDS, 0)
    seen, models, efforts = set(), set(), set()
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            row = json.loads(line)
            if row.get("type") != "assistant" or row.get("requestId") in seen:
                continue
            seen.add(row.get("requestId"))
            usage = row.get("message", {}).get("usage", {})
            for name, field in FIELDS.items():
                totals[name] += usage.get(field, 0)
            models.add(row.get("requestedModel"))
            efforts.add(row.get("effort"))
    return {
        **totals,
        "requests": len(seen),
        "models": sorted(m for m in models if m),
        "efforts": sorted(e for e in efforts if e),
    }


def run_usage(transcript_dir) -> dict[str, dict]:
    root = pathlib.Path(transcript_dir)
    usage = {}
    with open(root / "journal.jsonl", encoding="utf-8") as fh:
        for line in fh:
            row = json.loads(line)
            path = root / f"agent-{row.get('agentId')}.jsonl"
            if row.get("type") == "started" and path.exists():
                usage[row["label"]] = transcript_usage(path)
    return usage
