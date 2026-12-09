# Grader audit: it1-checklists, PR 652, two keys

Run dir: /home/martin/src/acq4/skills/evals/code-review/runs/2026-12-08-it1-checklists/
Dataset: /tmp/claude-1000/s/503268760237/scratchpad/fixture652/dataset.json

I compared each finding with the concern text and with the concern's `source` block. The source shows which reviewer statements the human counted toward each concern, and that is the best guide to how generous "credit 1" is meant to be.

## opus-high-split-r1

**Verdict: minor disagreements.** The grader got all 12 concern matches right. Deduplication is correct: correctness F2 and code-health F2 are merged into F2. Every importance and action value was copied correctly. For the merged F2 the grader took the code-health copy (importance 4, fix) rather than the correctness copy (2, ask_human). That is a defensible "most complete statement" call, because the code-health copy carries both solutions that match 1.1 and 1.2. Two solution credits are off by half a point.

Disagreements (2):

- F5, solution F5.1 -> 31.1: the grader gave credit 1; it should be 0.5. 31.1 is "try/finally **and add a test for that path**". F5.1 proposes only the try/finally, which is the "weaker form of a good solution" case in the grader prompt.
- F6, solution F1.2 -> 17.1: the grader gave credit 0.5; it should be 1. F1.2 has `_computeFrameTimes` take its on-edges from `_ExposureEdges` run over the whole row. That gives one definition used by both paths, which is exactly what 17.1 asks for, only with a different choice of where the definition lives.

Checked and agreed (borderline calls the grader made correctly):

- F1 (`asMetaArray` returns outside its lock) is correctly unmatched. C37 and C39 concern `asArray`, and no concern covers `asMetaArray`.
- F4 (settleSpecs `!` indicator when there is no DAQ input) is correctly unmatched.
- F6 -> C20 at credit 1. The finding states both the buggy `exd < 0.5` rule and the unused `txLen`/`expLen`, and calls line 1048 something to fix. The C20 source credits CH2 for merely "noting it".
- F7 -> C15 at credit 1. The C15 source is literally "CH1 (in passing)" plus B3's "either one can silently drop an update". F7's "skipped silently ... debugging 'why didn't this frame show up'" is the same statement.
- F12 -> C4 at credit 1, with solution 0.5 on 4.1. The C4 source credits CH1 "(partly)" for exactly this two-path observation and the "construct complete=False, then `_finish`" suggestion.
- F8 -> C25 and C26: both are explicitly named, including bufferedChannels vs hasColumn.
- F3 -> C30, with solutions 30.2 and 30.1: correct. F3 describes the off-edge wait but does not say it is unnecessary, so not matching C19 is right.
- Possible C3 match from F2 ("two policies depending on device type") is correctly not credited. C3 is about duplicated accumulator structure; F2 only touches the failure-rule symptom, which C3 hands off to C1.

### Importance-5 concerns (2, 11, 13, 15)

Three of the four were genuinely caught, and the grader credited them correctly:

- C2 by code-health F5 (grader F9). It says the identity premise drives the mutable-result machinery, that camera results are cheap reference lists, and that the dock keys on `(id(result), settled)`. It proposes immutable snapshots, which matches 2.1 at credit 1.
- C13 and C15 by code-health F3 (grader F7): two skip-if-busy lock layers that silently drop updates.

C11 (`validFrames` in `info()`) is a real miss. Neither file mentions `validFrames` or `info()`. One caveat on C13: F7 rates it importance 3 rather than 5, and it proposes dropping the `tryLock`, which the C13 explanation says has a real job. Neither review mentions that `Manager._partialEmitLock` already serializes `partialResult()` calls. The correctness preamble also signs off on the lock order ("has no cycle") without asking whether both locks are needed.

## sonnet-medium-combined-r1

**Verdict: grader reliable.** All four findings match the right concerns. Every importance and action value was copied correctly, and every solution match is right apart from the one credit below.

Disagreements (1):

- F2 -> C20: the grader gave credit 0.5, saying the review mentions it "only as evidence for the docstring problem". It should be 1. The review says the off-edge rule (`exd < 0.5`) "is true for almost every sample" and that its output feeds only `txLen`/`expLen`, "which never feed the frame times". That is the whole C20 problem, and it is the same depth of mention the dataset credits to CH2. The grader gave opus-high-split's equivalent statement credit 1, so the two runs are also inconsistent with each other.

Checked and agreed:

- F3 -> C21 at 0.5: same place, but the reason given is performance rather than the zero-fill invariant. This is redundant anyway, since F4 matches C21 at 1.
- F4 -> C23 at 0.5. "Mean-of-empty-slice and framePeriod extrapolation ... meaningless in partials" names the place. It does not mention the 0/0 warning or the warning-suppressing test fixture.
- F1.2, F4.2 and similar solutions are correctly left unmatched: "document the camera exception" and "comment the invariant" have no reference solution under the matched concerns.

### Importance-5 concerns (2, 11, 13, 15)

All four misses are real. The review does more than miss C13: its preamble praises the locking ("the lock discipline avoids deadlock: `_partialLock` is only try-acquired by the reader..."). It never mentions the two skip layers, that skipped updates are silent, or the `_partialEmitLock` redundancy, so C13 and C15 have nothing to match. The nearest thing to C2 is F1.2 ("keep the fallback and document that camera results are the exception to 'partial is final'"). That treats identity as a given and says nothing about the cost of the machinery behind it, so it does not describe C2. Nothing mentions `validFrames` or `info()` (C11).

## Cross-run note

The two runs disagree on how much credit a supporting-detail mention of a concern earns: C20 got 1 in one run and 0.5 in the other for equivalent text. The dataset's `source` blocks credit "in passing" or "noted it" mentions (C15, C20, C4 "partly"). It may be worth telling the grader in the prompt that such a mention earns full concern credit when it states the defect itself.
