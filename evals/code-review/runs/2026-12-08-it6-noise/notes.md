# Iteration 6: noise reduction

Run `wf_67dc6f89-c30`, 1 rep, 5 configs x {health-split, full-split}, skill at `f6b795c`. All 10 graded; every config ran at its named model/effort.

Changes from iteration 5: the premises lens weighs plausible future callers of code that much else builds on; the frame judges the code as it will stand after the change, not how the diff reads; the intent-as-claim frame line is gone.

## Results

| | health-split | full-split |
|---|---|---|
| mean recall | 0.57 (it5 0.59) | 0.65 (it5 0.62) |
| missed must-catch (5 configs) | 2 (#11, #2) | 2 (#11, #15) |
| zero hits | 6 (#22 x3, #35 x2, #37) | 6 (#22 x4, #35 x2) |
| over / under action | 4 / 8 | 7 / 4 |
| findings | 85 | 119 |
| output tokens | 420k | 627k |

Per cell, full-split: sonnet-medium 0.65, sonnet-high 0.68, opus-medium 0.60, opus-high 0.61, opus-xhigh 0.72. Health-split: 0.56, 0.54, 0.50, 0.72, 0.55.

- **Zero hits fell modestly:** 15 to 12 across both variants (#22 9 to 7, #35 6 to 4). #22 still comes from the premises lens. The new #37 ("`asArray()` used to return outside its lock") is a complaint about the code before the change, which the new frame line was meant to exclude.
- **#2 (the same-object contract) still lands:** 9 of 10 reviews match it; only opus-medium health-split missed it. The future-callers wording did not suppress it.
- **Full-split led both runs:** mean 0.63 over iterations 5 and 6 against 0.58 for health-split, and it covers the test-gap concern (#24) in 5 of 5 reviews both runs, against 1 and 0 for health-split. It costs about 45% more output tokens and produces more findings.
- #28 (silent infinite-delay fallback) was caught for the first time, once.
- opus-xhigh is again the most expensive cell by far (310k output tokens for full-split, 3x sonnet-high) for a 0.04 gain over sonnet-high in full-split and a loss in health-split.

## Next

Final sweep with full-split, all 5 configs, 2 reps.
