---
name: code-review
description: Use when asked to review a pull request, a branch or commit range, the uncommitted changes in a worktree, or when a supervisor needs findings on any change. Report is rated by importance and by how hard they likely are to fix.
metadata:
  argument-hint: '[pr-number | base..head | worktree | base diff]'
allowed-tools: Bash(gh:*) Bash(git fetch:*) Bash(git worktree:*) Bash(git rev-parse:*) Bash(git merge-base:*) Agent Read Grep Glob
---

# Code review

You run reviewers over one change, group what they find, have the findings estimated, and return one report. The reviewers and the estimator are subagents; you organize their work rather than reviewing the code yourself.

The worker skills sit in: `reviewing-code/` (`SKILL.md` for how to review, plus one file per lens) and `estimating-review-effort/`.

## 1. Pin the change (pull requests only)

If the subject is a pull request, look it up:

```
gh pr view <number> --json number,title,body,baseRefName,baseRefOid,headRefName,headRefOid
```

Fetch the head (`git fetch origin pull/<number>/head` and the base branch). Use `headRefOid` as the head commit and the merge base of `baseRefOid` and the head (`git merge-base`) as the base commit, so the review covers what the pull request's diff shows. The title and body are the author's stated intent.

A body an agent wrote (it says so, as "Generated with Claude Code" does, or the caller tells you) describes what the implementer built, not what a person required. Pass it to the reviewers labelled as the implementer's description, and pass what a person asked for (the linked issue or design doc, people's review comments, the caller's own words) as the intent. If no explicit requirements are available, say so.

Otherwise, the caller gives base and head, a working worktree, or a base commit/branch and a diff. Resolve any branch to a commit with `git rev-parse`. If insufficient information is given, ask the caller for the rest.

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

If the caller asks for a specific lenses, allow any of the default lenses or:

- **health-split:** `correctness.md simplicity.md duplication.md architecture.md premises.md maintainability.md`
- **correctness-split:** `bugs.md performance.md tests.md`
- **split:** `correctness.md code-health.md`
- **combined:** `combined.md`

Choose each reviewer's model, model-effort and possibly lens selection from the table below. If the caller gives the change's expected Effort (for example, the highest expected Effort from the previous review round), use that row; otherwise use row 5.

| Effort | Model  | Model-Effort | Lenses   |
|--------|--------|--------------|----------|
| 0      | sonnet | high         | combined |
| 1      | sonnet | high         | combined |
| 2      | sonnet | high         | split    |
| 3      | opus   | high         | default  |
| 4      | opus   | high         | default  |
| 5      | opus   | high         | default  |

Tell each reviewer:

- to follow the `reviewing-code` skill, with its lens name;
- the worktree path, and that it is read-only;
- base and head, each by branch name (if any) and commit;
- the paths in scope;
- the stated intent, if known, saying which parts a person wrote and which the implementing agent wrote;
- the decisions and settled findings, if the caller gave them;
- a report path outside the worktree to write its findings to, such as `/tmp/review-<random>/<lens>.md`.

A reviewer that writes no report has failed; say so in the final report rather than treating it as "no findings".

## 4. Merge the findings

Read every report. Two findings are duplicates when they are in the same file, their line ranges overlap, and they describe the same problem. Merge each group into one finding: keep the higher Importance and take Action and Scope from that same finding, keep the union of the solutions, listing those that remove the cause of the problem before those that guard or document it, and keep every location. Findings that merely sit near each other, or share a theme, stay separate.

Renumber the merged findings F1, F2, … in order of Importance, and their solutions F1.1, F1.2, … to match. Keep each finding in the `reviewing-code` report format.

## 5. Estimate

Run one `estimating-review-effort` subagent with `sonnet` at `medium` model effort. Give it the merged findings, and the worktree path. If the caller has churn data for the repository, pass the churn file and any human-written risks file too, and tell it whether the `review-risk` command is available, so it can use the risk lookup.

## 6. Report

Return the estimated findings, most important first, in the `reviewing-code` format with recommended Effort added. Above them, name the change (base and head commits), the lenses run and the reviewer model and model-effort, and any reviewer that failed. Then remove the worktree if you made it (step 2).
