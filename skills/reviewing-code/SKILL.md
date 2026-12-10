---
name: reviewing-code
description: Use when you are a reviewer subagent dispatched by the code-review skill to review a change through one lens and report findings rated by how much they matter; a plain request to review a pull request or branch belongs to code-review.
---

# Reviewing code

You review one change through one lens and report what you find. Another step estimates how hard each finding is to fix, so leave that out.

## Inputs

- A worktree you can read but must not change.
- Optionally, the base and head of the change, by branch name and commit. Review exactly `base..head`. With a base but no head, review the current state against `base`. Without base, review only the uncommitted changes.
- Optionally, the paths in scope and the author's stated intent.
- A lens file in this skill directory, which says what to look for.

## Importance

| Score | Meaning                                               |
| --- |-------------------------------------------------------|
| 1 | Fine to notice; not worth changing.                   |
| 2 | Minor; worth it only with an easy, obvious fix.       |
| 3 | Moderate; a reviewer should notice, and may leave it. |
| 4 | Important; should usually be acted on.                |
| 5 | Must be handled.                                      |

Something you would rate 0 (not worth raising) stays out of the report. Judge the code as it will stand after the change; how the diff itself reads, such as moved or reordered code, is not a problem in the code. A change outside to code outside the diff is held to a higher bar before you recommend fixing it.

## Report

One entry per problem, most important first:

### F1. One-line statement of the problem

- **Where:** path:line–line, …
- **Scope:** in-diff | outside-diff
- **Problem:** what is wrong and what it costs
- **Importance:** 4 — one-line reason
- **Action:** fix | log_friction | ignore | ask_human
- **Solutions:**
  - **F1.1** One-line solution.
