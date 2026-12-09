# Review of acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6), lens: combined (correctness + code health)

Method: read the full diff for Camera.py, the surrounding CameraTask/CameraTaskResult code, `acq4/util/partial_results.py`, `resultAccumulator.py`, `DAQGenericTask.partialResult/getResult/settleSpecs`, `FrameAcquisitionFuture.peekAtResult`, the camera dock's `handlePartialResult`, and the Camera partial-result tests and fakes. I traced the edge-detection arithmetic (first-chunk vs later-chunk `base`, `startsHigh`, `bisect_left`) against the legacy `frameTimes()` rule and found the on-edge logic equivalent. The thread interplay (reader thread vs `getResult` vs a UI thread holding `result.lock`) shows no deadlock or lost update. I did not run the tests.

### F1. A final frame list that does not extend the partial silently produces a different result object, unlike the DAQ path which raises

- **Where:** acq4/devices/Camera/Camera.py:773-784 (`getResult`), :951-954 (`_isPrefixOf`)
- **Scope:** in-diff
- **Problem:** The change's contract is that the partial result is the final result and that disagreement is loud (`getResult()` logs and raises). `ResultAccumulator._finish` compares settled values bit for bit and raises. The camera path only checks that the settled `Frame` objects are an identity-prefix of the final list. If that fails, it logs a warning and returns a new `CameraTaskResult`. Consumers that hold the partial object (docks, analysis modules, programmatic handlers) keep an object that never becomes complete and that disagrees with the stored result, and nothing tells them. The check also covers only frame identity. Frame *times* were never recorded when they were published, so a mismatch between `_ExposureEdges` and `_computeFrameTimes` cannot be detected at all. Only the unit tests guard that equivalence (`test_partial_frame_times_are_final_times`). The test `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` codifies the lenient behaviour, so this is a deliberate choice, but it is inconsistent with the rest of the design and its rationale is not stated.
- **Importance:** 3: it is a safety net that is weaker than the one the design promises, and it is reachable only if frames are ever reordered or dropped from the future's list.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Make it fail like the DAQ path: log an error and raise RuntimeError, keeping the same-object guarantee.
  - **F1.2** Keep the fallback, but add a one-line comment saying why camera results are allowed to differ from the DAQ rule, and mark the abandoned partial (for example an error entry in `partialResultErrors`).

### F2. The exposure-edge rule and the "does exposure timing apply" condition each exist in several hand-synchronised copies, and one docstring claims an equivalence that is false

