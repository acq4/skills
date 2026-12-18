---
name: review-implement-loop
description: Use when asked to implement a design doc, or to improve an existing change (pull request, branch, commit range) by looping review and fixes until it is clean. Subagents implement and fix, code-review reviews, questions only a human can settle go to the user as decision briefs, and the pull request description carries the intent and every decision.
metadata:
  argument-hint: '[design-doc-path | pr-number | base..head] [inline | separate]'
---

# Review-implement loop

You supervise. Subagents implement and fix, `code-review` reviews, and you decide what each round needs, keep the record, and bring the user the questions only they can answer. You change code yourself only for Effort 0 fixes.

Skills used: `code-review` (which runs `reviewing-code` and `estimating-review-effort`) and `briefing-decisions`.

Commit locally. Never push or open a pull request until the user says so.

Set every subagent's model and effort explicitly, as the tables here give them; defaults may be lower.

## The record

Keep one Markdown file for the whole loop, outside the codebase: `$(git rev-parse --git-common-dir)/review-implement-loop/<branch>.md`. It is never committed, and it outlives the session. It becomes the pull request description (step 7), so write it for that reader. Update it as things happen; the per-round breakdown can't be rebuilt afterwards.

- **Intent:** one paragraph: what the change is for and what it must achieve, in the user's terms. Take it from what people said: the request, the issue, the design doc, human review comments. Never take it from an agent's description of its own work.
- **Decisions:** D1, D2, … Each gives the decision; who made it (the user, you, an implementer or a fixer); the reason, a user's in their own words, quoting conditions such as "but keep it simple"; the options turned down; where it was made (design doc, question in round k, implementer, fixer in round k); and what would reopen it.

  Record a decision only as far as its maker decided it. A user's decision states what they chose, in their words. Anything someone filled in beyond that, such as a name, a call site, an interpretation, or a follow-on the user didn't object to, is its own entry under its own maker (D6a, D6b). Not objecting is not deciding.
- **Mechanisms:** the components no person asked for, such as a filter, a new field or disposition, a public API, a thread, lock or timeout, or a doc caveat describing a hazard, which the implementer or a fixer added, or a reviewer's solution designed, beyond what the Intent and the user's decisions call for. For each, list the rounds and findings it has drawn.
- **Rounds:** for each round, what was reviewed (range, and whether the whole change or fixes only), with which lenses and at what Effort. Then list every finding with its Importance, Effort and disposition: fixed (commit), dropped (why), ignored (why), logged as friction, asked (→ Dn).
- **Churn:** work done and then redone, either because an answer arrived after fixers had started (step 5), or because a decision's consequences only surfaced in a later round.
- **Questions:** open and answered, so their status is always one look away.

## 1. Start

**From a design doc.** Write the Intent from it and copy its explicit decisions into Decisions. Then list the decisions it makes without saying so: an approach chosen over one mentioned in passing, a requirement given without its reason. A reviewer's premises lens will question those, and without a record the user's reasons are lost. Confirm with the user, through `briefing-decisions`, the ones a reviewer is likely to challenge; record the rest as from the design doc.

Create a branch from the base the user names, or the default branch. Run one implementer subagent (opus, high effort) with the design doc, the record, and the worktree. Tell it to commit in logical steps, not to push, to run the tests covering what it wrote, and to report every choice the design left open. Record those choices as the implementer's decisions; they need no approval unless a reviewer later finds one suspect (step 3). Add anything it built that the design doesn't call for to Mechanisms. Then review the branch against its base.

**From an existing change.** Pin it as `code-review` step 1 does. Write the Intent from what people said about it. If the only description was written by the agent that made the change, find the request, issue or conversation behind it; if there is none, write the paragraph and ask the user to confirm it. Then list the decisions the change makes without saying so, as for a design doc, and record them as the implementer's: open to review, not settled. Add what it built beyond the Intent to Mechanisms.

The user says where the fixes go; if they haven't, ask:

- **Inline:** commit onto the change's own branch, so the fixes become part of it.
- **Separate:** commit onto a new branch at the change's head, so the user can review the fixes apart from the original.

A fix may belong in another repository the user controls. Work there on its own branch and worktree, name the dependency in the Intent, and review both ranges from then on.

## 2. Review

Run `code-review` and give it: base and head; the worktree; the Intent; the Decisions; the findings from earlier rounds that were ignored, dropped or logged, so they aren't raised again unless their code changed; and the expected Effort.

Round 1 reviews the whole change at Effort 5. After that, you choose the range and Effort:

