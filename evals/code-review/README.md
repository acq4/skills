# Code-review evals

Fixtures, sweep scripts and run notes used to tune the `reviewing-code`, `estimating-review-effort` and `code-review` skills.

## What this measures

Reviews of one change (PR 652's `Camera.py`) are graded against a human-annotated list of concerns (`data/code-review/pr-652-camera-suggestions.md`). The grader (`grader-prompt.md`, Opus at xhigh effort) only matches findings to concerns; `review_tools.score` and `review_tools.report` compute the metrics. The ones you will meet in the tables:

- **Recall:** Importance-weighted share of the concerns rated 3 or more that a review raised.
- **Must-catch misses:** concerns rated Importance 5 that a review did not raise.
- **Zero-rated hits:** concerns, or solutions, rated 0 that a review raised anyway; this is the noise measure.
- **Over / under action:** over means a review said "fix" for a concern the human rated Importance 1-2 and Difficulty 2 or more; under means a review raised a concern rated Importance 4 or 5 but proposed no action on it.

## Running it

Build the fixture, a detached worktree of the PR head plus `fixture.json`:

```
evals/code-review/make-fixture.sh <acq4-checkout> <out-dir>
```

It fetches the PR head from `origin`, uses `gh` for the stated intent, and prints the path of `fixture.json`.

Run a sweep by passing `sweep.js` inline to the Workflow tool. It reads `args.fixture` (the parsed `fixture.json`), `args.configs` (`[{model, effort}, ...]`), `args.variants` (`{variantName: [lens files]}`), `args.reps`, `args.runDir`, `args.skillDir`, `args.graderPrompt` and `args.datasetJson` (path to a file holding the output of `python -m review_tools.dataset`). `sweep.js` does not snapshot the skill: copy `skills/reviewing-code` into the run directory as `skill/` and point `args.skillDir` at it, so edits to the skills mid-run do not leak in. Each review is graded into `<key>.matches.json`.

Score a run:

```
PYTHONPATH=src python -m review_tools.report RUN_DIR data/code-review/pr-652-camera-suggestions.md --transcripts TRANSCRIPT_DIR
```

This writes `scores.json` and `summary.md` into the run directory.

The estimator eval is `estimate.js`, also run through the Workflow tool. It reads `args.skillFile`, `args.findings` (path to a file holding the output of `python -m review_tools.estimates findings DATA.md`, which writes to stdout, so redirect it to a file), `args.worktree`, `args.riskCommand`, `args.churn`, `args.humanRisks`, `args.configs` and `args.runDir`. Score one config's output with `python -m review_tools.estimates score DATA.md ESTIMATES.json`.

## Iterations

All rows use PR 652, 5 model/effort configs and 1 rep unless noted; recall is the mean over configs.

| run | tried | headline |
| --- | --- | --- |
| it1-checklists | design 1: lens checklists, split vs combined | split 0.40, combined 0.24 |
| it2-maintainer | design 2: maintainer's-judgment lenses | split 0.38, combined 0.22 |
| it3-sketch | design 3: sketch from the stated intent, then compare | worst: split 0.32, combined 0.25 |
| it4-healthsplit | design 1 + five health sub-passes | split 0.37, health-split 0.59 |
| it5-fullsplit | health-split vs full-split (adds bugs, tests, performance) | 0.59 vs 0.62 |
| it6-noise | wording changes to cut zero-rated hits | health-split 0.57, full-split 0.65 |
| final | full-split, 2 reps | 0.62; sonnet-high 0.67, no must-catch misses |
| luke-edits | edits from Luke's review of PR 652, A/B against `59a6128`, opus at default effort, 2 reps; also scored on `pr-652-luke-review.md` (whole PR, agent-rated) | Camera.py 0.69 → 0.71 (no regression); Luke's review 0.67 → 0.82 |

What we learned:

- Split lenses beat a combined pass by a wide margin; combined reviews accept the design and report fewer findings.
- Health sub-passes raised recall the most (0.37 to 0.59), and almost none of the extra findings were noise.
- Designing from the stated intent hurt: the sketch inherits the intent's premises.
- Splitting correctness into bugs, tests and performance added a little more recall and covered the test-gap and hot-path concerns, at about 45% more output tokens.
- opus-xhigh never paid for itself: it used the most tokens (3-5x sonnet-high) and scored lower recall than sonnet-high in every comparison except the iteration 6 full-split, where it scored 0.72 against 0.68.

The estimator run (`runs/2026-12-08-estimator/notes.md`): every config underestimates, sonnet is the most accurate and cheapest, and the risk lookup was barely used.

## Model/effort lines

Final sweep, full-split, mean of 2 reps. D1-D4 are Importance-weighted recall over concerns rated Importance 3 or more at that Difficulty, taken from `weighted_recall_by_difficulty` in each run's `scores.json`; no such concern has Difficulty 0 or 5.

| config | output tok / review | recall | D1 | D2 | D3 | D4 | Importance-5 misses (2 reps) | zero-rated concerns hit (2 reps) |
|---|---|---|---|---|---|---|---|---|
| sonnet-medium | 36k | 0.56 | 0.17 | 0.63 | 0.49 | 0.70 | #11 | none |
| sonnet-high | 95k | 0.67 | 0.53 | 0.70 | 0.57 | 0.76 | none | #22 |
| opus-medium | 61k | 0.61 | 0.34 | 0.46 | 0.53 | 0.87 | #11 x2 | #22 x2 |
| opus-high | 116k | 0.70 | 0.53 | 0.61 | 0.68 | 0.86 | none | #35 |
| opus-xhigh | 296k | 0.57 | 0.34 | 0.45 | 0.65 | 0.72 | #11, #15 x2 | #22 x2 |

The planned rule was "cheapest config with no Importance-5 misses in that Difficulty band". It did not separate configs: D0, D1, D3 and D5 hold no Importance-5 concern, so everyone passes them, and band by band the rule would put sonnet-medium at D4 and sonnet-high at D2. Applied cumulatively (a change of Difficulty d carries concerns of Difficulty d and below), sonnet-high is the cheapest config with no Importance-5 miss from D2 up. Below D2 sonnet-medium passes by default, but its D1 recall (0.17 against 0.53) and its miss of an Importance-4 concern at Difficulty 1 argue against it. Every row of the table in `skills/code-review/SKILL.md` is therefore sonnet at high effort. Opus-high is the only other config with no Importance-5 miss; it scores higher on D3 and D4 for about 20% more output tokens on a pricier model.

## Caveat

Everything here comes from one pull request, one file and one annotator. No concern has Difficulty 0 or 5, so those bands were never tested. The numbers draw lines for this kind of change and should be re-drawn as more annotated reviews arrive.
