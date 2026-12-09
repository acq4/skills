# Maintainability review: acq4/devices/Camera/Camera.py

Range: `mini-rig` 175c16bf..`claude/partial-task-results` 8fe76c61, limited to `acq4/devices/Camera/Camera.py`. Line numbers refer to the head version.

### F1. Camera `getResult()` quietly swaps in a different object, which its docstring and the PR's failure contract both rule out

- **Where:** acq4/devices/Camera/Camera.py:764–791 (docstring 765, fallback 776–783)
- **Scope:** in-diff
- **Problem:** The docstring says `getResult()` returns "the object partialResult() returned, if any". But when the final frames are not an extension of the published ones, it logs a warning, builds a new `CameraTaskResult`, and returns that. Any dock or handler still holding the partial object is left with a result whose `isComplete()` stays False and whose frames never update again. The only trace is a warning line. The DAQ side (`resultAccumulator._finish` / `_fail`) handles the same situation by logging an error and raising `RuntimeError`, and the stated intent ("Loud failures ... getResult() logs and raises instead of returning a different object") describes that behaviour for every device. Someone debugging a camera dock that never shows the final frame would trust the docstring and the PR text, assume the identity guarantee holds, and look in the wrong place. The camera path also has no counterpart to the DAQ path's `_FINISH_LOCK_TIMEOUT`: `_finish` waits on `result.lock` with no time limit while `_partialLock` is held, so a listener that keeps holding the result lock stalls `getResult()` without any message. (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object` pins the current behaviour, so the divergence looks deliberate. Either the code or the docs are wrong.)
- **Importance:** 3: a consumer can be left holding an orphaned result, and the docs say the opposite of what the code does.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Match the DAQ contract: log an error and raise `RuntimeError` when the final frames do not extend the partial ones, and update the test to expect the raise.
  - **F1.2** If keeping the fallback is intended, say so in the `getResult()` docstring and in the PR's failure contract ("may return a new object, and the partial one never completes"), and log at error level.

### F2. `_ExposureEdges` claims to apply `frameTimes()`'s edge rule, but its off-edge rule is different, and nothing explains why a falling edge is needed

- **Where:** acq4/devices/Camera/Camera.py:865–903 (docstring 866–871), compared with 1048
- **Scope:** in-diff
- **Problem:** The class docstring says it "Uses CameraTaskResult.frameTimes()' edge rule", with an off-edge being a sample that is lower than the previous one by more than 0.5. `frameTimes()` actually finds off times with `exd < 0.5` (line 1048), which matches every sample that is not a rising edge, not only falling ones. The precise frame times in `frameTimes()` come from on-edges alone, and its off times only feed `txLen`/`expLen`, which are never used. So the rule "a frame is settled once its pulse has a later falling edge" (`completePulses`) is a choice made here, not something taken from `frameTimes()`, and the code never says why it waits for the falling edge. A maintainer who follows the docstring to `frameTimes()` finds a different rule. They could then "fix" one side to match the other: either change `_ExposureEdges` to the `< 0.5` rule, which breaks settlement, or decide the class is wrong. The test oracle `completePulses` in test_camera_partial_results.py repeats the same claim ("that frameTimes() would see as complete").
- **Importance:** 3: an unverified claim of equivalence that points the next reader at the wrong reference.
- **Action:** fix
- **Solutions:**
  - **F2.1** Reword the docstring: on-edges follow `frameTimes()`'s rule (including the `startsHigh` sample-0 case), and a pulse counts as complete once a later falling edge (`diff < -0.5`) is seen. Add one line on why completeness is required before a frame counts as settled. Make the same correction in the test oracle's docstring.

### F3. `_preciseTimingApplies()` restates `frameTimes()`'s trigger condition by hand

- **Where:** acq4/devices/Camera/Camera.py:831–837; 1058–1063 (the `frameTimes()` branch that decides between camera timestamps and exposure times)
- **Scope:** in-diff
- **Problem:** The docstring promises "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". That holds only because the same `triggerMode != "Normal" or triggerProtocol` test is written out separately in both methods. `frameTimes()` even has a placeholder `pass` branch for Normal mode ("Can we make a good guess about frame times..."), which openly invites someone to change exactly this condition. Whoever fills it in would not know that `_preciseTimingApplies` must change too. Partial frames would then be marked settled under camera timestamps and have their times rewritten at the end, which breaks the "settled means final" guarantee. The mode-parametrised tests would catch it only for the modes they cover.
- **Importance:** 2: an easy fix that removes the need to keep two copies in step.
- **Action:** fix
- **Solutions:**
  - **F3.1** Pull the trigger test out into one helper (for example a module-level `_framesTimedByExposure(camCmd)`), and have both `frameTimes()` and `_preciseTimingApplies()` call it.

### F4. `partialResult()` uses a `peekAtResult` capability probe where `settleSpecs()` uses `fixedFrameCount` for the same distinction

- **Where:** acq4/devices/Camera/Camera.py:809–811, 821
- **Scope:** in-diff
- **Problem:** `settleSpecs()` reports frames as never settling because `self.fixedFrameCount is not None`. `partialResult()` decides the same thing with `getattr(self._future, "peekAtResult", None)`, a duck-typed check on the future's type, plus a comment. These are two expressions of one fact. If the fixed-count future ever gains `peekAtResult` (or the indefinite one loses it), partials and `settleSpecs()` would disagree, and the TaskRunner `!` report would say frames never update while they do (or the reverse). A reader also has to work out which future types have the method in order to understand the branch.
- **Importance:** 2: an easy, obvious fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()` and drop the getattr and its comment.

### F5. `_clearCaches()` duplicates the cache fields set up in `__init__`

- **Where:** acq4/devices/Camera/Camera.py:918–921, 927–931
- **Scope:** in-diff
- **Problem:** `__init__` resets `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` itself instead of calling `_clearCaches()`. Someone adding a new cached value would add it in `__init__` and could miss `_clearCaches()`. Partial results would then serve that value from stale frames after `_updatePartial`/`_finish`, which is exactly the bug class the method exists to prevent.
- **Importance:** 2: a trivial fix that keeps one list of caches.
- **Action:** fix
- **Solutions:**
  - **F5.1** Call `self._clearCaches()` from `__init__` in place of the four assignments.