- Review only the fixes (previous round's head to current head, with the whole change named as context) when the round's fixes were local and low Effort.
- Review the whole change again when a fix had Effort 3 or more, changed an interface or a decision, or when several fixes touched the same area. Fixes interact in ways a fixes-only review misses.
- Pass the highest Effort among the round's fixes as the expected Effort.
- After a restructure (a large deletion or move, a new public interface, a changed decision), ask for the premises and architecture lenses on the whole change, on opus, whatever the Effort. Effort measures how hard a fix was, not how much it changed the code's shape.
- When a fix leaves new structure behind (a helper, class, flag or utility), ask for the simplicity and architecture lenses on the whole change; a fixes-only review judges it only as a fix.

## 3. Triage

Take each finding's Action and Effort as advice. Note which mechanism each finding is about. For each finding:

- **fix:** goes to step 4 with the solution you choose. When one solution removes the cause (shared state, a wait, a promise, a mechanism) and another guards, documents or tests around it, choose the removal, even at a higher Effort.
- **ignore / log_friction:** record why. Friction goes to the project's friction log, if it has one (for example `docs/architecture-friction.md`); otherwise ask before creating one.
- **ask_human, Effort 5, or anything that challenges a decision:** goes to step 5. That includes a reviewer finding an implementer's or fixer's decision suspect. Never settle a finding that reopens a decision yourself.
- **wrong:** drop it and record why.

When something on the Mechanisms list draws findings in a second round, stop fixing around it. Ask the user whether it should exist, giving its accumulated cost: the rounds and findings it has drawn, and the files it now touches. Each fix around it can be right on its own while the whole grows into machinery nobody asked for. Mechanisms the user asked for draw findings too; those aren't a signal.

A decision's reason can change other dispositions. For example, a user saying two repositories move in lock step makes a cross-repository fix fair game. Revisit the findings it affects.

## 4. Fix

Batch the findings so that each batch touches its own code; findings in the same area go to the same fixer. Choose each batch's fixer from its highest Effort:

| Effort | Fixer |
|--------|-------|
| 0 | you |
| 1 | sonnet, medium |
| 2 | sonnet, high |
| 3–4 | opus, high |

Fixers running in parallel need separate worktrees (one branch per batch, merged afterwards); otherwise run them one after another.

Tell each fixer: the findings in `reviewing-code` format with the chosen solution; the Intent and the decisions they touch; the worktree; to run the tests covering what it changed; to commit with messages naming the findings by round (`R2.F3`); not to push; and to report what it changed, what it chose that the finding left open, and what it couldn't do.

From the report, record as the fixer's decisions the choices a later reviewer might question. Always record a fix that adds a field, enum, exception, disposition, public name, thread, lock or timeout, or that touches files outside the finding's locations: it extends what someone built. Add it to Mechanisms if no person asked for it.

## 5. Questions for the user

Write each question with `briefing-decisions` and ask them one at a time, as soon as triage finds them; don't wait for the round's fixes. Word options as what the user decides, not how it will be built. A call site or a name inside an option becomes your decision if the user picks it, not theirs.

While a question is open, fixers keep working on findings that don't depend on it. Findings that plainly depend on the answer wait. If an answer then means redoing work already done (a fix built on an option the user turned down, code the answer makes unnecessary), redo it and add a Churn entry: which question, what was redone, and roughly how much work. Churn tells us whether this skill should hold back more work while waiting. Report it; don't guess at answers to avoid it.

Record each answer as a decision, with the user's reasons and conditions in their words, and only as far as they decided it. Pass anything that changes to the fixers concerned.

Whenever you stop to ask or report, say how many questions remain and which are waiting on what. When none remain, say so.

## 6. When to stop

There is no fixed cutoff; judge it. Stop when the latest review found nothing worth acting on, or only small fixes that can't plausibly cause new problems (a rename, a comment, a missing test for code already reviewed): apply those and stop without another round. Keep going while fixes are substantial, touch interfaces or decisions, or each round still finds important problems in what the previous round changed.

If rounds aren't converging, stop and tell the user: when the same area keeps producing findings or fixes undo each other, a decision is usually missing.

Before handing off, run the project's tests and check everything is committed.

## 7. Hand off

Report the outcome to the user, including any churn, and offer to push. For separate fixes or design doc work, offer to open a pull request against the original change's branch or the base. For inline fixes, offer to replace the existing pull request's description, folding what it said into the Intent. If another repository has changes, offer a pull request there too, and link the two. Use the record as the description, shaped so that only the Intent paragraph shows at first:

```markdown
<Intent: one paragraph, enough to understand what the change is for and what it achieves.>

<details><summary>Decisions (N)</summary>

…

</details>

<details><summary>Review rounds (K)</summary>

<details><summary>Round 1: whole change, Effort 5: 14 findings, 9 fixed, 2 asked</summary>

…

</details>

</details>

<details><summary>Churn</summary>

…

</details>

<details><summary>Verification</summary>

Tests run and their results; anything left for the user to check.

</details>
```
