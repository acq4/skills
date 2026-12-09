# Maintainability review: 8e8ce05..9c90456 (src/review_tools/cost.py, tests/test_cost.py)

Intent: "feat: add token-cost accounting for workflow agents". Lens: maintainability. Reviewed exactly base..head; both files are new.

### F1. Journal rows that do not map to a transcript, and repeated labels, are dropped or overwritten silently

- **Where:** src/review_tools/cost.py:38-47
- **Scope:** in-diff
- **Problem:** `run_usage` omits an agent when its `agent-<id>.jsonl` is missing (cost.py:45), and `usage[row["label"]] = ...` overwrites an earlier agent that had the same label (cost.py:46). Neither case leaves any trace. Someone totalling a run's cost sees a smaller number and has no way to tell whether an agent made no calls, was never logged, or was shadowed by a label collision. The skip is covered by a test but is not explained anywhere, so a later reader cannot tell whether it is intended or an oversight. A `started` row with no `label` raises a bare `KeyError: 'label'`, so malformed input fails loudly in one place and quietly in the two above.
- **Importance:** 3 — the cost totals can be silently too low, and the code gives a debugger nothing to go on.
- **Action:** fix
- **Solutions:**
  - **F1.1** Log a warning (or collect and return the skipped agent ids) when a transcript is missing, and say in a one-line comment why that is tolerated.
  - **F1.2** Raise or warn on a duplicate label, or key the result by agent id and carry the label as a field.

### F2. Rows without a requestId are folded into one phantom request

- **Where:** src/review_tools/cost.py:22-24, 32
- **Scope:** in-diff
- **Problem:** `row.get("requestId")` returns `None` for rows that lack the key. The first such row is counted and `None` goes into `seen`. Every later row without an id is skipped as a "duplicate", and `len(seen)` includes the `None`. `requests` and the token totals are wrong in that case, and nothing flags it. A reader of the dedupe line will assume ids are always present.
- **Importance:** 2 — it only matters if the transcript format has id-less assistant rows, and the code does not say whether it does.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** If assistant rows always carry `requestId`, index it directly (`row["requestId"]`) so a violation fails loudly.
  - **F2.2** If they may lack it, decide explicitly whether to count them without deduping or to skip them, and test that choice.

### F3. The reason for deduplicating by requestId is stated only in a test name

- **Where:** src/review_tools/cost.py:22-24; tests/test_cost.py:28
- **Scope:** in-diff
- **Problem:** The code skips repeated `requestId`s, but nothing says why a transcript contains several rows per request (presumably one per content block, each repeating the request's usage). A maintainer who sees the `seen` set may "simplify" it away and double-count tokens, or may not realise the first row's usage is the one kept, which is only correct if repeated rows carry identical usage. That assumption is unchecked. The test uses identical duplicates, so it cannot detect a violation.
- **Importance:** 2 — a single line of rationale would remove the guesswork.
- **Action:** fix
- **Solutions:**
  - **F3.1** Add a one-line comment above the dedupe saying why rows repeat and that the first row's usage is taken as the request's usage.

### F4. A malformed or partially written line aborts the whole read with no file or line context

- **Where:** src/review_tools/cost.py:21, 43
- **Scope:** in-diff
- **Problem:** `json.loads(line)` raises `JSONDecodeError` that names neither the transcript nor the line number. Transcripts of an in-progress or interrupted run can end in a truncated line, and `run_usage` reads many files, so the person debugging has to find the broken file by hand. A blank trailing line fails the same way.
- **Importance:** 2 — it is loud, but the message does not say which file or line failed.
- **Action:** fix
- **Solutions:**
  - **F4.1** Catch `JSONDecodeError` and re-raise with the path and line number, or skip blank lines and warn on bad ones.

### F5. The functions have no docstrings and return plain `dict`s whose shape is documented only by the test

- **Where:** src/review_tools/cost.py:16, 38
- **Scope:** in-diff
- **Problem:** The module docstring is good, but `transcript_usage` returns `dict` and `run_usage` returns `dict[str, dict]`. The keys (`input`, `cache_creation`, `cache_read`, `output`, `requests`, `models`, `efforts`) can be learned only from the code body or the test. Callers must read the implementation to know that `models` and `efforts` are sorted lists with falsy values removed, and that `run_usage` is keyed by journal label. A `TypedDict` or dataclass would name the shape.
- **Importance:** 2 — small module, but every future caller depends on that shape.
- **Action:** fix
- **Solutions:**
  - **F5.1** Add a `TypedDict` for the usage record and use it in both signatures.
  - **F5.2** Add short docstrings stating what the result is keyed by and what is excluded.

### F6. `usage` means two different things in the two functions

- **Where:** src/review_tools/cost.py:25, 39
- **Scope:** in-diff
- **Problem:** In `transcript_usage`, `usage` is a message's raw API usage block. In `run_usage`, `usage` is the result mapping from label to summary. A reader moving between the two functions, or grepping for `usage`, can confuse the raw record with the aggregate. The module's own function names (`transcript_usage`, `run_usage`) use the word for the aggregate.
- **Importance:** 1 — mild, and each function is short.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Rename the inner one to `message_usage` or the outer one to `by_label`.
