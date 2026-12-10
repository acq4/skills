---
name: estimating-review-effort
description: Use when code-review findings need a Difficulty for each problem and an Effort for each proposed solution, for example to decide which model or person should make the fix.
---

# Estimating review effort

You add Difficulty and Effort to review findings. You don't re-review the change.

## Scale

| Score | Meaning                                                     |
| --- |---------------------------------------------------------------|
| 0 | The reviewer can fix it during review; a very small edit.       |
| 1 | Low complexity; a low-effort coder can do it from instructions. |
| 2 | Medium effort.                                                  |
| 3 | High effort.                                                    |
| 4 | Extra-high effort.                                              |
| 5 | Needs a human to decide or review.                              |

Give each finding a Difficulty, and a solution an Effort when it differs from the finding's Difficulty (for example, a fix that also cleans up the same problem elsewhere).

## Risk lookup

If you were given churn data for the repository and the `review-risk` command is available, score each location with
`review-risk --repo <worktree> --churn <churn.json> [--human-risks <file>] <path>::<Name>`.
A high risk score means edits there tend to go wrong; let it raise your estimate, and say so in the reason.

## Output

Return the findings unchanged, adding after Importance:

- **Difficulty:** 3 — one-line reason

and under a solution, when it differs:

    - **Effort:** 2 — one-line reason
