# Architecture review: 8e8ce05..9c90456 (src/review_tools/cost.py, tests/test_cost.py)

Intent: "feat: add token-cost accounting for workflow agents". Lens: architecture.

The change adds one self-contained module (`cost.py`, 47 lines) and its tests. It imports nothing from the other `review_tools` modules, and nothing imports it. The placement is fine. The findings below concern where knowledge of the transcript layout lives and what the module offers its callers.

### F1. The module has no caller or entry point, so its interface is unvalidated

- **Where:** src/review_tools/cost.py:38–47 (`run_usage`); compare src/review_tools/score.py:1–3 (module docstring and `python -m review_tools.score` entry point)
- **Scope:** in-diff
- **Problem:** `score.py` is a runnable step (argparse, JSON on stdout). `cost.py` has neither a CLI nor a consumer. Nothing in the repo (skills, evals, README) says who calls `run_usage`, with what directory, or what is done with the result. The return shape (`{label: {input, cache_creation, cache_read, output, requests, models, efforts}}`) is therefore fixed before any caller has pushed on it. For example, no caller yet needs per-model totals, a cost in money, or a grouping of labels such as `review:x` and `grade:x` by role. Whoever wires it up later will adapt either the caller or this shape.
- **Importance:** 2 — a new library function with no user yet is common; the cost is a likely follow-up reshape, not a defect.
- **Action:** log_friction
- **Solutions:**
  - **F1.1** Add a `python -m review_tools.cost TRANSCRIPT_DIR` entry point that prints the JSON, as `score.py` does, so the shape is exercised and the intended use is documented.
  - **F1.2** Leave as is and add the caller in the change that needs it.

### F2. Knowledge of the workflow journal and transcript layout is spread through one function, with no seam

- **Where:** src/review_tools/cost.py:41–46 (`run_usage`), src/review_tools/cost.py:20–29 (`transcript_usage`)
- **Scope:** in-diff
- **Problem:** `run_usage` hard-codes the on-disk layout of Claude Code workflow runs: `journal.jsonl`, `agent-<id>.jsonl`, the `started` row type, and the `agentId` and `label` fields. `transcript_usage` hard-codes the transcript row schema: `type == "assistant"`, `requestId`, `message.usage.*`, `requestedModel`, `effort`. Both are details of someone else's format and may change. Each function mixes reading the file, deciding what the format means, and aggregating. Changing the journal format means editing the same loop that decides how labels map to usage. A format change in the transcript means editing the aggregation loop. The tests are the only description of these formats, and they build the rows by hand, so nothing ties them to a real transcript.
- **Importance:** 2 — the module is 47 lines, so the cost of a change is small today. It grows if more fields or run layouts are added.
- **Action:** ignore
- **Solutions:**
  - **F2.1** Split reading from aggregating: one small generator that yields the normalised assistant requests (id, usage, model, effort) and one that yields `(label, transcript path)` from the journal. The aggregation then no longer sees raw rows.
  - **F2.2** Keep the structure and put the layout assumptions in the module docstring, so the coupling is stated.

### F3. Usage is keyed by `label` and returned as untyped dicts, so the module decides what a collision means

- **Where:** src/review_tools/cost.py:44–46 (`usage[row["label"]] = ...`), src/review_tools/cost.py:30–35 and 38 (return values)
- **Scope:** in-diff
- **Problem:** `run_usage` uses the journal's `label` as the identity of an agent. If two agents in a run share a label (a retry, a repetition of the same review, or the same label across reps), the later one silently replaces the earlier and its tokens drop out of the accounting. Whether labels are unique is a property of the workflow author's labelling, but this module enforces it by overwriting. The journal already carries `agentId`, which is the real identity. The results are plain dicts with string keys. `dataset.py` and `score.py` model their data with named types, and `FIELDS` is the only schema here. Callers must know the key names and cannot find them from a type.
- **Importance:** 3 — undercounting in a cost-accounting module is the failure that matters most here. The remedy is cheap now and costs more once callers depend on `{label: usage}`.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Key the result by `agentId` and carry the label as a field, leaving any grouping by label to the caller.
  - **F3.2** Keep the label key but raise on a duplicate label, so a collision is visible instead of lossy.
  - **F3.3** Return a small dataclass (for example `Usage` with named fields) in place of the bare dict, matching `dataset.py`.
