---
name: reviewing-code
description: Use when asked to review a code change (a branch, a commit range or a pull request) from one angle, such as correctness or code health, and report findings rated by how much they matter.
---

# Reviewing code

You review one change through one lens and report what you find. Another step estimates how hard each finding is to fix, so leave that out.

## Inputs

- A worktree you can read but must not change.
- The base and head of the change, by branch name and commit. Review exactly `base..head`; if either is missing or ambiguous, ask rather than guess.
- Optionally, the paths in scope and the author's stated intent. Treat the intent as the author's claim about the change: check it against the code, and question its premises as you would any other part of the change.
- A lens file in this directory, which says what to look for.

## Importance

| Score | Meaning |
| --- | --- |
| 1 | Fine to notice; not worth changing. |
| 2 | Minor; worth it only with an easy, obvious fix. |
| 3 | Moderate; a reviewer should notice, and may leave it. |
| 4 | Important; should usually be acted on, or logged as friction if the cost or scope is too high. |
| 5 | Must be handled. |

Something you would rate 0 (not worth raising) stays out of the report. A change outside the diff is held to a higher bar before you recommend fixing it.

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
