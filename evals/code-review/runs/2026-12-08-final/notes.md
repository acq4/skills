# Final sweep: full-split, 2 reps

Run `wf_01089ce7-0fc`, skill at `dc3f519` (same `reviewing-code` as iteration 6), lens variant full-split (bugs, tests, performance, simplicity, duplication, architecture, premises, maintainability), 5 configs x 2 reps. All 10 graded; every config ran at its named model/effort.

## Per config (mean of 2 reps)

Recall by Difficulty band is Importance-weighted recall over the concerns rated Importance 3 or more with that Difficulty. No such concern has Difficulty 0 or 5. The band columns are the mean over the two reps of `weighted_recall_by_difficulty` from `scores.json`. Must-catch (Importance 5) concerns by band: D2 #11; D4 #2, #13, #15, #17; none in D1 or D3.

| config | output tok / review | recall | D1 | D2 | D3 | D4 | Importance-5 misses (2 reps) | zero-rated concerns hit (2 reps) |
|---|---|---|---|---|---|---|---|---|
| sonnet-medium | 36k | 0.56 | 0.17 | 0.63 | 0.49 | 0.70 | #11 | none |
| sonnet-high | 95k | 0.67 | 0.53 | 0.70 | 0.57 | 0.76 | none | #22 |
| opus-medium | 61k | 0.61 | 0.34 | 0.46 | 0.53 | 0.87 | #11 x2 | #22 x2 |
| opus-high | 116k | 0.70 | 0.53 | 0.61 | 0.68 | 0.86 | none | #35 |
| opus-xhigh | 296k | 0.57 | 0.34 | 0.45 | 0.65 | 0.72 | #11, #15 x2 | #22 x2 |

Importance-4 misses (2 reps): sonnet-medium #3, #26, #28 x2; sonnet-high #3, #28 x2; opus-medium #3, #4, #28 x2; opus-high #28 x2; opus-xhigh #28 x2. #28 (silent infinite-delay fallback) is missed by every review.

## Choosing a config per Difficulty

The planned rule, "cheapest config with no Importance-5 misses in that band", does not separate configs on this data. D0, D1, D3 and D5 contain no Importance-5 concern, so every config passes them, and in D4 sonnet-medium passes while missing more Importance-4 concerns than sonnet-high. Applied band by band it would put sonnet-medium at D4 and sonnet-high at D2, which reverses the intent.

Applied cumulatively (a change of Difficulty d carries concerns of Difficulty d and below), sonnet-high is the cheapest config with no Importance-5 miss from D2 up. Below D2 the rule passes everyone by default; sonnet-medium's D1 recall (0.17 against 0.53) and its miss of #26 (Importance 4, Difficulty 1) argue against using it there. Result: sonnet at high effort for every Difficulty.

opus-high is the only other config with no Importance-5 miss. It scores higher on D3 and D4 (0.68 / 0.86 against 0.57 / 0.76) for about 20% more output tokens on a more expensive model. opus-xhigh is again the worst value: the most tokens, and the most must-catch misses.

## Across the final sweep and iteration 6

Zero-rated concern hits fell further: 6 in 10 reviews here, against 6 in 5 full-split reviews in iteration 6. Mean full-split recall: 0.62 (here), 0.65 (it6), 0.62 (it5).
