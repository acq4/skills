# Iteration 5: health-split vs full-split

Run `wf_b835bfc1-2ad`, 1 rep, 5 configs x {health-split (6 agents), full-split (8 agents: bugs, tests, performance + 5 health)}. All 10 graded; every config ran at its named model/effort.

## Results

| | health-split | full-split |
|---|---|---|
| mean recall | 0.59 | 0.62 |
| missed must-catch (5 configs) | 3 (#11 x2, #15) | 4 (#11 x3, #15) |
| zero hits | 8 (#22 x5, #35 x3) | 7 (#22 x4, #35 x3) |
| over-action | 5 | 9 |
| findings per review | 13-22 | 22-28 |
| output tokens | 489k | 645k |

- **Health-split reproduces:** 0.59 here, 0.59 in iteration 4.
- **Full-split adds little on average** (+0.02) for 32% more output tokens, more findings and more over-action. It does pick up the test-gap and hot-path concerns (#24, #32) more often; #28 (silent infinite-delay fallback) is still never caught.
- Best cell of any iteration: sonnet-high full-split 0.74, 0 missed 5s, 90k output tokens.
- opus-xhigh costs 4-5x sonnet-high for lower recall in both variants.

## Failure patterns

- **Zero hits are the main remaining noise**, 2-3 per review:
  - #22 ("partial frames may not need final timestamps") comes from the premises lens nearly every time. The human's reason for rating it 0: a core service must serve plausible future users, not only current consumers.
  - #35 ("the refactor split adds diff noise") comes from the simplicity/maintainability lenses: a complaint about how the diff reads, not about the code after the change.
- Importance MAE stays around 1.3-1.4.

## Next

Iteration 6: (1) premises lens weighs plausible future callers of code others build on; (2) frame judges the code as it will stand after the change, not how the diff reads; (3) drop the intent-as-claim frame line, which showed no benefit in iteration 4 and may encourage premise-questioning like #22. Run health-split and full-split again.
