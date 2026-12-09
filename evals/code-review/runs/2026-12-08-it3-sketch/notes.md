# Iteration 3: sketch and compare (design 3)

Run `wf_fcd077af-2d8`, 1 rep, 5 configs x {split, combined}. All 10 graded; every config ran at its named model/effort.

## Results

- Worst split recall of the three designs (mean 0.32 vs 0.40 and 0.38); combined about the same (0.25).
- Must-catch misses got worse, not better: 4 of 5 missed in four of five split configs. Totals over 10 configs: #11 10/10, #2 9/10, #13 8/10, #15 7/10.
- Fewer findings per review (5-10) and fewer over-action hits (7 total vs 11).
- sonnet-high-combined (0.39, 2 missed) is the one bright spot, and the best combined score in any iteration; with one rep it may be noise.

## Failure patterns

- The procedure was aimed at premise findings (#2, #13), but sketching "the simplest change that would meet the stated intent" builds the intent's own premises into the sketch. Here the stated intent asserts the contract that #2 questions, so the sketch inherits it and the comparison can't flag it.
- Lesson for refinement: treat the stated intent as a claim to check, not a spec to sketch from.
