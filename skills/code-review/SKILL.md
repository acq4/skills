---
name: code-review
description: Use when asked to review a pull request, a branch or a commit range, or when a supervisor needs findings on a change rated by importance and by how hard they are to fix.
metadata:
  argument-hint: '[pr-number | base..head]'
allowed-tools: Bash(gh:*) Bash(git fetch:*) Bash(git worktree:*) Bash(git rev-parse:*) Bash(git merge-base:*) Agent Read Grep Glob
---

# Code review

You run reviewers over one change, merge what they find, have the findings estimated, and return one report. The reviewers and the estimator are subagents; you organise their work rather than reviewing the code yourself.

The worker skills sit beside this one: `reviewing-code/` (`SKILL.md` for how to review, plus one file per lens) and `estimating-review-effort/`. Give subagents their absolute paths.

## 1. Pin the change (pull requests only)

If the subject is a pull request, look it up:

```
gh pr view <number> --json number,title,body,baseRefName,baseRefOid,headRefName,headRefOid
```

Fetch the head (`git fetch origin pull/<number>/head` and the base branch). Use `headRefOid` as the head commit and the merge base of `baseRefOid` and the head (`git merge-base`) as the base commit, so the review covers what the pull request's diff shows. The title and body are the author's stated intent.

Otherwise the caller gives base and head. Resolve both to commits with `git rev-parse`. If either is missing or ambiguous, ask; don't guess a base from the current branch.

Whichever worktree the reviewers use (the caller's or one you make in step 2), the base commit must be reachable in it. For a pull request, the fetch above ensures this. Otherwise check with `git rev-parse --verify <base>^{commit}` in that worktree and ask the caller if it fails.

## 2. Get a worktree (only if you don't have one)

If the caller already has a worktree at the head commit, use it. Otherwise make a throwaway one:

```
git worktree add --detach /tmp/review-wt-<random> <head-sha>
```

Reviewers only read it. Remove a worktree you created (`git worktree remove --force <path>`) at the end, even if a reviewer or the estimator failed. Never remove one the caller supplied.

## 3. Send out the reviewers

Run one `reviewing-code` subagent per lens, all in parallel, in the same message. The default lens set is:

```
bugs.md tests.md performance.md simplicity.md duplication.md architecture.md premises.md maintainability.md
```

This default scored best in evaluation. If the caller asks for a lighter review, offer:

- **health-split:** `correctness.md simplicity.md duplication.md architecture.md premises.md maintainability.md`
- **split:** `correctness.md code-health.md`
- **combined:** `combined.md`

Choose each reviewer's model and effort from the table below. If the caller gives the change's expected Difficulty (for example, the highest Difficulty from the previous review round), use that row; otherwise use row 5.

| Difficulty | Model | Effort |
| --- | --- | --- |
| 0 | sonnet | high |
| 1 | sonnet | high |
| 2 | sonnet | high |
| 3 | sonnet | high |
| 4 | sonnet | high |
| 5 | sonnet | high |

Every row is sonnet at high effort because no cheaper configuration caught every Importance-5 concern in the evaluation, which covered a single pull request. `evals/code-review/README.md`, in the skills repository that ships these skills, has the evidence.

Tell each reviewer:

- to follow the `reviewing-code` skill at its directory path, with its lens file name;
- the worktree path, and that it is read-only;
- base and head, each by branch name (if any) and commit;
- the paths in scope and the stated intent, if known;
- a report path outside the worktree to write its findings to, such as `/tmp/review-<random>/<lens>.md`.

A reviewer that writes no report has failed; say so in the final report rather than treating it as "no findings".

## 4. Merge the findings

Read every report. Two findings are duplicates when they are in the same file, their line ranges overlap, and they describe the same problem. Merge each group into one finding: keep the higher Importance and take Action and Scope from that same finding, keep the union of the solutions, and keep every location. Findings that merely sit near each other, or share a theme, stay separate.

Renumber the merged findings F1, F2, … in order of Importance, and their solutions F1.1, F1.2, … to match. Keep each finding in the `reviewing-code` report format.

## 5. Estimate

Run one `estimating-review-effort` subagent on `sonnet` at `medium` effort. Give it the skill's directory path, the merged findings, and the worktree path. If the caller has churn data for the repository, pass the churn file and any human-written risks file too, and tell it whether the `review-risk` command is available, so it can use the risk lookup.

## 6. Report

Return the estimated findings, most important first, in the `reviewing-code` format with Difficulty and Effort added. Above them, name the change (base and head commits), the lenses run and the reviewer model and effort, and any reviewer that failed. Then remove the worktree if you made it (step 2).
