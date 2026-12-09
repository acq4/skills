# Tests lens: token-cost accounting (base 8e8ce05..head 9c90456)

Scope: `src/review_tools/cost.py`, `tests/test_cost.py`. The 3 tests pass (3 passed). I read them and then probed the code with a throwaway script (outside the worktree) to see which edge behaviours the tests would not notice.

What is covered and would fail if broken: summing the four token fields, the same-requestId de-duplication (identical duplicate rows), `requests` count, model/effort collection, ignoring non-assistant rows, journal label -> transcript mapping, ignoring non-`started` journal rows, and skipping agents with no transcript file.

### F1. The de-duplication test cannot tell first-seen from last-seen, and the code keeps the first

- **Where:** tests/test_cost.py:75-94 (duplicates are identical, `r1` x2 with 30 output tokens); src/review_tools/cost.py:22-27
- **Scope:** in-diff
- **Problem:** The only reason to de-duplicate by requestId is that one API request is written as several transcript rows (typically streaming/partial rows). If those rows carry different cumulative `output_tokens`, the code counts only the first (probe: rows `r` with output 1 then 50 gives output 1). The test uses two identical rows, so it passes whether the implementation keeps the first, the last, or the max. A wrong choice would silently under- or over-count cost for every agent, and no test would notice. Whether the real transcripts differ between duplicates is not something the tests establish either.
- **Importance:** 4 - this is the central accounting rule of the feature, and its test is insensitive to the one thing that matters.
- **Action:** fix
- **Solutions:**
  - **F1.1** Add a test with duplicate rows of differing usage, taken from a real transcript, asserting the intended winner (last or max), and change the code if the expectation differs from first-seen.

### F2. Rows without a requestId all collapse into one request, untested

- **Where:** src/review_tools/cost.py:22-24, 32; tests/test_cost.py (no case)
- **Scope:** in-diff
- **Problem:** `row.get("requestId")` returns None for a missing id, and None goes into `seen`, so every id-less assistant row after the first is dropped and `requests` counts the group as 1 (probe: rows with output 5 and 7 and no requestId give output 5, requests 1). No test fixes the intended behaviour (count each, or reject), so a change either way goes unnoticed.
- **Importance:** 3 - silent undercount on an input shape the tests never exercise.
- **Action:** fix
- **Solutions:**
  - **F2.1** Add a test for assistant rows with no requestId that states the intended result, and make the code match.

### F3. Missing or null fields and bad input have no tests

- **Where:** src/review_tools/cost.py:25, 28-29, 41-46; tests/test_cost.py
- **Scope:** in-diff
- **Problem:** Untested and each could break unnoticed:
  - `usage` present but null raises AttributeError (probe), while a missing `usage` key is tolerated by the `{}` default; no test pins either.
  - Rows with no `requestedModel`/`effort` are filtered by `if m` / `if e`; the tests always supply both, so the filtering (and the empty-list result) is unexercised.
  - A journal "started" row with no `agentId` becomes the path `agent-None.jsonl`; a test would show it is skipped, but none exists.
  - Blank lines in either JSONL file would make `json.loads` raise; no test states whether that is acceptable.
- **Importance:** 2 - mostly robustness corners; worth a test only for the model/effort filter, which is intended behaviour.
- **Action:** fix
- **Solutions:**
  - **F3.1** Add one test with an assistant row lacking model, effort and usage, asserting empty `models`/`efforts` and zero tokens.
  - **F3.2** Decide whether null usage and blank lines should be tolerated; if so, test it, otherwise leave as is.

### F4. Repeated journal label overwrites earlier usage, untested

- **Where:** src/review_tools/cost.py:45-46; tests/test_cost.py:97-123
- **Scope:** in-diff
- **Problem:** `usage[row["label"]] = ...` means that if two agents started under the same label (a retry or re-run), only the last survives and the earlier agent's tokens vanish from the total (probe: two agents labelled L, result holds only the second). Either that is intended (latest attempt wins) or cost is being dropped; the tests do not say, and the labels in tests are all unique.
- **Importance:** 3 - for cost accounting, dropped spend is the failure mode that matters, and nothing would flag it.
- **Action:** ask_human
- **Solutions:**
  - **F4.1** Confirm intended behaviour for retried labels, then add a test (sum, latest-wins, or key by label+agentId) matching it.

### F5. Weaker points in the existing tests

- **Where:** tests/test_cost.py:113-115, 118-123
- **Scope:** in-diff
- **Problem:** The run test asserts one field per agent (`output`, `models`, `efforts`), not that the whole `transcript_usage` result is carried through; that is fine only because `run_usage` delegates directly. The missing-transcript test also omits `label` collisions and a "started" row alongside a present one, so it does not show that a skipped agent leaves the others intact.
- **Importance:** 1 - fine to notice; not worth changing.
- **Action:** ignore
- **Solutions:**
  - **F5.1** None needed.
