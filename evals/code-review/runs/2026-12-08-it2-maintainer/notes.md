# Iteration 2: maintainer's judgment (design 2)

Run `wf_72d77729-2ef`, 1 rep, 5 configs x {split, combined}. All 10 graded; every config ran at its named model/effort.

## Results

- Close to design 1, a little lower on split (0.29-0.42 vs 0.34-0.49); within single-rep noise.
- Split still beats combined everywhere except a near-tie at sonnet-medium (0.29 vs 0.25).
- opus-high-split and opus-xhigh-split tie at 0.42; xhigh costs ~2.7x the output tokens.
- Token use is about the same as design 1: the short lens doesn't make reviewers cheaper.

## Failure patterns

- The same must-catch concerns are missed as in design 1: #11 9/10, #2 8/10, #13 6/10, #15 5/10. Two very different lens wordings miss the same things, so the gap is not in the lens checklist.
- Zero-importance hits: #37 three times.
