# Architecture review: claude/partial-task-results, acq4/devices/Camera/Camera.py

Range: mini-rig 175c16bf4865ef90eb7ad8f97aedd5739e20091d .. claude/partial-task-results 8fe76c61063b6a874f7cd31ecf585bdf91723002 (the base is the merge-base and the second parent of the head merge).
Lens: architecture. I traced callers and callees through `DeviceTask.partialResult` (Device.py:323), `Manager.Task._emitPartialResults` / `Task.stop` (Manager.py:1306), `NiDAQ Task._onChunk` (nidaq.py:270), `ResultAccumulator` (DAQGeneric/resultAccumulator.py), `FrameAcquisitionFuture` (Camera.py:1278), `CameraTaskGui.handlePartialResult` (Camera/taskGUI.py:117), and the camera partial-result tests.

### F1. The rule for which frames are settled copies the frame-timing algorithm into a second class, and nothing checks at runtime that the two agree

- **Where:** acq4/devices/Camera/Camera.py:831–850 (`_preciseTimingApplies`, `_settledFrameCount`), 865–903 (`_ExposureEdges`), 1012–1090 (`CameraTaskResult._computeFrameTimes`), 776–781 (the final check, `_isPrefixOf`)
- **Scope:** in-diff
- **Problem:** A camera frame counts as settled once its time is final. Its time, though, comes from `CameraTaskResult._computeFrameTimes()`, while the decision about which frames are settled is made by separate code in `CameraTask`. That code predicts the algorithm instead of sharing it. Its own docstrings say so: `_preciseTimingApplies` is "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel", and `_ExposureEdges` "Uses CameraTaskResult.frameTimes()' edge rule". The two now have to agree on four points:
  - which trigger modes use exposure times (the `== "Normal" and not triggerProtocol` / `elif len(onTimes) > 0` branch);
  - the rule for an on-edge;
  - the triggerProtocol "starts high" rule;
  - which pulse belongs to which frame.

  They are written in two forms, one incremental and one batch. They have already drifted in wording: `_ExposureEdges` says the off-edge rule is "less by more than 0.5", but `_computeFrameTimes` uses `exd < 0.5` (line 1048). That causes no harm today only because `offTimes` feeds `txLen`/`expLen`, which nothing uses.

  Nothing checks the agreement at run time. The DAQ path compares published settled values against the final data and raises (`ResultAccumulator._finish`). The camera's final check only tests that the frames are the same objects (`_isPrefixOf`), never that their times are the same. The only guard is one unit test, `test_partial_frame_times_are_final_times`, which covers PRECISE mode on a single synthetic trace.

  Cost: anyone who later changes frame timing has to know that a predicate in a different class must change with it. The comment at lines 1060–1063 actually invites such a change: an exposure-based guess for Normal trigger mode. If someone adds that guess, `_preciseTimingApplies` still returns False for Normal mode. Frames would then be published as settled with camera timestamps, and getResult would later give them different times. That breaks "settled means final", the PR's central rule, with no error, in a data path whose correctness scientists depend on.
- **Importance:** 4 — the one place in the PR where "settled means final" depends on two implementations kept in step by hand, with no runtime check.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the exposure on-edge detection, and the decision "this mode uses exposure times", into one function or one object. Have `_computeFrameTimes()` and the settled-frame count both call it. Recounting complete pulses over the settled prefix each time is cheap with numpy, so `_ExposureEdges` can go away entirely.
  - **F1.2** Move the settled-frame count onto `CameraTaskResult`, next to the algorithm it predicts. `CameraTask.partialResult` would then pass in the arrived frames and the DAQ result.
  - **F1.3** At minimum, match the DAQ path's loud failure. In `getResult`, record the frame times of the frames settled so far before `_finish`, compare them with the final `frameTimes()`, and raise if they differ.

### F2. The camera builds its own partial-to-final result lifecycle, and its failure policy contradicts the shared contract

