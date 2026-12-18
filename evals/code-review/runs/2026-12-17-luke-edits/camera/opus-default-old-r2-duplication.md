# Duplication review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: duplication. Line numbers refer to the head revision.

### F1. The exposure-edge rule and the "precise timing" condition are a second, hand-kept copy of `frameTimes()`, and the copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 839–850 (`_settledFrameCount`), 865–903 (`_ExposureEdges`), copied from 1036–1076 (`_computeFrameTimes`: edge detection at 1039–1049, trigger condition at 1057–1060); test oracle `completePulses` in acq4/devices/Camera/tests/test_camera_partial_results.py:31–43 is a third copy.
- **Scope:** in-diff
- **Problem:** Whether a frame counts as settled depends on rules that `_computeFrameTimes` applies again, written separately in each place:
  - *When exposure times are used:* `_preciseTimingApplies` restates the negation of frameTimes' `triggerMode == "Normal" and not triggerProtocol` branch, with its own `"Normal"` default and its own test for whether the channel is present (`"exposure" in self.bufferedChannels` instead of `daqResult.hasColumn("Channel", "exposure")`). Its docstring says it must match frameTimes ("True if CameraTaskResult.frameTimes() will take frame times from the exposure channel"), but nothing enforces that.
  - *Edge rule:* `_ExposureEdges` re-derives on-edges (`exd > 0.5`, index + 1), the `startsHigh`/`triggerProtocol and ex[0] > 0.5` rule that puts sample 0 first, and the int32 cast. Its docstring says it "uses CameraTaskResult.frameTimes()' edge rule … an off-edge, less by more than 0.5". frameTimes actually detects off-edges with `exd < 0.5` (line 1048), which matches every sample that is not a rising edge. So the claim is already false. Today this does no harm only because frameTimes uses `offTimes` just for `txLen`/`expLen`, which nothing reads. The test oracle `completePulses` repeats the incremental copy (`< -0.5`) and also says it computes what "frameTimes() would see", so it checks one copy against itself and not against frameTimes.
  - **Cost of drift:** the stated contract is "settled means final", with frames held back until the exposure data that explains their timing has settled. If anyone changes the trigger condition, the default trigger mode, the edge threshold or the sample-0 rule in `_computeFrameTimes` without also changing `_preciseTimingApplies` and `_ExposureEdges`, partials will publish frames whose times change in the final result, or will hold back frames that are already final. `getResult()` checks only that the frame objects are the same (`_isPrefixOf`), never their times, so the mismatch would not be reported. The only guard is `test_partial_frame_times_are_final_times`, and it runs on a single synthetic trace.
- **Importance:** 4 — the guarantee this change is built on depends on three hand-synchronized copies of a timing rule, and the docstrings already describe a rule the code does not follow.
- **Action:** fix
- **Solutions:**
  - **F1.1** Pull the rules into one place used by both sides. Have `_computeFrameTimes` compute its on-edge indices with the same helper as `_ExposureEdges` (e.g. a pure `_exposureEdges(ex, startsHigh) -> (on, off)` that `_ExposureEdges.update` calls on each new slice, or feed `_ExposureEdges` the whole row once and read its `onEdges`). Have frameTimes' precise branch call one shared predicate (e.g. a module function `_isTriggered(camCmd)`) that `_preciseTimingApplies` also uses.
  - **F1.2** If off-edges should stay `exd < 0.5` in frameTimes (a legacy-output decision), say so in `_ExposureEdges`'s docstring and stop claiming it uses frameTimes' rule. Change the test oracle so it derives settledness from `frameTimes()` on the final trace instead of re-implementing the edge rule.

### F2. The rule for completing the partial object is implemented a second time in CameraTask, and it handles disagreement differently from `ResultAccumulator`

