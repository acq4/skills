# Code review: 8e8ce05..9c90456

- Change: base 8e8ce05548fe161ae78d83b51ec60d283c802cf5d17e710a9c554d32dbf3960f, head 9c90456802cbc9963b39e2e2895e6c9a6a5a8adf982f5bec6629f27d8263551b ("feat: add token-cost accounting for workflow agents")
- Lenses: bugs, tests, performance, simplicity, duplication, architecture, premises, maintainability
- Reviewers: sonnet, high effort (row 5; no expected Difficulty given). Estimator: sonnet, medium effort; no churn data, so no risk lookup.
- Failed reviewers: none (8 of 8 wrote reports).

### F1. Agents that share a label overwrite each other, so their usage is silently dropped

- **Where:** src/review_tools/cost.py:38-47; tests/test_cost.py:97-123
- **Scope:** in-diff
- **Problem:** `usage[row["label"]] = ...` assigns, so a second `started` row with the same label (a retry, a resumed run, or several agents under one label) replaces the first and its tokens vanish with no warning. The journal already carries `agentId`, the real identity. All test labels are unique, so nothing pins the intended behaviour. (bugs F1, tests F4, architecture F3, premises F1, maintainability F1)
- **Importance:** 4
- **Difficulty:** 2 — small change, but the intended retry semantics need choosing and a test
- **Action:** fix
- **Solutions:**
  - **F1.1** Accumulate per label: sum the token fields and `requests`, union `models` and `efforts`.
  - **F1.2** Key the result by `agentId` (or return a list of `{label, agentId, ...}`) and leave grouping to the caller.
    - **Effort:** 2 — changes the return shape and the test
  - **F1.3** Raise if a label repeats, so a collision is visible.
  - **F1.4** Confirm the intended behaviour for retried labels, then add a test (sum, latest-wins, or key by agent id) that matches it.
  - **F1.5** Add a test built from a real workflow run's journal and agent transcripts.
    - **Effort:** 3 — needs a real workflow run's journal and transcripts as fixtures
  - **F1.6** Return a small dataclass in place of the bare dict.
    - **Effort:** 2 — new dataclass and updated test

### F2. De-duplication keeps the first row per request, and its test cannot tell first from last or max

- **Where:** src/review_tools/cost.py:22-27; tests/test_cost.py:75-94
- **Scope:** in-diff
- **Problem:** Rows with a repeated `requestId` are skipped, so only the first row's usage counts. That is correct only if repeated rows carry identical usage; rows streaming cumulative `output_tokens` would be undercounted. The test uses identical duplicates, so it passes for first-, last- or max-wins, and nothing in the code says why rows repeat. On the transcript checked, duplicates were identical. (tests F1, premises F5, maintainability F3)
- **Importance:** 4
- **Difficulty:** 2 — needs a real-transcript test and possibly a changed winner rule
- **Action:** fix
- **Solutions:**
  - **F2.1** Add a test with duplicate rows of differing usage, taken from a real transcript, asserting the intended winner, and change the code if it differs from first-seen.
    - **Effort:** 3 — needs sourcing real transcripts with differing duplicates
  - **F2.2** Keep the last or maximum usage per request, correct under both formats.
  - **F2.3** Add a one-line comment saying why rows repeat and which row's usage is kept.

### F3. Rows without a `requestId` collapse into one phantom request

- **Where:** src/review_tools/cost.py:22-24, 32
- **Scope:** in-diff
- **Problem:** `row.get("requestId")` is `None` for a missing id; the first such row puts `None` in `seen`, every later id-less row is skipped as a duplicate, and `requests` counts the group as one. A probe with outputs 5 and 7 and no ids gave output 5, requests 1. No test states the intended behaviour. (bugs F2, tests F2, maintainability F2)
- **Importance:** 3
- **Difficulty:** 1 — skip dedupe for id-less rows plus a test, from instructions
- **Action:** fix
- **Solutions:**
  - **F3.1** Do not dedupe rows with no id: count their usage, and keep them out of `seen`.
  - **F3.2** Skip id-less rows and say so in the contract.
  - **F3.3** If assistant rows always carry `requestId`, index it directly so a violation fails loudly.
  - **F3.4** Add a test for id-less rows that states the intended result.

### F4. One malformed, blank or truncated line aborts the whole run, with no file or line named