- **Where:** acq4/devices/Camera/Camera.py:629–632, 764–785, 793–816, 933–960; for comparison acq4/devices/DAQGeneric/resultAccumulator.py:12, 173–207 and acq4/devices/Device.py:323–329
- **Scope:** in-diff
- **Problem:** For DAQ data, `ResultAccumulator` owns the whole lifecycle: create the result on the first partial, guard the in-progress state with a lock, finish the same object, wait for that lock with a time limit, and raise on any mismatch. `CameraTask` and `CameraTaskResult` re-create that lifecycle inline, with different choices:
  - **Mismatch:** it logs a warning and returns a *different* object (lines 777–781). A test makes this deliberate (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`). But `DeviceTask.partialResult` promises "the object getResult() will return", and the PR's stated policy is that getResult "logs and raises instead of returning a different object".
  - **Finishing:** `_finish` blocks on `result.lock` with no time limit. `ResultAccumulator` limits that wait to 2 s and then fails.
  - **Completion flag:** completion is stored twice, as `CameraTask._resultComplete` and as `CameraTaskResult.isComplete()`.

  The mismatch branch looks unreachable today. Partial frames are slices of the future's own append-only list, so the warn-and-replace code is dead defensive code whose only effect is to contradict the contract.

  Cost: the contract that the same object is kept, and that failures are loud, has no single owner. Consumers that hold the partial by identity cannot rely on it for cameras; the camera dock, for example, keys on `id(result)` (Camera/taskGUI.py:120). Anyone who changes the contract has to find and reconcile a second implementation with a different shape. Examples are the early-stop-on-partial follow-up the PR anticipates, or a change to the failure policy.
- **Importance:** 3 — two divergent owners of one cross-device contract; low present impact because the mismatch is effectively unreachable.
- **Action:** fix
- **Solutions:**
  - **F2.1** On mismatch, log and raise as `ResultAccumulator._fail` does, and update the test to expect that.
  - **F2.2** Drop `_resultComplete` and use `self.resultObj is not None and self.resultObj.isComplete()`.
  - **F2.3** If a third producer appears, move the shared lifecycle (lock, finish-same-object, timed finish, fail policy) into a small helper in acq4/util/partial_results.py that both producers use. Until then, log it as friction.

### F3. The change's new deliberate failures in result assembly skip the camera-restore code in `CameraTask.getResult`

- **Where:** acq4/devices/Camera/Camera.py:764–791; acq4/devices/DAQGeneric/resultAccumulator.py:173–207; acq4/Manager.py:1306–1311
- **Scope:** in-diff
- **Problem:** `CameraTask.getResult` builds the result and then restores the camera's run state (`_future.stop()`, and `dev.stop()` followed by `dev.start()` when needed). Its first call is `DAQGenericTask.getResult(self)`, which now goes through `ResultAccumulator`. That code raises by design when settled values differ, when the layout differs, or when a chunk listener holds the result lock past the time limit. Such a raise skips the restore block. `Manager.Task.stop` logs the error and releases the devices, which leaves the camera:
  - still acquiring, if this task started it; or
  - stopped, if it was running before and needed a restart (the user's live view does not come back).

  The ordering already existed, but the loud-failure machinery is new. Its failures land in a subclass whose result getter also restores the device, so a diagnostic failure turns into a lasting change of device state.
- **Importance:** 2 — rare path, but the fix is easy and obvious.
- **Action:** fix
- **Solutions:**
  - **F3.1** Wrap result assembly in `try/finally` so that `_future.stop()` and the device stop/restart always run.

### F4. `partialResult` relies on whether the future happens to have `peekAtResult` to express the fixed-frame-count rule

- **Where:** acq4/devices/Camera/Camera.py:809–811, 820–821
- **Scope:** in-diff
- **Problem:** `partialResult` decides "fixed-count acquisitions deliver their frames only at the end" with `getattr(self._future, "peekAtResult", None)`. It depends on the `asynch(...)` future *not* having that method. `settleSpecs` expresses the same decision as `self.fixedFrameCount is not None`. These are two encodings of one rule, and one of them depends on the concrete future type. If fixed-count acquisition moves to `dev.acquireFrames(n=...)` (a `FrameAcquisitionFuture`, which has `peekAtResult`), partials would start publishing frames while `settleSpecs` still reports "arrive when acquisition ends" (infinite delay). The TaskRunner `!` report would then contradict what the dock shows.
- **Importance:** 2 — small latent inconsistency; one-line fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Use `arrived = self._future.peekAtResult() if self.fixedFrameCount is None else []`, so both places branch on the same task-level fact.
