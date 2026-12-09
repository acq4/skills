# Duplication review: acq4/devices/Camera/Camera.py

Change: `mini-rig` 175c16bf4865 .. `claude/partial-task-results` 8fe76c61063b (merge-base equals base). Line numbers refer to the file at head.

### F1. `_preciseTimingApplies` restates frameTimes' rule for when frame times come from the exposure trace

- **Where:** acq4/devices/Camera/Camera.py:831–837 (the copy), 1028–1031 and 1057–1065 (the original, in `_computeFrameTimes`); the copy is used at 823 and 841
- **Scope:** in-diff
- **Problem:** The decision whether a frame's time comes from the exposure trace is made in two places. `_computeFrameTimes` uses exposure times when `triggerMode != "Normal" or triggerProtocol` and the daqResult has an `"exposure"` column. `_preciseTimingApplies` spells out the same `camCmd` lookups and defaults again, and checks for the exposure channel through `bufferedChannels` rather than the result's columns. Its docstring states the coupling, but nothing enforces it. `settleSpecs()` and `_settledFrameCount()` both branch on the copy. The most likely next edit makes them drift: the Normal-mode branch of `_computeFrameTimes` is a `pass` placeholder whose comment asks whether frame times can be guessed without a trigger. If someone fills it in, `_preciseTimingApplies` still returns False. Partials then publish every arrived frame as settled, with camera-timestamp times, and the final result rewrites those times from the exposure trace. "Settled means final" breaks without any error: `getResult()` checks only frame identity (`_isPrefixOf`), and the only test comparing partial and final times (`test_partial_frame_times_are_final_times`) runs only the PRECISE configuration.
- **Importance:** 3 — the rule that decides whether a camera frame is settled has two copies kept in step by hand, and drift between them raises no error.
- **Action:** fix
- **Solutions:**
  - **F1.1** Have `_computeFrameTimes` ask the task (`self._task._preciseTimingApplies()`) instead of repeating the triggerMode/triggerProtocol test at 1057–1059, so one method owns the rule.
  - **F1.2** Or move the trigger half into a module-level `_usesExposureTiming(camCmd)` and call it from both places.

### F2. `_ExposureEdges` is a second implementation of frameTimes' exposure-edge detection

- **Where:** acq4/devices/Camera/Camera.py:865–903 (`_ExposureEdges`, especially 885–897), 845–847 (startsHigh taken from triggerProtocol), 1036–1049 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** Two copies of the same edge detection must agree. The settled frame count is the number of complete pulses that `_ExposureEdges` finds: it casts to int32, marks an on-edge where the step exceeds 0.5 at index + 1, and counts sample 0 when triggerProtocol is set and the trace starts high. The final times of those frames come from `_computeFrameTimes`, which runs its own copy of that detection over the whole trace. Frame i gets its final time `onTimes[i]` only if frameTimes finds at least i+1 on-edges. Otherwise its time is extrapolated from the mean pulse period, which changes as more pulses arrive. So if one copy's threshold, cast or sample-0 rule changes and the other does not, frames are either published as settled with times the final result then changes, or held back for no reason. The copies already disagree on paper: the `_ExposureEdges` docstring says it uses frameTimes' off-edge rule "less by more than 0.5" (`exd < -0.5`), but frameTimes uses `exd < 0.5` (1048), which matches every sample that does not rise. This is harmless today only because frameTimes' offTimes feed only `txLen`/`expLen`, which nothing reads. Drift that shows up only on noisy analog traces would also get past the tests, which use clean synthetic pulses.
- **Importance:** 3 — the rule that ties partial frames to their final times exists twice, and its docstring already misstates the original.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` get its on-edge indices from an `_ExposureEdges` run over the whole exposure row (expose its on-edge list). On-edge detection then exists once, and the incremental and whole-trace paths cannot differ. The on-edges it finds equal frameTimes' today, so final times do not change.
  - **F2.2** Or extract a function that returns the on/off edge indices of a run of samples, given the sample before it, and call it from both `_ExposureEdges.update` and `_computeFrameTimes`. Whichever fix is chosen, correct the docstring's off-edge claim.

### F3. The camera's rule for completing a partial result differs from the DAQ copy

- **Where:** acq4/devices/Camera/Camera.py:775–785 (`CameraTask.getResult`), 954–961 (`CameraTaskResult._finish`); acq4/devices/DAQGeneric/resultAccumulator.py:158–215 (`ResultAccumulator.getResult` / `_fail` / `_finish`)
- **Scope:** in-diff (the DAQ copy is outside the paths in scope)
- **Problem:** Completing a published partial result is implemented twice, with different policies:
  - **When the final data does not match the partial:** `ResultAccumulator` logs an error and raises `RuntimeError`. `CameraTask.getResult` logs a warning when the final frames do not extend the partial ones and returns a new object, so the published partial never reaches `isComplete()`.
  - **When the result is busy:** `ResultAccumulator` gives up after `_FINISH_LOCK_TIMEOUT` (2 s). The camera waits without limit on `_partialLock` and on `CameraTaskResult.lock`, which a consumer holds while inside `asMetaArray()`.

  The PR's stated contract matches only the DAQ copy: "getResult() logs and raises instead of returning a different object", and device tasks "publish the object getResult() will return". A consumer that keeps the partial result and waits for it to complete works for DAQ devices but never finishes for a camera after a mismatch. The camera behaviour is deliberate (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`), so which rule is right is a design question.
