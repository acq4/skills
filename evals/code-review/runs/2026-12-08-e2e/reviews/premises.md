# Premises review: 8e8ce05..9c90456 (src/review_tools/cost.py, tests/test_cost.py)

Intent: "feat: add token-cost accounting for workflow agents".

Premises this change rests on:
- Transcript rows repeat per content block, so token counts must be deduplicated by `requestId`.
- Rows carry top-level `requestedModel` and `effort` fields.
- A workflow run directory holds `journal.jsonl` with `started` rows (`agentId`, `label`) and one `agent-<id>.jsonl` per agent.
- Labels are unique within a run.
- Every transcript is complete, well-formed JSONL.

I checked the first two against a real Claude Code session transcript in `~/.claude/projects`. The duplicate-row premise holds there: 685 assistant rows map to 308 request ids, duplicates have identical `output_tokens`, and no row lacks a `requestId`. `requestedModel` and `effort` are present. I found no real workflow-agent directory, so the journal premises are unchecked.

### F1. The journal contract and the label-uniqueness premise are asserted only by hand-built fixtures

- **Where:** src/review_tools/cost.py:40-47; tests/test_cost.py:41-76
- **Scope:** in-diff
- **Problem:** `run_usage` keys the result by `label`, so a second `started` row with the same label (retry, resumed run, same label for several agents) overwrites the earlier agent's usage without any signal. The per-row `key` field is ignored. The tests use journals the author wrote from an assumed format, so the premise can be wrong without a test failing. The cost is silently undercounted spend, in a tool whose only job is to report spend.
- **Importance:** 3 — wrong numbers would look plausible, and nothing enforces that labels are unique.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Ask whether labels are guaranteed unique per run. If so, add a test or a check that fails loudly on a repeated label; if not, key by agent id, or sum per label.
  - **F1.2** Add a test built from a real workflow run's journal and agent transcripts, which the repo's preference for real example data would favour over the synthetic fixtures.

### F2. A missing transcript is silently dropped, and the test pins that behaviour

- **Where:** src/review_tools/cost.py:44-46; tests/test_cost.py:70-76
- **Scope:** in-diff
- **Problem:** `run_usage` skips a `started` agent whose transcript file does not exist, and a test enshrines it. A wrong directory, or an agent that wrote nothing, gives `{}` or a partial result that is indistinguishable from a cheap run. The requirement "tolerate missing transcripts" buys little, since the one caller-visible effect is hidden undercounting.
- **Importance:** 2 — the weaker contract (report the agent with a missing marker, or raise) costs about the same code.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Include the agent in the result with a "no transcript" marker instead of omitting it.
  - **F2.2** Raise, and let the caller decide if a missing transcript is acceptable.

### F3. Strict whole-file parsing assumes a complete transcript

- **Where:** src/review_tools/cost.py:21-23, 43-44
- **Scope:** in-diff
- **Problem:** `json.loads` on every line means one truncated final line (an agent killed or still writing) raises and loses the whole run's accounting. If usage is read only after a run finishes, the premise holds and the strictness is fine. If it is read from a live or crashed run, which is plausible for cost tracking, it is not.
- **Importance:** 2 — depends on when this is called, and nothing in the repo calls it yet.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** State the post-run-only premise in the docstring, or tolerate a malformed trailing line.

### F4. "Cost" is tokens only, and nothing consumes it yet

- **Where:** src/review_tools/cost.py:1; src/review_tools/cost.py:15
- **Scope:** in-diff
- **Problem:** The intent says cost accounting, but the module reports token counts with no pricing, so a caller wanting money must supply a model price table. The sibling tools (`score`, `dataset`, `risk`) expose a `python -m` entry point and are documented in the README, whereas this one has no caller or entry point. Keeping tokens only is the cheaper contract, which is good. The risk is the name promising more than it delivers, and a reader mistaking the totals for spend, since cache reads and cache creation are priced very differently from input and output.
- **Importance:** 1 — a naming and expectation point rather than a defect.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Name it for what it is, for example `usage.py`, or note in the docstring that totals are tokens by class, not dollars.

### F5. Dedup keeps the first row per request and trusts that duplicates carry equal usage

- **Where:** src/review_tools/cost.py:23-25
- **Scope:** in-diff
- **Problem:** Counting each request once is the right requirement, and it is needed: without it totals would be about 2x too high on the transcript I checked. It holds there because duplicates have identical usage. The code would undercount if a transcript format ever streamed partial `output_tokens` across rows (first row wins). A row with no `requestId` would also collapse with every other such row into one request. The test uses identical duplicates, so it cannot tell "first wins" from "last wins" or "max wins".
- **Importance:** 1 — holds on current real data; the failure modes are speculative.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Keep the last or maximum usage per request, which is correct under both formats at no extra complexity.
