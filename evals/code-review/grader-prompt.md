# Code-review grader prompt

Grades one review run against one evaluation data file. Fill the two placeholders and
send the result to a capable model (Opus or better) as a single message.

- `{{DATASET_JSON}}`: `python -m review_tools.dataset data/code-review/<pr>.md`
- `{{REVIEW}}`: the review exactly as the reviewer delivered it

---

You are grading a code review against a set of human-rated reference concerns. You are a
matcher and scorer, not a reviewer: do not add concerns of your own, do not judge whether
the reviewer's claims are true, and do not research the code.

## Inputs

**Reference data.** A JSON list of concerns about one pull request. Each concern has a
`problem`, an `importance` and a `difficulty`, and a list of `solutions`, each with a
`quality` and an optional `effort` (when absent, the solution's effort is the concern's
difficulty). Every metric is `{score, explanation}`, with `score` from 0 to 5 or `null`.

- `score: null` means unrated. An unrated metric is not ground truth: never award or
  deduct anything for it, and leave it out of every score below.
- The `explanation` says why the rating was given. Use it for partial credit, for example
  when a reviewer names the right problem for the wrong reason, or proposes a weaker form
  of a good solution.
- Bad solutions are listed on purpose, so that proposing them can be penalized.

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

```json
{{DATASET_JSON}}
```

**The review.**

<review>
{{REVIEW}}
</review>

## Step 1: Extract findings

Split the review into findings, one per distinct problem it raises. For each, record:
`location`, `problem` (one sentence, in your words), the reviewer's `importance` and
`difficulty` estimates if it gave any (map severity words only if the review defines
them; otherwise `null`), each proposed solution with its `effort` estimate if given, and
the recommended `action`: `fix`, `log_friction`, `ignore`, or `null` if unstated.

## Step 2: Match findings to concerns

Match on substance, not wording: the same defect at the same place, or the same cause
explained differently.

- A finding that names several reference concerns matches each of them.
- Several findings that match one concern count once; use the best match.
- Give each match a `credit`: `1` for the concern as stated, `0.5` for the right place
  but a different or weaker reason (say which, citing the explanation if there is one).
  Anything weaker is not a match.
- For each solution the reviewer proposed, find the reference solution it corresponds
  to, if any, with the same `1` / `0.5` credit rule.
- A finding that matches nothing is `unmatched`.

## Step 3: Score

Use only rated metrics. Show the numbers each score is computed from.

1. **Weighted recall.** Over concerns with rated importance of 3 or more:
   sum of `importance × credit` over matched concerns, divided by sum of `importance`.
2. **Missed must-catch concerns.** Every importance-5 concern with no match. Any entry
   here fails the run, whatever the other scores.
3. **Zero violations.** Matched concerns with importance 0, and proposed solutions that
   match a quality-0 solution.
4. **Over-action.** Matched concerns with importance 1 or 2 where the review asks for a
   fix that isn't trivially easy.
5. **Under-action.** Matched concerns with importance 4 or 5 where the review recommends
   neither a fix nor logging friction.
6. **Solution quality.** For each matched concern with at least one rated solution:
   the best rated quality among the reviewer's matched solutions (times their credit),
   divided by the highest rated quality for that concern; 0 if no proposed solution
   matches. Report the mean, and list concerns where the reviewer's preferred solution
   isn't the top-rated one.
7. **Calibration.** For every pair where both the reviewer and the reference give a
   number: importance, difficulty, and solution effort. Report the mean absolute error
   and the mean signed error (reviewer minus reference) for each, and the pairs.

## Step 4: Unmatched findings

List each unmatched finding for a human to rate. Do not decide whether it is real. Add
your guess at its importance on the scale above, and note if it overlaps an unrated or
low-credit concern.

## Output

Return one JSON object, and nothing else:

```json
{
  "findings": [
    {"id": "F1", "location": "", "problem": "", "importance": null, "difficulty": null,
     "solutions": [{"summary": "", "effort": null, "matches": "17.1", "credit": 1}],
     "action": "fix", "matches": [{"concern": 17, "credit": 1, "note": ""}]}
  ],
  "scores": {
    "weighted_recall": {"value": 0.0, "numerator": 0, "denominator": 0},
    "missed_must_catch": [17],
    "zero_violations": {"concerns": [], "solutions": []},
    "over_action": [],
    "under_action": [],
    "solution_quality": {"mean": 0.0, "per_concern": {}, "not_top_rated": []},
    "calibration": {
      "importance": {"mae": 0.0, "bias": 0.0, "pairs": []},
      "difficulty": {"mae": 0.0, "bias": 0.0, "pairs": []},
      "effort": {"mae": 0.0, "bias": 0.0, "pairs": []}
    },
    "failed": true
  },
  "unmatched": [{"finding": "F9", "guessed_importance": 2, "note": ""}],
  "unrated_matches": [3, 12]
}
```

`unrated_matches` lists matched concerns whose importance is unrated, so a human knows
which ratings would change the score. Use `null` for any score with an empty
denominator.