- **Where:** src/review_tools/cost.py:19-23, 41-44
- **Scope:** in-diff
- **Problem:** `json.loads(line)` is unguarded in both readers. A transcript still being written ends in a partial line, and a blank line fails the same way; the `JSONDecodeError` propagates out of `run_usage`, losing every agent's usage, and names neither the file nor the line. Missing transcripts are skipped, so tolerance is uneven. (bugs F3, premises F3, maintainability F4)
- **Importance:** 3
- **Difficulty:** 1 — guard json.loads in a helper; behaviour choice is small
- **Action:** fix
- **Solutions:**
  - **F4.1** Skip blank lines and tolerate a bad final line only; raise on bad lines elsewhere.
    - **Effort:** 2 — distinguishing the final line from earlier lines needs care
  - **F4.2** Catch `JSONDecodeError` per file in `run_usage` and report which agent failed.
  - **F4.3** State the post-run-only premise in the docstring.
  - **F4.4** Re-raise with the path and line number.

### F5. A missing transcript is silently dropped, and a test pins that

- **Where:** src/review_tools/cost.py:44-46; tests/test_cost.py:70-76
- **Scope:** in-diff
- **Problem:** A `started` agent whose transcript does not exist is omitted, so a wrong directory or an agent that wrote nothing gives a result indistinguishable from a cheap run. (premises F2, maintainability F1)
- **Importance:** 2
- **Difficulty:** 5 — whether a missing transcript is an error, marker or warning is a policy decision for a person
- **Action:** ask_human
- **Solutions:**
  - **F5.1** Include the agent with a "no transcript" marker instead of omitting it.
  - **F5.2** Raise, and let the caller decide.
  - **F5.3** Warn (or return the skipped agent ids) and say in one line why it is tolerated.
    - **Effort:** 2 — needs return shape change or logging

### F6. Null or missing nested fields raise or go untested

- **Where:** src/review_tools/cost.py:25-29, 41-46
- **Scope:** in-diff
- **Problem:** `row.get("message", {})` is `None` when `message` is null (AttributeError); a null token field raises TypeError on `+=`; a `started` row with no `label` raises KeyError while a missing `agentId` becomes `agent-None.jsonl`. The `if m` / `if e` filtering of missing model/effort is intended behaviour but never exercised. (bugs F4, tests F3)
- **Importance:** 2
- **Difficulty:** 1 — two `or` guards and one test
- **Action:** ignore
- **Solutions:**
  - **F6.1** Use `(row.get("message") or {})` and `usage.get(field) or 0`, and read `label` with `.get` plus a skip or explicit error.
  - **F6.2** Add one test with an assistant row lacking model, effort and usage, asserting empty `models`/`efforts` and zero tokens.

### F7. Tests omit the failure cases above

- **Where:** tests/test_cost.py
- **Scope:** in-diff
- **Problem:** No tests for a repeated label, id-less rows or malformed lines, nor for a `started` row whose `agentId` does not match a transcript file. (bugs F5)
- **Importance:** 2
- **Difficulty:** 1 — one small test per behaviour already described
- **Action:** fix
- **Solutions:**
  - **F7.1** Add one test per fixed behaviour.

### F8. `run_usage` builds a path and stats it for rows it then ignores

- **Where:** src/review_tools/cost.py:43-46
- **Scope:** in-diff
- **Problem:** The path is built for every journal row before the `type == "started"` test, and `.get`/`[]` are mixed (`agentId` via `.get`, interpolated as "None"; `label` indexed). (simplicity F1)
- **Importance:** 2
- **Difficulty:** 0 — reorder two lines in the loop
- **Action:** fix
- **Solutions:**
  - **F8.1** Filter first (`if row.get("type") != "started": continue`), then index `row['agentId']` and `row["label"]` directly.

### F9. The JSONL read-and-parse loop is written twice

- **Where:** src/review_tools/cost.py:19-21, 41-43
- **Scope:** in-diff
- **Problem:** Both functions open a file and `json.loads` each line; if one gains tolerance for blank or truncated lines the other must be changed by hand. (duplication F1)
- **Importance:** 2
- **Difficulty:** 1 — extract a small generator used by both readers
- **Action:** ignore
- **Solutions:**
  - **F9.1** Add a small `_read_jsonl(path)` generator used by both, if a third reader or malformed-line handling is added.

### F10. The module has no caller or entry point

- **Where:** src/review_tools/cost.py:38-47
- **Scope:** in-diff
- **Problem:** Sibling modules expose `python -m` entry points; `cost.py` has neither a CLI nor a consumer, so its return shape is fixed before any caller has pushed on it. (architecture F1)
- **Importance:** 2
- **Difficulty:** 2 — adding an entry point, shape is not yet pushed by a caller
- **Action:** log_friction
- **Solutions:**
  - **F10.1** Add a `python -m review_tools.cost TRANSCRIPT_DIR` entry point that prints JSON.
  - **F10.2** Leave it and add the caller in the change that needs it.

