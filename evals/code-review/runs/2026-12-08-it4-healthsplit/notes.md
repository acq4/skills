# Iteration 4: design 1 + intent-as-claim frame line, split vs health-split

Run `wf_d906deda-bfe`, 1 rep, 5 configs x {split, health-split}. All 10 graded; every config ran at its named model/effort.

## Results

| | split (2 agents) | health-split (6 agents) |
|---|---|---|
| mean recall | 0.37 | **0.59** |
| missed must-catch (over 5 configs) | 12 (#11 x5, #2 x3, #13 x2, #15 x2) | **2** (#11 x2) |
| zero hits | 5 | 5 (#22 x4, #37 x1) |
| over-action | 7 | 9 |
| output tokens | 238k | 478k |

- **Health-split wins in every config:** sonnet-medium 0.50 vs 0.37, sonnet-high **0.68** vs 0.38, opus-medium 0.55 vs 0.43, opus-high 0.57 vs 0.31, opus-xhigh 0.63 vs 0.34.
- sonnet-high health-split is the best cell of any iteration, at 61k output tokens; opus-xhigh health-split costs 4x that for less.
- **The intent-as-claim frame line made no measurable difference:** split 0.37 here vs 0.40 in iteration 1. The gain comes from the sub-passes.
- Health-split reviews report more findings (14-20) with almost none unmatched (0-2 per review), so the extra passes add real concerns rather than noise.

## Failure patterns (health-split)

- Remaining misses are mostly correctness-side: #28 (silent infinite-delay fallback, imp 4) 0/5, #24 (no test comparing two paths that must agree, imp 4) 1/5, #32 (repeated copies on a hot path) 0/5, #21 (scanning unsettled data) 2/5. Correctness is still a single pass while health got five.
- Zero hit #22 ("partial frames may not need final timestamps") appears in 4/5: a premise-style finding the human rated not worth raising. The premises lens produces it.
- Importance MAE rose a little (1.25-1.50).

## Next

Iteration 5: split correctness into bugs, tests and performance passes (full-split, 8 agents), with health-split unchanged as the control.
