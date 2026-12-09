# Design comparison (iterations 1-3)

Same fixture (PR 652, Camera.py), same grader (Opus xhigh), 1 rep per cell. Recall is importance-weighted over concerns rated 3+; "missed 5s" counts the five must-catch concerns (2, 11, 13, 15, 17) left unmatched; output tokens are summed over the key's reviewer agents.

## Split (correctness + code-health, two agents)

| config | d1 checklists | d2 maintainer | d3 sketch |
|---|---|---|---|
| sonnet-medium | 0.34 / 1 / 15k | 0.29 / 2 / 20k | 0.32 / 1 / 10k |
| sonnet-high | 0.45 / 1 / 33k | 0.40 / 3 / 31k | 0.36 / 4 / 28k |
| opus-medium | 0.34 / 2 / 19k | 0.36 / 2 / 23k | 0.34 / 4 / 24k |
| opus-high | **0.49** / 1 / 43k | 0.42 / 1 / 40k | 0.27 / 4 / 36k |
| opus-xhigh | 0.37 / 4 / 112k | 0.42 / 1 / 110k | 0.32 / 4 / 97k |
| **mean** | **0.40** | 0.38 | 0.32 |

## Combined (one agent)

| config | d1 checklists | d2 maintainer | d3 sketch |
|---|---|---|---|
| sonnet-medium | 0.14 / 4 / 11k | 0.25 / 3 / 8k | 0.23 / 3 / 7k |
| sonnet-high | 0.34 / 4 / 21k | 0.18 / 4 / 19k | 0.39 / 2 / 18k |
| opus-medium | 0.18 / 4 / 10k | 0.19 / 4 / 11k | 0.20 / 4 / 12k |
| opus-high | 0.22 / 4 / 25k | 0.24 / 4 / 21k | 0.22 / 4 / 21k |
| opus-xhigh | 0.33 / 3 / 65k | 0.22 / 4 / 47k | 0.22 / 4 / 60k |
| **mean** | 0.24 | 0.22 | 0.25 |

Cells: recall / missed 5s / output tokens.

## Findings

- **Split beats combined clearly** in designs 1 and 2 (0.40 vs 0.24, 0.38 vs 0.22). Combined reviews accept the design more often and report fewer findings. This meets the condition for testing code-health sub-passes.
- **Lens wording matters less than the split.** Designs 1 and 2 differ hugely in wording and land within noise of each other.
- **Design 3 hurt.** Sketching from the stated intent inherits the intent's premises (see it3 notes).
- **Four must-catch concerns resist every design:** #11 (redundant metadata), #2 (the same-object premise), #13 (lock machinery), #15 (silent skip). Grader audit (it1) confirms these are real misses.
- **Effort:** opus-xhigh is never the best cell and costs 2.5-3x opus-high. sonnet-high is close to opus-high on design 1 at ~3/4 the tokens. Zero-importance hits are rare everywhere (0-1 per review).

## Choice

Refine **design 1 (checklists), split**, carrying two lessons into iterations 4-6:

1. Add a `health-split` variant: one agent each for simplicity, duplication, architecture, premises and maintainability, each its `code-health.md` bullet grown into a short lens. Premises gets its own pass because premise findings are the most-missed class. (The plan listed four sub-passes; premises is added as a fifth for that reason.)
2. In the shared frame, treat the stated intent as a claim to check rather than a spec to work from (lesson from design 3).
