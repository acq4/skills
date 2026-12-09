# End-to-end run of the code-review entry skill

One run of `skills/code-review/SKILL.md` as of `bf82787`, followed step by step on a small change in this repository: `8e8ce05..9c90456`, which added `src/review_tools/cost.py` and its tests (2 files, 123 lines). The reviews are not graded; there is no annotated dataset for this change.

## What ran

- **Pin the change:** base and head given as commits and resolved with `git rev-parse`; base reachability checked in the worktree.
- **Worktree:** none supplied, so a throwaway detached worktree was made at head and removed at the end (`git worktree list` afterwards shows only the main checkout).
- **Reviewers:** the default full-split lenses, eight in parallel, sonnet at high effort (row 5). All eight wrote reports (`reviews/`), 30 findings in total, each 62-68k subagent tokens.
- **Merge:** 30 findings into 18 (`reviews/merged.md`). Five lenses independently reported the same top finding (agents sharing a label overwrite each other's usage). The rule had one gap: two duplicates with equal Importance (F6) leave Action undecided; the first was kept.
- **Estimator:** sonnet at medium effort, no churn data so no risk lookup. It added Difficulty to every finding and Effort where a solution differs.
- **Report:** `report.md`, in the `reviewing-code` format with Difficulty and Effort, headed by the change, lenses, models and failed reviewers.

## Not exercised

The pull-request path (`gh pr view`, fetch, merge base), a caller-supplied worktree, a reviewer that fails to write a report, and the risk lookup.

## Observations

- The orchestrator reads every report to merge them: about 5,400 words here for a 123-line change. On large changes this is the step most likely to strain the orchestrator's context.
- The top finding (Importance 4) is the same issue the final branch review triaged as "leave" (duplicate labels overwrite silently in `cost.py`), on the grounds that sweep labels are unique.