- **Where:** acq4/devices/Camera/Camera.py:831-837 (`_preciseTimingApplies`), :865-896 (`_ExposureEdges`, docstring at :868), :1012-1048 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** The rule for turning the exposure trace into on-times (`int32` diff `> 0.5`, `startsHigh` adds sample 0) is now written twice: once in batch form in `_computeFrameTimes` and once incrementally in `_ExposureEdges`. The condition "precise timing applies" (triggered or `triggerProtocol`, and an exposure column) is also duplicated, as `_preciseTimingApplies` and the inline test in `_computeFrameTimes`. Any future change to timing has to be made in both places, and only the tests would catch a miss. The `_ExposureEdges` docstring says it "uses `frameTimes()`' edge rule" including "an off-edge, less by more than 0.5". But `_computeFrameTimes` finds off times with `exd < 0.5` (line 1048), which matches every non-rising sample. The on-edge rule is identical and the off times only feed the unused `txLen`/`expLen`, so behaviour is unaffected. A reader who trusts the docstring will believe the two implementations agree on off-edges when they do not. The `_preciseTimingApplies` docstring ("True if frameTimes() will take frame times from the exposure channel") is a similar unchecked equivalence claim; it differs in the `len(onTimes) > 0` guard.
- **Importance:** 3: this is the main maintainability cost the change adds to this file, and it protects the "settled means final" invariant that the rest of the design relies on.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` call `_ExposureEdges` over the full row, so there is one implementation of the edge rule. The batch result is then the incremental one by construction.
  - **F2.2** At minimum, correct the docstring to say that only the on-edge rule is shared, and have `frameTimes` use `_preciseTimingApplies` instead of re-deriving the condition.

### F3. If `DAQGenericTask.getResult` raises, the camera is never restored

- **Where:** acq4/devices/Camera/Camera.py:764-792 (`getResult`; restart block at :786-791)
- **Scope:** in-diff
- **Problem:** The first statement of `getResult` is now able to raise a new kind of error, because `ResultAccumulator._finish` raises RuntimeError on any disagreement between settled and final data or on a stuck chunk listener. When that happens, `getResult` exits before the `self.dev.stop(block=True)` / restart block. `CameraTask.stop()` has already popped state and, for restart-needing tasks, stopped the camera, so the camera is left stopped (or running when it should have been stopped), and `_resultComplete` stays False. A second call repeats the failure. Before this change that path could only fail on a driver `getData` error.
- **Importance:** 3: the trigger is rare (a loud-failure path), but the cost is a rig left in the wrong acquisition state.
- **Action:** fix
- **Solutions:**
  - **F3.1** Wrap the result-building part in try/finally so the camera restore always runs.
  - **F3.2** Move the restore into `stop()`'s caller path so it does not depend on `getResult` succeeding.

### F4. `asArray`/`asMetaArray` rebuild the whole frame stack after every partial update

- **Where:** acq4/devices/Camera/Camera.py:927-932 (`_clearCaches`), :979-984 (`asArray`)
- **Scope:** in-diff
- **Problem:** Each growth of the settled frames clears `_arr` and `_marr`. Any partial consumer that calls `asMetaArray()` rebuilds it with `np.concatenate` over all settled frames. At the 20 Hz repaint rate, with 512x512 uint16 frames (about 0.5 MB each) and 500 settled frames, that copies about 250 MB per update. The in-tree dock only reads `frames()[-1]`, so nothing in the diff is hit by this today. But `asMetaArray()` is the obvious call for an analysis module through `AnalysisModule.newPartialFrame`, and nothing says it is expensive.
- **Importance:** 2: it is a latent cost with no in-tree victim.
- **Action:** log_friction
- **Solutions:**
  - **F4.1** Document on `partialResult`/`CameraTaskResult` that `frames()` is the cheap partial accessor and `asArray()` is O(frames).
  - **F4.2** Keep the frame stack in a preallocated array when frame shape is known, and append to it.

### F5. `_resultComplete` is a second copy of `resultObj.isComplete()`, kept in step by hand next to two locks

- **Where:** acq4/devices/Camera/Camera.py:630-632, :764-785, :796-802
- **Scope:** in-diff
- **Problem:** The task tracks completion in `_resultComplete`, and the result tracks it in `isComplete()`. `getResult` sets both under `_partialLock`, and `partialResult` reads the flag unlocked and again under the lock. With `result.lock` that makes three pieces of state/synchronisation for one fact. The double check in `partialResult` is correct but harder to read than needed.
- **Importance:** 2: it works, but a reader has to re-prove the ordering.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Use `self.resultObj is not None and self.resultObj.isComplete()` and drop the flag.

### F6. `partialResult` detects fixed-count acquisitions by probing for `peekAtResult` instead of using `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:808-812
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` is duck typing that stands in for a fact the task already has (`self.fixedFrameCount is not None`, which is what `settleSpecs` branches on). For fixed counts the exposure-edge scan still runs on every partial even though nothing can settle (`arrived` is always empty), so it does work for no result. A test fake (`FakeFixedFuture`) exists only to model the missing attribute.
- **Importance:** 2: it is minor, but the two branches on the same condition should read the same way.
- **Action:** fix
- **Solutions:**
  - **F6.1** Test `self.fixedFrameCount is not None` once at the top of `partialResult` and return the empty partial without scanning.

### F7. `info()` omits `validFrames` when there are no frames, although the stated contract is that every result records it

- **Where:** acq4/devices/Camera/Camera.py:967-977
- **Scope:** in-diff
- **Problem:** The change states that every result records `validFrames` for cameras. `info()` returns `{}` for zero frames (preserved legacy behaviour), so an empty partial, and an empty final result, carry no `validFrames`. A consumer that reads `info()['validFrames']` mid-run gets a KeyError until the first frame settles. `validFrames` is also only attached to a copy of the first frame's info.
- **Importance:** 2: it is a small gap against a stated contract, with an easy fix.
- **Action:** ask_human
- **Solutions:**
  - **F7.1** Return `{'validFrames': 0}` for the empty case, accepting the change for the legacy `{}` return.
  - **F7.2** Document that consumers should use `settlement()['frames']` and leave `info()` as is.

### F8. Repeated `CameraTaskResult` state reset and a boolean `complete` constructor flag

- **Where:** acq4/devices/Camera/Camera.py:906-928
- **Scope:** in-diff
- **Problem:** `__init__` sets the four cache fields, and `_clearCaches` resets the same four by hand. The constructor's `complete=True` flag gives it two modes, and `_updatePartial`/`_finish` then carry nearly identical bodies.
- **Importance:** 1: cosmetic.
- **Action:** ignore
- **Solutions:**
  - **F8.1** Call `self._clearCaches()` from `__init__`.
