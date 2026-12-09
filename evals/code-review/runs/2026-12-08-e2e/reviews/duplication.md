# Duplication review: 8e8ce05..9c90456 (src/review_tools/cost.py, tests/test_cost.py)

Intent: "feat: add token-cost accounting for workflow agents"

Searched the rest of the tree (src, tests, evals, skills, data, README) for existing code reading JSONL transcripts, summing token usage, or handling journals, agent ids, `requestId`, or model/effort fields. Nothing outside the change covers this, so the change repeats no existing logic. Two small internal repetitions are listed below.

### F1. The JSONL read-and-parse loop is written twice in one file

- **Where:** src/review_tools/cost.py:19-21, src/review_tools/cost.py:41-43
- **Scope:** in-diff
- **Problem:** `transcript_usage` and `run_usage` each open a file with `encoding="utf-8"` and run `json.loads` on every line. Neither skips blank lines or tolerates a truncated last line, which is the usual state of a transcript still being written. If either loop is made tolerant, the other has to be changed to match by hand, or the two readers will treat the same kind of file differently. With only two copies in a 47-line module, the cost is small.
- **Importance:** 2 — real but tiny; it matters only if a third reader appears or one loop gains tolerance.
- **Action:** ignore
- **Solutions:**
  - **F1.1** Add a small `_read_jsonl(path)` generator and use it in both functions. Do this only if a third reader or malformed-line handling is added.

### F2. The result keys and the source field names live in three places

- **Where:** src/review_tools/cost.py:8-13, src/review_tools/cost.py:30-35, tests/test_cost.py:9-14, tests/test_cost.py:39-47
- **Scope:** in-diff
- **Problem:** `FIELDS` is the single mapping from short names (`input`, `cache_creation`, `cache_read`, `output`) to transcript field names, and `transcript_usage` builds its totals from it. The test fixture re-types the four transcript field names as literals, and the expected dict re-types the four short names. Adding or renaming a token field in `FIELDS` fails the exact-equality test loudly, so drift gets caught. That makes this a deliberate test-side restatement, not a hazard. The `"requests"`, `"models"` and `"efforts"` keys are written once, in the return dict.
- **Importance:** 1 — the exact-match test catches any drift; noticing it is enough.
- **Action:** ignore
- **Solutions:**
  - **F2.1** None needed. Tests should keep stating expected values literally rather than deriving them from `FIELDS`.

### F3. The transcript layout (`journal.jsonl`, `agent-<id>.jsonl`, `started` rows) is stated only here and in the test

- **Where:** src/review_tools/cost.py:41-45, tests/test_cost.py:50-76
- **Scope:** in-diff
- **Problem:** The file names and row shapes of a workflow run's transcript directory are recorded only as string literals in `run_usage`. The test fixtures repeat the same literals. There is no other producer or consumer in the repo, since the workflow runtime writes these files outside it, so there is no second in-repo rule to drift from. If the runtime's layout changes, `run_usage` and the test fixtures would still agree with each other and pass while no longer matching real transcripts. This is a fixture-realism risk, not duplication in the code.
- **Importance:** 1 — one real copy and one test copy; nothing in the repo can contradict them.
- **Action:** ignore
- **Solutions:**
  - **F3.1** If this becomes a maintained interface, give the layout a name (for example `JOURNAL = "journal.jsonl"`, an `agent_path(root, agent_id)` helper) and note its source in the module docstring.

## Summary

No finding rises above importance 2. The change is not a copy of existing code, and its tests restate expected values deliberately. If anything is acted on, the shared line reader in F1.1 is the only one with a concrete payoff, and only if the module grows.