### F11. Knowledge of the journal and transcript layout is hard-coded through the functions, with no seam

- **Where:** src/review_tools/cost.py:20-29, 41-46; tests/test_cost.py:50-76
- **Scope:** in-diff
- **Problem:** `journal.jsonl`, `agent-<id>.jsonl`, the `started` row, and the transcript row schema are someone else's format, written as literals inside the aggregation loops; the hand-built fixtures repeat the same literals, so a runtime layout change would leave code and tests agreeing with each other but not with real transcripts. (architecture F2, duplication F3)
- **Importance:** 2
- **Difficulty:** 3 — splitting reading from aggregating reshapes both functions and tests
- **Action:** ignore
- **Solutions:**
  - **F11.1** Split reading from aggregating: one generator yields normalised requests, another yields `(label, transcript path)`.
    - **Effort:** 3 — restructures both functions and tests
  - **F11.2** Keep the structure and state the layout assumptions in the module docstring.
  - **F11.3** Name the layout (`JOURNAL`, an `agent_path(root, agent_id)` helper) if it becomes a maintained interface.

### F12. The functions have no docstrings and return plain dicts

- **Where:** src/review_tools/cost.py:16, 38
- **Scope:** in-diff
- **Problem:** The result keys, the sorting and filtering of `models`/`efforts`, and the label keying can be learned only from the body or the test. (maintainability F5)
- **Importance:** 2
- **Difficulty:** 1 — docstrings and a TypedDict
- **Action:** fix
- **Solutions:**
  - **F12.1** Add a `TypedDict` for the usage record.
  - **F12.2** Add short docstrings stating what the result is keyed by and what is excluded.

### F13. Defensive defaults on transcript fields are not shown to be needed

- **Where:** src/review_tools/cost.py:22-27
- **Scope:** in-diff
- **Problem:** The `.get(..., default)` calls make the loop tolerate rows of any shape, silently counting zeros, where indexing would fail loudly. (simplicity F2)
- **Importance:** 1
- **Difficulty:** 1 — index fields directly, but needs confirming the schema guarantees them
- **Action:** ignore
- **Solutions:**
  - **F13.1** If assistant rows always have these fields, index them directly.
  - **F13.2** Otherwise keep as is.

### F14. Result keys and source field names are restated in the tests

- **Where:** src/review_tools/cost.py:8-13, 30-35; tests/test_cost.py:9-14, 39-47
- **Scope:** in-diff
- **Problem:** The fixture and expected dict re-type the field names; the exact-equality test catches drift, so this is a deliberate restatement. (duplication F2)
- **Importance:** 1
- **Difficulty:** 0 — no change needed
- **Action:** ignore
- **Solutions:**
  - **F14.1** None needed.

### F15. "Cost" is token counts only

- **Where:** src/review_tools/cost.py:1, 15
- **Scope:** in-diff
- **Problem:** The module reports tokens by class, not money, and cache tokens are priced very differently; the name promises more. (premises F4)
- **Importance:** 1
- **Difficulty:** 0 — docstring note or rename
- **Action:** ignore
- **Solutions:**
  - **F15.1** Name it for what it is, or note in the docstring that totals are tokens, not dollars.

### F16. `usage` means two things in the two functions

- **Where:** src/review_tools/cost.py:25, 39
- **Scope:** in-diff
- **Problem:** A raw API usage block in one, the label-to-summary result in the other. (maintainability F6)
- **Importance:** 1
- **Difficulty:** 0 — rename one variable
- **Action:** ignore
- **Solutions:**
  - **F16.1** Rename one (`message_usage` or `by_label`).

### F17. Every transcript row is fully decoded, including large rows then discarded

- **Where:** src/review_tools/cost.py:21-22
- **Scope:** in-diff
- **Problem:** `json.loads` runs before the `type` check; negligible for an offline step at current sizes. (performance F1)
- **Importance:** 1
- **Difficulty:** 0 — no change needed
- **Action:** ignore
- **Solutions:**
  - **F17.1** Leave as is.

### F18. The run test asserts one field per agent

- **Where:** tests/test_cost.py:113-123
- **Scope:** in-diff
- **Problem:** Fine because `run_usage` delegates directly; the missing-transcript test does not show other agents stay intact. (tests F5)
- **Importance:** 1
- **Difficulty:** 0 — no change needed
- **Action:** ignore
- **Solutions:**
  - **F18.1** None needed.
