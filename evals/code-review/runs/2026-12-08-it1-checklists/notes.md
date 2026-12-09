# Iteration 1: lens checklists (design 1)

Run `wf_6bdcc46f-02e`, 1 rep, 5 configs x {split, combined}. All 10 graded; every config ran at its named model/effort.

## Results

- Split beats combined in every config (recall 0.34-0.49 vs 0.14-0.34). Combined reviews report fewer findings (4-9 vs 8-13) and miss 3-4 of the 5 must-catch concerns.
- Best: opus-high-split (0.49, 1 missed 5) and sonnet-high-split (0.45, 1 missed 5, ~3/4 the output tokens).
- opus-xhigh is no better than opus-high and costs 2-3x the tokens; it over-acts more (3 over-action hits vs 0-1).
- Concern 17 is caught by every config.

## Failure patterns

- Must-catch misses across the 10 configs: #11 (`validFrames` carries no information) 9/10, #2 (same-object contract makes the result a synchronization subsystem) 7/10, #13 (nested try-and-skip locks) 6/10, #15 (skipped partial update leaves no trace) 6/10.
- #11 is a "this metadata is redundant" finding: reviewers accept added metadata as harmless.
- #2/#13/#15 are premise and machinery findings; combined reviews tend to accept the design (sonnet-medium-combined's summary praises the lock design).
- Zero-importance hits are rare (#22 twice, #37 once).

## Grader sanity check

Opus audit of opus-high-split-r1 and sonnet-medium-combined-r1 against the reviews (`grader-audit.md`): concern matches, importance and action values all correct; 3 disagreements, all half-point solution credits (F5.1->31.1 should be 0.5, F1.2->17.1 should be 1; sonnet F2->C20 should be 1). The importance-5 misses checked are real reviewer misses, not grader errors.