- **Where:** acq4/devices/Camera/Camera.py:764–791 (`getResult`), 949–961 (`_isPrefixOf`, `_finish`); compare acq4/devices/DAQGeneric/resultAccumulator.py:158–214 (`getResult`/`_fail`/`_finish`).
- **Scope:** in-diff
- **Problem:** The contract "the object `partialResult()` published is the object `getResult()` returns, and a disagreement with final data is logged and raised" is written twice. DAQ devices go through `ResultAccumulator`. The camera has its own copy in `CameraTask.getResult`/`CameraTaskResult._finish`, with its own completion flag, its own lock discipline and its own mismatch policy, and the two have already drifted:
  - On mismatch the camera logs a *warning* and returns a *new* object ("returning a new object"). `ResultAccumulator._fail` logs an error and raises `RuntimeError`, which is what the stated intent promises ("`getResult()` logs and raises instead of returning a different object"). A consumer holding the partial camera result is left with an orphaned object and gets no error.
  - `ResultAccumulator` bounds the wait for a listener that holds the result (`_FINISH_LOCK_TIMEOUT`, then raise). The camera's `_finish` waits on `self.lock` with no limit, although the intent lists "a chunk listener holds the result too long" as a loud failure.
  - A test (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`) pins the camera's divergent behavior.

  Each later change to the policy (new checks, error messages, timeouts) has to be made in both places.
- **Importance:** 3 — two implementations of the same documented contract that already behave differently, and the camera's behavior contradicts the stated intent.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Make the camera follow the shared policy: on `not _isPrefixOf(frames)`, log an error and raise as `ResultAccumulator._fail` does (ideally through one shared helper), and acquire `result.lock` with the same bounded timeout. Update the test.
  - **F2.2** If returning a new object is intended for cameras (frames come from a separate thread, not the DAQ), record the exception in the stated intent and in `getResult`'s docstring so the two policies are deliberately different rather than drifted.

### F3. `_resultComplete` duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 784–785, 799, 804; `SettlementMixin.isComplete()` set via `_setComplete()` at 925, 961.
- **Scope:** in-diff
- **Problem:** CameraTask keeps a boolean that records the same fact as the completeness flag the result object already carries. Today both are set together under `_partialLock` in `getResult`, so they agree. But a future path that completes a result (or swaps `resultObj`) without updating both would make `partialResult()` keep refreshing a finished object, or make `getResult()` redo the finish and the camera restart. The previous code used `resultObj is None` alone as the "done" marker.
- **Importance:** 2 — low drift risk right now, but it is a second flag beside a status that already exists.
- **Action:** fix
- **Solutions:**
  - **F3.1** Drop `_resultComplete` and test `self.resultObj is not None and self.resultObj.isComplete()` (a small `_isComplete()` helper keeps the call sites short).

### F4. "Install frames" steps are repeated in `__init__`, `_updatePartial` and `_finish`, and the settled count is stored beside `len(self._frames)`

- **Where:** acq4/devices/Camera/Camera.py:913–925 (`__init__` resets the four cache fields and sets `frames` settled), 927–931 (`_clearCaches` with the same four fields), 933–947 (`_updatePartial`), 954–961 (`_finish`).
- **Scope:** in-diff
- **Problem:** `_clearCaches` copies field for field the cache initialization in `__init__`. If a cache field is added to one and not the other, a stale `_frameTimes`/`_marr` from an earlier partial survives into the final result. All three places also do the same sequence: assign `_frames`/`_daqResult`, clear caches, `_setSettled("frames", len(frames))`. In this class, `settlement()['frames']` is always `len(self._frames)` (and `info()['validFrames']` recomputes it), so the stored count is a copy that every assignment to `_frames` has to update by hand.
- **Importance:** 2 — a small class where the copies are easy to keep in step, but the fix is trivial.
- **Action:** fix
- **Solutions:**
  - **F4.1** Have `__init__` call `_clearCaches()`, and add one `_setFrames(frames, daqResult)` method (assign, clear caches, set settled) that `__init__`, `_updatePartial` and `_finish` all use.

### F5. "Fixed-count acquisitions deliver frames only at the end" is encoded twice, in different ways

- **Where:** acq4/devices/Camera/Camera.py:809–811 (`partialResult`: `getattr(self._future, "peekAtResult", None)`), 821–822 (`settleSpecs`: `self.fixedFrameCount is not None`).
- **Scope:** in-diff
- **Problem:** `settleSpecs()` derives "frames never settle during the run" from the command (`fixedFrameCount`). `partialResult()` derives the same thing from the shape of the future (duck-typing for `peekAtResult`). If the fixed-count future ever gains `peekAtResult`, or a non-fixed path returns a future without it, the TaskRunner `!` report will say frames won't update when they do, or the reverse. The `getattr` also hides the dependency on which future `configure()`/`start()` created.
- **Importance:** 2 — two encodings of one fact that can drift silently, but the fix is easy.
- **Action:** fix
- **Solutions:**
  - **F5.1** Branch on `self.fixedFrameCount is not None` in `partialResult()` (no arrived frames) and call `self._future.peekAtResult()` directly otherwise.
