---
name: code-review-turbo
description: Run a multi-agent code review on the current branch's PR. Waits for GitHub Copilot code review, runs focused correctness and code-health reviews through both Claude sub-agents and Codex in parallel, then cross-references all findings to filter out hallucinations. Use when you want a thorough, multi-perspective code review before merging.
metadata:
  disable-model-invocation: 'true'
  argument-hint: '[pr-number]'
allowed-tools: Bash(gh:*) Bash(codex:*) Bash(cat:*) Bash(tee:*) Bash(sleep:*) Bash(git fetch:*) Bash(git worktree:*) Bash(git update-ref:*) Bash(rm -rf /tmp/review-wt-*) Agent Read Grep Glob Write(/tmp/*)
---

# Code Review Turbo

Multi-agent code review: GitHub Copilot (unprompted) + correctness and code-health reviewers on both Claude and Codex, with cross-referencing to separate real bugs from hallucinations.

## Step 1: Ensure PR Exists and Trigger Copilot

Determine the PR number. If `$ARGUMENTS` is provided, use that as the PR number. Otherwise, try to detect it from the current branch:

```
gh pr view --json number,isDraft,headRefOid -q '{number: .number, isDraft: .isDraft, head: .headRefOid}'
```

Copilot is summoned by **requesting it as a reviewer** — not by a comment. Unlike Bugbot, Copilot does NOT review automatically when a PR is opened (unless the repo has automatic review configured), so you must request it explicitly. Requesting works on both draft and non-draft PRs.

### If no PR exists

Create a **draft** PR for the current branch and request a Copilot review:

```
gh pr create --draft --fill
gh pr edit <number> --add-reviewer @copilot
```

Tell the user you created a draft PR and requested a Copilot review.

### If the PR exists

Check whether Copilot has already reviewed the **current head commit**. Copilot ties each review to a commit SHA, so this is the reliable staleness test.

First, get the repo owner and name (used here and in later steps):
```
gh repo view --json owner,name --jq '.owner.login + "/" + .name'
```

Get the PR's current head commit SHA:
```
gh pr view <number> --json headRefOid --jq '.headRefOid'
```

Get the commit SHAs Copilot has already reviewed:
```
gh api repos/<OWNER>/<REPO>/pulls/<number>/reviews --jq '[.[] | select(.user.login | test("copilot"; "i")) | .commit_id]'
```

- If the current head SHA is **in** that list, Copilot's review is current — proceed to collect its findings.
- If the head SHA is **not** in the list (Copilot reviewed an older commit, or has never reviewed), the review is stale or missing. Request a fresh review.

### Request (or re-request) a Copilot review

If Copilot has already been requested or reviewed, `--add-reviewer` may be skipped as a duplicate. To force a fresh review of the current head, remove and re-add the reviewer:

```
gh pr edit <number> --remove-reviewer @copilot
gh pr edit <number> --add-reviewer @copilot
```

If Copilot has never been a reviewer, the `--remove-reviewer` call will be a harmless no-op (or may warn that it isn't a reviewer); the `--add-reviewer` is what matters.

If you requested a fresh review because the prior one was stale, tell the user: "Copilot's review was stale (commits landed after its last review). Requested a fresh review."

### Poll for Copilot's review

If you requested a fresh review (due to staleness, draft PR, or new PR), poll until Copilot has reviewed the current head SHA. Run individual commands — do NOT write a bash loop:

1. Run `gh api repos/<OWNER>/<REPO>/pulls/<number>/reviews --jq '[.[] | select(.user.login | test("copilot"; "i")) | .commit_id]'`
2. If the current head SHA is not yet in the result, run `sleep 30`
3. Repeat up to 20 times (10 minutes total)

If Copilot never shows up, warn the user and ask whether to proceed anyway or keep waiting.

### Collect Copilot's findings

Copilot posts inline review comments (one per issue) plus a top-level summary review, and review threads can be resolved when an issue is fixed. You must use the **GraphQL API** to check resolution status, because the REST API does not expose it.

Fetch all review threads with their resolution status and filter to Copilot comments:
```
gh api graphql -f query='
  query {
    repository(owner: "<OWNER>", name: "<REPO>") {
      pullRequest(number: <NUMBER>) {
        reviewThreads(first: 100) {
          nodes {
            isResolved
            comments(first: 10) {
              nodes {
                author { login }
                body
                path
                line
              }
            }
          }
        }
      }
    }
  }
'
```

From the result, keep only threads where:
1. `isResolved` is `false`, AND
2. At least one comment has an `author.login` matching `copilot` (case-insensitive — this matches `copilot-pull-request-reviewer[bot]` and `Copilot`)

**Ignore all resolved threads** — these are issues already confirmed as fixed.

Also capture Copilot's top-level summary review body, which often lists issues that aren't attached to a specific line:
```
gh api repos/<OWNER>/<REPO>/pulls/<number>/reviews --jq '[.[] | select(.user.login | test("copilot"; "i")) | {state: .state, body: .body, commit: .commit_id}]'
```

Save all active (non-resolved) Copilot findings for later comparison.

## Step 2: Build the Review Prompt

Gather the PR context by running these commands:

```
gh pr diff <number>
gh pr view <number> --json title,body,baseRefName,headRefName
```

Then construct two focused prompts that share one context block (`PR_CONTEXT`):

- `CORRECTNESS_PROMPT` — does the change work, is it tested, is it fast enough
- `HEALTH_PROMPT` — does the change leave the codebase simpler and better structured

Each prompt goes to one Claude sub-agent and one Codex run, so four focused reviews in all. Insert `PR_CONTEXT` verbatim at the top of each, and do not alter the prompt wording between Claude and Codex. Copilot runs on GitHub and cannot be prompted, so it reviews on its own terms.

Codex runs in a throwaway worktree of the PR head (see Step 3), so it can read the code around the diff. Give it the same prompts as Claude, unchanged.

---

**START OF PR_CONTEXT**

You are reviewing a pull request. Here is the diff:

<INSERT PR DIFF HERE>

PR title: <INSERT>
PR description (the author's stated intent): <INSERT>
Base branch: <INSERT>
Head branch: <INSERT>

**END OF PR_CONTEXT**

---

**START OF CORRECTNESS_PROMPT**

<PR_CONTEXT>

Your job is to decide whether this change works. You are the correctness reviewer; a separate reviewer covers code health, so do not comment on design, duplication, or simplicity.

Read the code around each changed hunk, not just the diff, and trace how changed code is called. Look for:

- **Functional bugs**: logic errors, off-by-one errors, null/None issues, race conditions and threading hazards, incorrect conditionals, missing edge cases, wrong variable usage, broken control flow, and anything that won't work as intended. This is by far the most important category.
- **Missing tests**: new behavior or bug fixes with no test that would fail without the change. Check the test files before claiming a test is missing.
- **Performance**: N+1 queries, unnecessary allocations, missing batching, O(n^2) loops on large datasets, and unnecessary work on the GUI thread. Before reporting one, estimate realistic sizes and rates (how many items, how often) and state the actual cost at those sizes; drop it if the cost is negligible.

Do not report formatting or style issues (linted automatically), or nitpicks that don't affect correctness.

For each issue report: file and line, severity (critical / high / medium / low), category (bug / missing test / performance), what is wrong and why it matters, and a suggested fix. Group by severity, critical first.

**END OF CORRECTNESS_PROMPT**

---

**START OF HEALTH_PROMPT**

<PR_CONTEXT>

Your job is to judge whether this change leaves the codebase easier or harder to work in. You are the code-health reviewer; a separate reviewer covers whether the code is functionally correct, so assume it works and do not hunt for bugs, missing tests, or performance problems.

Good changes are as simple as the problem allows and fit the architecture around them. Read the surrounding modules, not just the diff, so you can tell whether the change follows the existing structure or fights it. When it fights it, the existing structure may be what needs to change. Consider:

- **Simplicity (KISS)**: Is there a simpler way to get the same result? Flag unnecessary abstractions, premature generalization, configuration nobody asked for, and convoluted control flow. The best fix is often less code.
- **Duplication (DRY)**: Is logic copied, or copied with minor variations, when an existing helper could be reused or a new one extracted? Search the repo for existing code that already does what the diff adds.
- **Architecture and boundaries**: Does each piece of code live where a reader would look for it? Flag responsibilities placed in the wrong layer, reaching around an interface instead of extending it, parameters threaded through layers that don't use them, flags that make one function do two jobs, and new coupling between modules that were independent. Count concurrency machinery as architecture too: every lock, thread, and try-lock, skip, or timeout path the change adds or has to work around is a cost to everyone who touches the code later. Ask whether different ownership or data flow would need fewer of them, or none.
- **Premises**: Anything is open to question: the author's stated intent, a contract or invariant the code upholds, or architecture outside the diff. Name the requirement that forces the most complexity into this change. Trace who actually depends on it, sketch the code without it or with it relaxed, and weigh what would be lost against what would be removed. Friction that the surrounding architecture imposes on this change is a valid finding, even when its root lies in files the diff does not touch.
- **Maintainability**: Names that mislead, comments that restate code or assert unverified claims, and dead code or leftovers introduced by this change.

Only flag things a thoughtful maintainer would actually want changed. Do not report formatting or style issues (linted automatically), and skip taste-level nitpicks. For each finding, explain the concrete cost of leaving it (what becomes harder, and for whom) rather than citing a principle by name.

For each issue report: file and line, severity (high / medium / low; use high only when the problem will compound as the code grows), category (simplicity / duplication / architecture / premise / maintainability), what the problem is and its cost, and a concrete suggested change. Group by severity, high first.

**END OF HEALTH_PROMPT**

---

## Step 3: Run Claude Sub-Agents and Codex in Parallel

First create one throwaway worktree of the PR head, shared read-only by all four reviewers, so they see the PR's code rather than whatever branch is checked out:

```
git fetch origin pull/<number>/head:refs/tmp/review-<number>
git worktree add --detach /tmp/review-wt-<random> refs/tmp/review-<number>
rm -rf /tmp/review-wt-<random>/AGENTS.md /tmp/review-wt-<random>/.agents
```

The `rm` keeps the repo's agent instructions from hijacking Codex; the worktree is disposable, so nothing real is lost. Tell each Claude sub-agent the worktree's absolute path and that it is read-only: no edits, no commits. Remove the worktree and the temp ref (`git worktree remove --force`, `git update-ref -d`) after Step 4b.

Launch ALL FOUR focused reviews at the same time (in parallel):

### 3a. Claude Sub-Agents (two, focused)
Use the Agent tool to spawn TWO sub-agents in the same message: one given the full `CORRECTNESS_PROMPT`, the other the full `HEALTH_PROMPT`. Each should have access to Bash, Read, Grep, and Glob tools so it can inspect code. Always pass `model: "opus"` or better on both Agent calls; without it the sub-agent inherits the session's model, which may be weaker.

### 3b. Codex (two runs, focused)
Run `CORRECTNESS_PROMPT` and `HEALTH_PROMPT` through Codex as two separate, concurrent runs, each with its own random suffix for every temp path below. For each run, first write the prompt to a randomly-named temp file using the Write tool (e.g., `/tmp/review-prompt-<random-8-chars>.txt` — generate a unique random suffix to avoid collisions with concurrent agents), then pipe it via stdin:

The prompt file must contain the full PR diff. Run Codex from inside the review worktree, with `-c project_doc_max_bytes=0` so it does not load instruction files. Without the `rm` and that flag, Codex follows the repo's AGENTS.md, ignores the prompt, and reviews something else. Run it with a timeout, `-o` to capture the final answer, and stdin always supplied (a bare `codex exec` with no stdin hangs):

```
cd /tmp/review-wt-<random>
timeout 480 codex exec --skip-git-repo-check -s read-only --ephemeral \
  -c project_doc_max_bytes=0 \
  -o /tmp/codex-result-<random>.txt - < /tmp/review-prompt-<random>.txt
```

Read the final review from the `-o` file. `--full-auto` is rejected by current Codex CLIs, so do not use it. An empty or missing `-o` file means that Codex run failed; report it as "no result", not "no findings".

## Step 4: Cross-Reference and Validate

**CRITICAL: DO NOT do any of your own code research, file reading, or EXPLAIN queries until ALL reviewers (Copilot, both Claude sub-agents, both Codex runs) have returned their results.** If you investigate the code first, you will form your own opinions and become another reviewer with a veto over the rest — biased toward confirming your own findings and dismissing theirs. The whole point of this step is to be an OBJECTIVE judge of independent reviewers.

### Step 4a: Compile findings FIRST (no research yet)

Collect and deduplicate all findings from all reviewers into a single list. For each unique issue, note which agent(s) reported it. Do NOT yet judge whether the issues are real — just organize them.

### Step 4b: NOW do your own research to validate

Only after compiling the full list, go through each finding and verify it:

- **Read the actual source code** around each reported issue (not just the diff)
- **Run EXPLAIN ANALYZE** on any flagged SQL queries against local database
- **Check test files** to see if flagged "missing tests" actually exist
- **Trace the logic** for any reported functional bugs — actually verify the bug is real
- **Search the repo** to confirm flagged duplication and architecture problems: does the existing helper really exist, and is the suggested simplification actually simpler and behavior-preserving?

For each unique issue, determine:
- Is it a **real issue** (confirmed by your investigation)?
- Is it a **hallucination** (the code doesn't actually have this problem)?
- Which agents found it and which missed it?

Be especially careful not to dismiss a finding just because only one agent reported it — sometimes the lone dissenter found the most critical bug.

### Step 4c: Synthesize shared causes

Reviewers report symptoms one at a time. Look across the validated findings for several that share one upstream cause: a contract or invariant, an ownership choice, a layer boundary, or concurrency machinery that exists only to support one of those. For each such cause, check who depends on it, and whether changing or dropping it would remove the symptoms without losing something the codebase values. Report it as its own finding that cites the symptoms it explains, even when no reviewer named it.

Also check whether the change applies its own stated principles uniformly. When one component does a thing differently from the rest (computes a value twice where the others compute it once, or fails quietly where the others fail loudly), that difference often points to such a cause.

## Step 5: Final Report

Present the validated findings in this format:

### Shared Root Causes
(causes from Step 4c, each with the symptoms below that it explains and what changing it would cost and save; omit if none)

### Critical Issues
(issues you confirmed are real and need fixing before merge)

### High Issues
(real issues that should be fixed)

### Medium Issues
(real but lower-risk issues)

### Low Issues
(minor improvements, optional)

Tag each issue as correctness or code health so the reader can see both lenses were applied.

### Dismissed Findings
(issues reported by agents that turned out to be hallucinations or false positives — briefly explain why each was dismissed)

### Agent Agreement Summary
A table showing which agent found which real issue:

| Issue | Copilot | Claude (correctness) | Claude (health) | Codex (correctness) | Codex (health) | Verdict |
|-------|---------|----------------------|-----------------|---------------------|----------------|---------|
| ...   | ...     | ...                  | ...             | ...                 | ...            | ...     |

End with a clear **merge recommendation**: ready to merge, merge after fixes, or needs significant rework.
