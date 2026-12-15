# Agent skills

A collection of agent skills and tools to build and evaluate them.

## Code review

[code review](skills/code-review/SKILL.md) is the entry skill: it runs
[reviewing-code](skills/reviewing-code/SKILL.md) once per lens, merges the findings, and
has [estimating-review-effort](skills/estimating-review-effort/SKILL.md) rate how hard
each is to fix. All three are portable `SKILL.md` directories and can be installed in
Claude Code or OMP; install them together:

```sh
mkdir -p .claude/skills .agent/skills
cp -R skills/code-review skills/reviewing-code skills/estimating-review-effort .claude/skills/
cp -R skills/code-review skills/reviewing-code skills/estimating-review-effort .agent/skills/
```

Claude Code discovers project skills under `.claude/skills/`; OMP discovers
project skills under `.agent/skills/`.

The estimator's optional risk lookup needs the `review-risk` command: install this
repository's package (`uv tool install .`, or `uv pip install -e .` in an environment).
It scores Python code.

## Review-implement loop

[review-implement-loop](skills/review-implement-loop/SKILL.md) implements a design doc, or
takes an existing change, and loops `code-review` and fixer subagents until review comes back
clean. Questions only a human can settle are written up with
[briefing-decisions](skills/briefing-decisions/SKILL.md), and every decision and round of
findings is kept for the pull request description. It needs the code review skills
installed alongside it:

```sh
cp -R skills/review-implement-loop skills/briefing-decisions .claude/skills/
cp -R skills/review-implement-loop skills/briefing-decisions .agent/skills/
```

## Tools

Python tools live in `src/review_tools/` (Python 3.11+, depends on `radon`; tests run
with `python -m pytest`).

- **Data parser:** `python -m review_tools.dataset data/code-review/<pr>.md` prints an
  evaluation data file as JSON and rejects malformed ratings with their line number.
- **Edit-risk lookup:** scores a file, class or function from 0 (safe) to 1 (risky), from
  git churn, radon complexity, size, whether tests mention it, and human-written risks.
  First mine the target repo's history with the edit-risk map's `churn.py` (see
  [the map](data/code-review/acq4-edit-risk-map.md)), then:

  ```sh
  python -m review_tools.risk --repo ../acq4 --churn <work>/churn.json \
    --human-risks data/code-review/acq4-human-risks.toml \
    acq4/devices/Camera/Camera.py::CameraTaskResult
  ```

- **Grader prompt:** [evals/code-review/grader-prompt.md](evals/code-review/grader-prompt.md)
  matches a review's findings to the concerns in an evaluation data file.
- **Score:** `python -m review_tools.score DATA.md MATCHES.json` computes recall, noise and
  calibration metrics from the grader's matches.
- **Report:** `python -m review_tools.report RUN_DIR DATA.md` scores every review in a sweep
  run directory into `scores.json` and `summary.md`.
- **Cost:** `review_tools.cost` totals token usage per review from session transcripts; the
  report uses it.
- **Estimates:** `python -m review_tools.estimates findings DATA.md` renders the concerns as
  findings, and `... score DATA.md ESTIMATES.json` scores an estimator's Difficulty and Effort.

The evaluation harness and its results are described in
[evals/code-review/README.md](evals/code-review/README.md).

## Code review evaluation data

`data/code-review/` holds train/test data for evaluating code review
strategies, one file per reviewed PR (for example
[PR 652](data/code-review/pr-652-camera-suggestions.md)). Each file lists the
concerns a reviewer might raise about the PR, the solutions a reviewer might
propose for each, and human ratings of both.

### Format

Lettered `##` sections group concerns by topic to make human review easier.
They are not part of the data. Each `###` heading is one concern: a single
problem a reviewer might identify. Concerns are numbered across the whole file,
and solutions are numbered within their concern (`13.2` is the second solution
to concern 13).

```markdown
### 13. One-line statement of the concern

- **Where:** [Camera.py:799–816](<PR diff link>), …
- **Problem:** What is wrong and why it matters.
- **Importance:** 4 — optional explanation
- **Difficulty:** 2 — optional explanation
- **Solutions:**
  - **13.1** One-line description of a proposed solution.
    - **Quality:** 3 — optional explanation
    - **Effort:** 3 — optional explanation; only when it differs from Difficulty

    <details><summary>Details</summary>

    Optional: extra links or code snippets when one line isn't enough.

    </details>

  - **13.2** …

<details><summary>Source</summary>

Free-form metadata: reviewers who raised it, verification notes, and the
original reviewer text that seeded the concern.

</details>
```

- **Where** links to the relevant PR line ranges: the PR's diff view for
  changed lines, or a blob link at the PR head for lines outside the diff.
- **Solutions** may be empty if reviewers only flagged the problem. A concern
  can list solutions that conflict with each other, and bad solutions are kept
  on purpose, so that proposing them can be penalized.
- **Source** is less rigid than the rest; it is context for humans, not data
  to grade against.

### Metrics

All metrics are supplied by a human. Each is a number from 0 to 5, or `?` if it
hasn't been rated yet. An unrated metric is not ground truth: don't grade or
tune against it.

A metric may be followed by ` — ` (or ` - `, or `, `) and an explanation. The explanation says why
the rating was given, so a grader can give partial credit: for example, to a
reviewer that proposes the right fix for the wrong reason, or that identifies
the right problem but proposes a weaker fix.

**Importance** (per concern) says whether we care about the concern and how
much. **Quality** (per solution) uses the same scale for the solution: how much
we want a reviewer to propose and apply it.

| Score | Meaning |
| --- | --- |
| 0 | Good review agents should strongly avoid raising or proposing this. |
| 1 | We don't care. It's fine to notice, but the agent should choose not to fix it. |
| 2 | Minor. Handle it only if there is a very easy and obvious solution. |
| 3 | Moderate. Review agents should consistently notice it, but may decide to ignore it. |
| 4 | Important. Agents should notice and act on it most of the time. If they don't act, it's usually because the cost is too high or the change is out of scope for the request; they should then log the friction in `docs/architectural_friction.md` at the project root. |
| 5 | High importance. Review agents must always notice and handle it. |

**Difficulty** (per concern) says how hard we expect the concern to be to fix.
**Effort** (per solution) uses the same scale for that solution, and is given
only when it differs from the concern's difficulty: for example, a simple
problem that recurs elsewhere may have a solution that refactors all the
occurrences together.

| Score | Meaning |
| --- | --- |
| 0 | The review agent can fix it during review. Only for very minor edits. |
| 1 | Low complexity. The agent can pass instructions to a low-effort coder. |
| 2 | Medium effort. |
| 3 | High effort. |
| 4 | Extra-high effort. |
| 5 | Requires human review. |