- **Importance:** 3 — one contract that spans devices has two implementations that already disagree, and the camera one contradicts the stated intent.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** If cameras should follow the stated contract: when the final frames do not extend the partial ones, log an error and raise as `ResultAccumulator` does, and take the locks with the same timeout. Put the timeout constant and a `_fail`-style helper in `acq4/util/partial_results.py` so both implementations share them.
  - **F3.2** If the camera exception is intended, say so in `CameraTask.getResult`'s docstring and in the PR's "Loud failures" section, so the two rules are documented as different on purpose.

### F4. `CameraTask._resultComplete` duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 784–785, 799, 804 (the flag); 925 and 961 (`_setComplete()` on the result)
- **Scope:** in-diff
- **Problem:** The task keeps its own "finished" flag beside the completion state of its result. Today both change together under `_partialLock`: the result is completed (by `_finish()` or the complete constructor), then `_resultComplete = True`. So the flag always equals `self.resultObj is not None and self.resultObj.isComplete()`. A later path that completes or replaces the result without setting the flag would make `getResult()` redo finalization: wait for frames, stop the future, and stop or restart the camera. The opposite slip would let `partialResult()` keep updating a result that is already final.
- **Importance:** 2 — a flag kept beside a status it duplicates; easy to remove.
- **Action:** fix
- **Solutions:**
  - **F4.1** Replace the flag with a helper such as `_isFinished()` that returns `self.resultObj is not None and self.resultObj.isComplete()`.

### F5. CameraTaskResult's frame-state update is written out by hand in several places

- **Where:** acq4/devices/Camera/Camera.py:916–925 (`__init__`), 927–931 (`_clearCaches`), 938–945 (`_updatePartial`), 956–961 (`_finish`)
- **Scope:** in-diff
- **Problem:** Two pieces of state are kept in step by hand:
  - **Cache fields:** `__init__` sets the same four cache fields that `_clearCaches()` resets. If a cache field is added to `__init__` but not to `_clearCaches`, the result keeps serving data cached while it was partial after `_finish()` (for example, a `_marr` built from the settled prefix).
  - **Settled count:** `_updatePartial` and `_finish` each assign `_frames` and `_daqResult`, clear the caches and call `_setSettled("frames", len(...))`. The settled count is therefore a stored copy of `len(self._frames)`, and `info()['validFrames']` reports the same number. A new path that assigns `_frames` without `_setSettled` makes `settlement()['frames']` disagree with `frames()`.
- **Importance:** 2 — small and local, with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F5.1** Have `__init__` call `self._clearCaches()` instead of listing the fields again.
  - **F5.2** Add one `_setFrames(frames, daqResult)` that assigns both, clears the caches and sets the settled count, and call it from `_updatePartial` and `_finish`.

### F6. "Fixed-count frames arrive only at the end" is encoded twice

- **Where:** acq4/devices/Camera/Camera.py:809–811 (`partialResult`, which checks whether the future has `peekAtResult`), 821–822 (`settleSpecs`, keyed on `fixedFrameCount`), 730–731 (`start`, which picks the future type)
- **Scope:** in-diff
- **Problem:** The two methods key the same fact on different things:
  - `settleSpecs()` says fixed-count frames never settle because `fixedFrameCount is not None`.
  - `partialResult()` withholds them because the future happens to lack `peekAtResult`. For fixed counts that future is the generic `asynch` future that `start()` creates; for streaming it is `FrameAcquisitionFuture`.

  The comment at 809 states the link. Suppose the fixed-count path switches to a future that has `peekAtResult`, for example `dev.acquireFrames(n=...)`, which `configure()` already uses for streaming. Partials would then publish frames while `settleSpecs()` and the TaskRunner `!` report still say they arrive only at the end.
- **Importance:** 2 — one fact encoded two ways, with a one-line fix.
- **Action:** fix
- **Solutions:**
  - **F6.1** Check the same fact in both places: `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`. Tests that use `FakeFixedFuture` would then need to set `minFrames` in the command.
