# Correctness review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: correctness. Scope: `acq4/devices/Camera/Camera.py`. To check the claims I read the callers and collaborators: `ResultAccumulator`, `DaqChannelAccumulator.finalize`, `Manager.Task.emitPartialResults`/`settleSpecs`, `FrameAcquisitionFuture`, `CameraTaskGui.handlePartialResult` and `test_camera_partial_results.py`.

The central claim holds up: settled frames carry final times. `_ExposureEdges` finds on-edges at the same indices as `frameTimes()` (`exd > 0.5`, index `i+1`, and the `triggerProtocol`/`ex[0] > 0.5` first-sample rule). It only counts on-edges inside the settled prefix of the exposure row, and `n <= completePulses` means every settled frame gets `onTimes[i]` and is never extrapolated. Unsettled samples of the partial `TaskResultArray` are zero-filled (`ResultAccumulator._allocate`). Any edge they create comes after every settled on-edge, so `onTimes[:n]` and `precise` match the final values. The partial and final Time axes are built the same way (`outputRate` = `rate/ds`, versus `finalize`'s `info['rate']/ds`). `FrameAcquisitionFuture._frames` is append-only, so partial frames are always a prefix of the final list. Lock order is safe: the reader takes `_partialLock` and then the accumulator `_lock`, and only try-locks `result.lock`. `getResult` calls `DAQGenericTask.getResult` before it takes `_partialLock`. Per-partial cost (copying the frame-reference list, an incremental edge scan) is negligible at realistic frame counts. Tests cover partial frame times equalling the final times, pulses that straddle chunk boundaries, not rescanning settled samples, busy-lock skipping, fixed frame count, and legacy equivalence.

I could not run the tests. The available interpreter (`acq4-torch`) lacks `gentletask` and a working PyQt5, and collection fails before any camera code runs.

### F1. When final frames do not extend the partial, getResult returns a different object, against the stated contract

- **Where:** acq4/devices/Camera/Camera.py:774–785 (`CameraTask.getResult`); test acq4/devices/Camera/tests/test_camera_partial_results.py:310–318 locks this behaviour in
- **Scope:** in-diff
- **Problem:** The stated intent says: "If settled values, layout or dtype disagree with the final data ... `getResult()` logs and raises instead of returning a different object", and "The partial result *is* the final result". `ResultAccumulator._finish` does raise. The camera instead logs a warning and returns a new `CameraTaskResult`. Every consumer that received the partial object (TaskRunner docks, `addPartialResultHandler` callers) still holds an object that never becomes `isComplete()` and whose frames differ from the stored data. With the real `FrameAcquisitionFuture` this cannot happen, because `_frames` is append-only, so the cost is mainly a contract mismatch that will mislead whoever relies on the PR description.
- **Importance:** 2 — not reachable with the in-tree future, but the code and the stated contract disagree in a way that a different future implementation would expose silently.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Match the DAQ path: log an error and raise `RuntimeError` when `_isPrefixOf` fails, and change the test to expect the raise.
  - **F1.2** Keep the fallback, and change the PR description to say cameras return a new object (with a warning) in this case.

### F2. `_ExposureEdges` docstring misstates frameTimes()' off-edge rule

- **Where:** acq4/devices/Camera/Camera.py:866–871 (docstring), compared with acq4/devices/Camera/Camera.py:1044–1045 (`inds = np.argwhere(exd < 0.5)`)
- **Scope:** in-diff
- **Problem:** The docstring says the class "uses CameraTaskResult.frameTimes()' edge rule", including an off-edge being "less by more than 0.5". In fact `frameTimes()` builds `offTimes` from `exd < 0.5`, which matches every sample that is not a rising edge, flat ones included. `offTimes` only feeds `txLen`/`expLen`, which nothing uses, so frame times are unaffected. The off-edge test in `_ExposureEdges` is extra conservatism of its own, not a copy of `frameTimes()`. A reader who trusts the docstring and later "fixes" one side to match the other could change which frames settle, or the final times.
- **Importance:** 2 — a false rationale in a comment next to subtle code; easy to correct.
- **Action:** fix
- **Solutions:**
  - **F2.1** Say that on-edges follow `frameTimes()`' rule exactly, and that the off-edge requirement (`< -0.5`) is this class's own condition that a pulse is complete.

### F3. New per-run partial state is never reset if a Task is executed again

- **Where:** acq4/devices/Camera/Camera.py:629–632 (`resultObj`, `_resultComplete`, `_exposureEdges` set only in `__init__`); compare `DAQGenericTask.configure`, which calls `self._resultAcc.reset()`, and `Manager.Task.execute`, which resets per-run state (`_resetPartialResults`, `self.result = None`) and calls `configure()` on every device task again
- **Scope:** in-diff
- **Problem:** On a second `execute()` of the same `Manager.Task`, the DAQ side starts a fresh result, but `CameraTask.partialResult()` returns at once with the first run's completed `CameraTaskResult` (`_resultComplete` is still True). So partial handlers get last run's frames, and `getResult()` returns them again. `_exposureEdges` would also keep its old `_scanned` and `_onEdges`. The stale final result was already there before this change (the old code guarded on `resultObj is None`). The change extends it to partials and adds two more fields with the same lifetime. No in-tree caller re-executes a task, as far as I found (TaskRunner builds a new task per run).
- **Importance:** 2 — real only for re-executed tasks, which nothing in the tree does; resetting is a two-line change.
- **Action:** fix
- **Solutions:**
  - **F3.1** In `CameraTask.configure()`, before `_future` is created, reset `resultObj = None`, `_resultComplete = False` and `_exposureEdges = None`, matching `DAQGenericTask.configure()`'s `_resultAcc.reset()`.
