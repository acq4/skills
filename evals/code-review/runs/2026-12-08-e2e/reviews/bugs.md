# Bugs review: feat: add token-cost accounting for workflow agents

Range: 8e8ce05..9c90456, paths src/review_tools/cost.py and tests/test_cost.py.
I traced the code by reading it. I also checked one real Claude Code transcript from ~/.claude/projects: duplicate-requestId rows there carried identical usage, so I did not raise the "first duplicate has partial usage" worry. Nothing else in src/ imports cost.py yet.

### F1. Agents that share a label overwrite each other, so their usage is silently dropped

- **Where:** src/review_tools/cost.py:44-46
- **Scope:** in-diff
- **Problem:** `usage[row["label"]] = ...` assigns, so a second `started` row with the same label replaces the first. This happens when a workflow retries or resumes an agent, or fans out several agents under one label such as `review:x`. The earlier agent's tokens vanish from the result with no warning, so the cost total is understated. This is a cost-accounting function, and the retries are the runs most likely to be expensive. Nothing tests this case.
- **Importance:** 4 — silent undercount of the number the module exists to produce
- **Action:** fix
- **Solutions:**
  - **F1.1** Accumulate per label: sum the token fields, sum `requests`, and union `models` and `efforts`.
  - **F1.2** Key the result by `agentId`, or return a list of `{label, agentId, ...}` entries, and leave aggregation to the caller.
  - **F1.3** Raise if a label repeats, so the problem is visible.

### F2. A `requestId` that is missing is treated as one shared request: usage is dropped and `requests` is off by one

- **Where:** src/review_tools/cost.py:22-24, 32
- **Scope:** in-diff
- **Problem:** `row.get("requestId")` returns `None` when the field is absent, for example on synthetic assistant rows such as API-error or interrupted-turn messages, or on older transcript formats. The first such row adds `None` to `seen`. Every later row without an id is skipped as a duplicate, so its usage is lost. `len(seen)` also counts the `None` entry as a request, so `requests` is wrong. Only the first row with no id is counted, and which one that is depends on file order. The dedup also hides real usage from rows that cannot be matched to anything.
- **Importance:** 3 — wrong totals only when ids are missing; I saw none in the sample transcript, but the failure is silent
- **Action:** fix
- **Solutions:**
  - **F2.1** Do not dedupe rows with no id: count their usage, and keep them out of `seen` or count them separately.
  - **F2.2** Skip rows with no id, and say so in the contract if that is the intent.

### F3. One malformed or truncated transcript line aborts the whole run

- **Where:** src/review_tools/cost.py:21, 43
- **Scope:** in-diff
- **Problem:** `json.loads(line)` has no guard. A transcript that is being written while read ends in a partial JSON line, which is likely when costing a run in progress. A blank line does the same. Either raises `JSONDecodeError` out of `transcript_usage`, and `run_usage` lets it propagate, so one bad file loses the usage for every agent in the run. Elsewhere the code skips agents whose transcripts are missing, so tolerating bad input is not applied evenly.
- **Importance:** 3 — fails loudly rather than wrongly, but one bad line costs the whole report
- **Action:** fix
- **Solutions:**
  - **F3.1** Skip blank lines, and tolerate a bad final line only. Raise on bad lines elsewhere.
  - **F3.2** Catch `JSONDecodeError` per file in `run_usage` and report which agent failed.

### F4. Null or missing nested fields raise instead of defaulting

- **Where:** src/review_tools/cost.py:25-27, 46
- **Scope:** in-diff
- **Problem:** `row.get("message", {})` returns `None` if `message` is present but null, and `usage.get(field, 0)` returns `None` if a token field is null. The first case raises `AttributeError` and the second raises `TypeError` on `+=`. In `run_usage`, a `started` row with no `label` raises `KeyError` (the `agentId` is read with `.get`, `label` is not). A missing `journal.jsonl` raises `FileNotFoundError`. All of these bring down the whole call. I have no evidence that real transcripts contain nulls, so this is a hardening point.
- **Importance:** 2 — only on malformed or unusual input
- **Action:** ignore
- **Solutions:**
  - **F4.1** Use `(row.get("message") or {})` and `usage.get(field) or 0`, and use `row.get("label")` with a skip or an explicit error.

### F5. Tests omit the cases above

- **Where:** tests/test_cost.py
- **Scope:** in-diff
- **Problem:** There are no tests for a repeated label (F1), rows without `requestId` (F2), or malformed lines (F3). The tests also never use agents whose `started` row has an `agentId` that does not match `agent-<id>.jsonl`. The skip-missing-transcript test is the only error-path test.
- **Importance:** 2 — covered by whichever of F1-F3 get fixed
- **Action:** fix
- **Solutions:**
  - **F5.1** Add one test per fixed behavior.
