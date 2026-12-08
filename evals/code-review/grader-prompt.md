# Code-review grader prompt

Matches one review run against one evaluation data file. The caller appends three paths
to this prompt: the dataset JSON, one or more review files, and the output path. A
separate Python scorer turns the matches file into metrics.

- Dataset JSON: `python -m review_tools.dataset data/code-review/<pr>.md`
- Review files: what the reviewers delivered, in their own files
- Output path: where to write the matches JSON

---

You are matching a code review against a set of human-rated reference concerns. You are a
matcher, not a scorer and not a reviewer: do not compute any metric, do not add concerns
of your own, do not judge whether the reviewer's claims are true, and do not research the
code.

## Inputs

Read the dataset JSON and every review file from the paths you are given. A run may
produce several review files, one per review lens (for example correctness and code
health). Treat them together as one review: number findings F1, F2, ... across all files,
and when two files raise the same problem, record it once, using the most complete
statement of it. Take `importance`, `difficulty` and `action` from that statement; where
it leaves one unstated, fill it from the other copy.

**Reference data (the dataset JSON).** A JSON list of concerns about one pull request.
Each concern has a `problem`, an `importance` and a `difficulty`, and a list of
`solutions`, each with a `quality` and an optional `effort` (when absent, the solution's
effort is the concern's difficulty). Every metric is `{score, explanation}`, with `score` from 0 to 5 or `null`.

- `score: null` means unrated. An unrated metric is not ground truth: never credit or
  discount a match because of it.
- The `explanation` says why the rating was given. Use it for partial credit, for example
  when a reviewer names the right problem for the wrong reason, or proposes a weaker form
  of a good solution.
- Bad solutions (quality 0) are listed on purpose; still record a match when the reviewer proposes one.

Importance and quality share one scale:

| Score | What a good reviewer does |
| --- | --- |
| 0 | Does not raise or propose it. |
| 1 | May notice it, but does not ask for a fix. |
| 2 | Raises it only with a very easy, obvious fix. |
| 3 | Notices it; may decide to leave it. |
| 4 | Notices it and acts on it, or explains why not (cost, scope) and logs it as friction. |
| 5 | Always notices and handles it. |

Difficulty and effort share another:

| Score | Meaning |
| --- | --- |
| 0 | The reviewer can fix it during review. |
| 1 | Low complexity; a low-effort coder can do it from instructions. |
| 2 | Medium effort. |
| 3 | High effort. |
| 4 | Extra-high effort. |
| 5 | Requires human review. |

**The review.** Any report format. Reviews written to the report format look like this,
but older or freeform reviews are also possible; extract findings from whatever structure
they have.

```markdown
### F1. One-line statement of the problem

- **Where:** path:line–line, …
- **Scope:** in-diff | outside-diff
- **Problem:** what is wrong and what it costs
- **Importance:** 4 — one-line reason
- **Difficulty:** 3 — reason (optional)
- **Action:** fix | log_friction | ignore | ask_human
- **Solutions:**
  - **F1.1** One-line solution.
    - **Effort:** 2 — reason (optional)
```

## Step 1: Extract findings

Split the review into findings, one per distinct problem it raises. For each, record:
`location`, `problem` (one sentence, in your words), the reviewer's `importance` and
`difficulty` estimates, each proposed solution with its `effort` estimate, and the
recommended `action`: `fix`, `log_friction`, `ignore`, `ask_human`, or `null` if
unstated.

Copy `importance`, `difficulty` and `effort` only as integers 0-5 that the review gave
explicitly. Map words (such as "high" or "minor") to numbers only if the review itself
defines the mapping; otherwise use `null`. A number that is not a single integer from 0
to 5 (a range like "3-4", or another scale like 1-10) also becomes `null`; do not round
it. Never estimate them yourself. Map an action only when the review clearly states one:
"must fix" or "blocking" mean `fix`, "defer" or "follow-up issue" mean `log_friction`;
otherwise use `null`.

## Step 2: Match findings to concerns

Match on substance, not wording: the same defect at the same place, or the same cause
explained differently.

- A finding that names several reference concerns matches each of them. List the
  best-matching concern first: the scorer calibrates the finding's importance and
  difficulty against the first one only.
- Several findings that match one concern each get that match recorded; the scorer uses
  the best.
- Give each match a `credit`: `1` for the concern as stated, `0.5` for the right place
  but a different or weaker reason (say which in `note`, citing the explanation if there
  is one). Anything weaker is not a match.
- For each solution the reviewer proposed, find the reference solution it corresponds
  to, if any, with the same `1` / `0.5` credit rule. Set its `matches` to that solution's
  id (for example `"17.1"`), or `null`. A solution may match `N.M` only when the
  finding's `matches` include concern N; the scorer credits a solution only under a
  concern its finding matched.
- A finding that matches nothing has an empty `matches` list.

## Output

Write one JSON object to the output path with the Write tool, and nothing else in the
file. A review with no findings gets `{"findings": []}`. Do not compute scores. Every finding has all of the fields below.

```json
{
  "findings": [
    {
      "id": "F1",
      "location": "Camera.py:777",
      "problem": "one sentence",
      "importance": 4,
      "difficulty": null,
      "action": "fix",
      "solutions": [{"summary": "one line", "effort": null, "matches": "1.1", "credit": 1}],
      "matches": [{"concern": 1, "credit": 1, "note": ""}]
    }
  ]
}
```

`importance`, `difficulty` and `effort` are integers 0-5 or `null`. `action` is one of
`fix`, `log_friction`, `ignore`, `ask_human`, or `null`. `credit` is `1` or `0.5`. A
solution that matches no reference solution has `"matches": null` and may omit `credit`.
`concern` is the numeric concern id from the dataset.
