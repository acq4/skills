# Performance review: 8e8ce05..9c90456 (src/review_tools/cost.py, tests/test_cost.py)

Lens: performance. Intent: "feat: add token-cost accounting for workflow agents".

Sizing assumptions (from the code): `run_usage` runs once per workflow run or sweep, as offline accounting, not on a hot path. It reads one journal (hundreds of rows at most) and one transcript per agent (dozens per run). Each transcript is a JSONL file of a few MB at most. User rows carrying tool results are the bulk of it.

Overall: the change does what it needs to at these sizes. Both readers stream line by line, so memory is bounded by the `seen` request-id set (a few hundred short strings). Each file is read once, in O(lines). There are no copies, no nested scans and no repeated passes.

### F1. Every transcript row is fully JSON-decoded, including large non-assistant rows that are then discarded

- **Where:** src/review_tools/cost.py:21-22
- **Scope:** in-diff
- **Problem:** `json.loads(line)` runs before the `type != "assistant"` check, so user and tool-result rows (the largest rows in a transcript) are parsed and thrown away. At a few MB per transcript and dozens of transcripts per run, this costs on the order of tens to hundreds of milliseconds per file and a second or two per run at most. It is a one-off offline step, so this is negligible.
- **Importance:** 1 — real but immaterial at this size and frequency; a substring pre-filter would add fragility (JSON spacing and key order) for no visible gain.
- **Action:** ignore
- **Solutions:**
  - **F1.1** Leave as is. If transcripts ever grow to hundreds of MB, skip lines that do not contain `"assistant"` before decoding, and verify against real transcripts first.

### Checked and not raised

- `path.exists()` runs in `run_usage` for every journal row, including non-"started" rows (cost.py:44-45). It is one stat call per row over a journal of at most hundreds of rows, which is microseconds in total.
- `run_usage` calls `transcript_usage` once per started agent and does not cache. Repeated labels would re-read a file, but each agent appears once in the journal, so there is no repeated work in practice.
