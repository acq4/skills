# Bugs review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Line numbers refer to the head version of `acq4/devices/Camera/Camera.py`.

### F1. When final frames don't match the partial, getResult() only logs a warning and returns a different object

- **Where:** acq4/devices/Camera/Camera.py:775–785; pinned by acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** If the published settled frames are not the start of the final frame list, `getResult()` logs a warning, builds a new `CameraTaskResult` and returns it. That breaks two promises in the stated intent: "The partial result *is* the final result", and "If settled values … disagree with the final data … `getResult()` logs and raises instead of returning a different object." The DAQ side keeps that promise: `ResultAccumulator._fail` raises. The camera instead swaps in a plausible-looking replacement. The live object that docks, analysis modules and partial handlers already hold is never completed (`isComplete()` stays False), and the frames they were told were final turn out not to be. AGENTS.md says not to turn a failure into a plausible-looking default. With the current producers the branch can't be reached: partial frames are slices of `FrameAcquisitionFuture._frames`, an append-only list that `wait()` returns as is, and fixed-count futures publish no frames. So this is a fallback no real input triggers, and the test pins its contract-breaking behaviour.
- **Importance:** 3 — breaks the change's own loud-failure contract and a written project rule, though the trigger is currently unreachable.
- **Action:** fix
- **Solutions:**
  - **F1.1** Log the error and raise `RuntimeError` (same wording and style as `ResultAccumulator._fail`) instead of building a new object. Change the test to expect the raise.
  - **F1.2** If the prefix property is treated as an invariant of `FrameAcquisitionFuture`, remove the check and the new-object branch entirely and always call `_finish()`. The invariant then lives in one place (the future's append-only list) and there is no silent substitute. This is worse than F1.1 only if other future types with different list semantics may come later.

### F2. A failure in the DAQ getResult(), now more likely, skips the camera's frame collection and camera restore

- **Where:** acq4/devices/Camera/Camera.py:766–790 (with acq4/devices/DAQGeneric/resultAccumulator.py `_finish`/`_fail`)
- **Scope:** in-diff
- **Problem:** `CameraTask.getResult()` calls `DAQGenericTask.getResult(self)` first. Only after it returns does it stop the frame future and restore the camera: `dev.stop()`, then restart if the camera was running before. `stop()` already halted the camera through `stopCamera()` when it needed a restart, and the restart happens only here. This change gives `DAQGenericTask.getResult` new ways to raise on purpose: a chunk listener holding the accumulator lock for more than 2 s, settled values that disagree with the final data, or a layout/dtype mismatch. When any of them fires, the camera is left as follows:
  - if it was running before the task (live view), it stays stopped;
  - if the task started it, it keeps acquiring;
  - `_future.stop()` is never called;
  - `_resultComplete` stays False, so a later `getResult()`/`storeResult()` repeats the failing DAQ step and still never restores the camera.

  The ordering existed before (an exception from `getData` had the same effect), but the change adds and advertises new raise paths without making the camera survive them.
- **Importance:** 3 — the new loud-failure paths leave a shared device in the wrong acquisition state after one bad run.
- **Action:** fix
- **Solutions:**
  - **F2.1** Put the frame collection and the camera restore in a `try/finally` around the DAQ result step. The DAQ error still propagates and the camera always gets back its pre-task state. This keeps the failure loud.
  - **F2.2** Collect frames and restore the camera before calling `DAQGenericTask.getResult`, then build/finish the result. This removes the ordering dependency rather than guarding it. It needs care because `_finish` needs `daqResult`, so the restore must not depend on the result.

### F3. Camera per-run partial state is not reset in configure(), unlike the DAQ side

- **Where:** acq4/devices/Camera/Camera.py:629–632 (fields set only in `__init__`), 646–717 (`configure`), 764–765, 799–807
- **Scope:** in-diff
- **Problem:** The change treats a `Manager.Task` as something that can be executed more than once. `Task.execute()` calls `_resetPartialResults()` and runs every device's `configure()` again, `DAQGenericTask.configure()` calls `self._resultAcc.reset()`, and the NI-DAQ task resets its "this run" sets. `CameraTask` never resets `resultObj`, `_resultComplete` or the new `_exposureEdges`. On a second `execute()`:
  - `partialResult()` returns run 1's completed object immediately, so docks see an old, complete result as a "partial" of run 2;
  - `getResult()` returns run 1's frames and skips the DAQ result, the frame-future stop and the camera restore;
  - had `_resultComplete` been reset alone, `_exposureEdges` would still carry run 1's scan position and edges.

  `resultObj` was already never reset before the change. The new fields repeat that gap, and the DAQ half of the same task now resets while the camera half doesn't.
- **Importance:** 2 — wrong results only if a camera task object is re-executed, which current callers don't appear to do. The mismatch with the DAQ reset makes it easy to hit later.
- **Action:** fix
- **Solutions:**
  - **F3.1** At the start of `CameraTask.configure()`, under `_partialLock`, reset `resultObj = None`, `_resultComplete = False` and `_exposureEdges = None`, matching `ResultAccumulator.reset()`.

### F4. The camera's `_partialLock` and repeated `_resultComplete` check exist only to survive a reader that outlives stop()

- **Where:** acq4/devices/Camera/Camera.py:632, 799–816, 775; root cause acq4/drivers/nidaq/SuperTask.py:390–405
- **Scope:** outside-diff (root); in-diff (camera guards)
- **Problem:** `partialResult()` is only ever called from `Task.emitPartialResults`, which already serializes calls across reader threads. `getResult()` runs after `SuperTask.stop()` has joined the reader. So `partialResult()` and `getResult()` can only overlap when `_joinReader` times out (5 s). That timeout is only logged, "continuing without it". The camera's non-blocking `_partialLock`, the second `_resultComplete` check under it, and the blocking `_partialLock` in `getResult()` exist for that path alone. While the path exists, a zombie reader can keep calling `partialResult()` against a task whose camera is being restored. The guards hide the swallowed wait instead of removing it.
- **Importance:** 2 — the camera code copes; the real defect is the swallowed join in SuperTask, outside this file.
- **Action:** ask_human
- **Solutions:**
  - **F4.1** Make the reader join required: raise when it times out (before unreserving), so `getResult()` never runs alongside a live reader. Then the camera's `_partialLock` and repeated check can go, leaving the plain `_resultComplete` flag.
  - **F4.2** Keep the guards and document that they cover the join-timeout path. This is worse: the zombie reader and its partial emissions after stop stay possible.

### F5. The frames lag reported in settleSpecs() is too low in precise-timing mode

- **Where:** acq4/devices/Camera/Camera.py:818–829, 839–850
- **Scope:** in-diff
- **Problem:** In precise mode `settleSpecs()['frames']` reports the exposure channel's delay. But `_settledFrameCount()` settles a frame only when its exposure pulse has an off-edge in the settled data and the frame has arrived from the camera. That adds at least the exposure time, the camera's readout/transfer, and one more DAQ chunk (partials are emitted only on chunks). The TaskRunner `!` report ("expected lag") therefore understates how far camera frames trail the acquisition, sometimes by much more than the stated delay for long exposures.
- **Importance:** 2 — a misleading user-facing number, with no data harm.
- **Action:** fix
- **Solutions:**
  - **F5.1** Include the commanded exposure time (from `camCmd['params']`, when present) in the delay, and name the off-edge/arrival requirement in `reason`.
  - **F5.2** If no reliable bound is available, keep the delay but change `reason` to say it is a lower bound (for example "≥ exposure channel delay + exposure + readout").
