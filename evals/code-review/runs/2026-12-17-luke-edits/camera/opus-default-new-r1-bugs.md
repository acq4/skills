# Bugs review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: bugs. Line numbers refer to the head revision.

I traced the main correctness claim, that a published settled frame has the same time as the final result gives it, and found it holds. `_ExposureEdges` uses the same int32 on-edge rule as `frameTimes()`, including the `triggerProtocol`/`ex[0] > 0.5` first-edge case. `n = min(arrived, completePulses)` never goes past the on-edges in the settled exposure prefix. So `times[:n]` in a partial always comes from settled on-edges and never from extrapolation. Unsettled samples are zero-filled (`ResultAccumulator._allocate`), so they cannot move the first `n` on-times. `_preciseTimingApplies()` matches the condition under which `frameTimes()` uses exposure data, because the result's columns are exactly `bufferedChannels`. `FrameAcquisitionFuture._frames` is append-only, so the final frames always extend the partial ones. Lock order (`_partialLock`, then `ResultAccumulator._lock` / `CameraTaskResult.lock`) has no inversion. The findings below are what is left.

### F1. An exception from the DAQ part of `getResult()` skips stopping the frame future and restoring the camera

- **Where:** acq4/devices/Camera/Camera.py:764–791
- **Scope:** in-diff
- **Problem:** `getResult()` calls `DAQGenericTask.getResult(self)` first. Only after that does it stop `self._future`, complete the result and run the camera restore block (`self.dev.stop(block=True)` / `self.dev.start(block=False)`). This change makes the DAQ call raise on purpose (`ResultAccumulator._fail`). It raises when settled values, layout or dtype disagree with the final data, or when a chunk listener holds the result lock for more than 2 s. When it raises, nothing after it runs:
  - In triggered modes, `stop()` arranged a `stopWhen` that needs a frame newer than `_stopTime`. No such frame comes once the DAQ has stopped, so the monitor thread keeps running until its 10 s no-frame timeout.
  - A camera that was live before the task and needed a restart stays stopped (`stop()` already called `stopCamera()`). One that was not running stays running in trigger mode.
  - The `CameraTaskResult` that partial consumers hold never becomes complete.
  - `Manager.Task.stop` then calls `storeResult()`, which calls `getResult()` again. If the DAQ part succeeds on that retry (the lock-timeout case can), data is stored while `task.result[dev]` is already `None`.

  The cleanup still assumes `getResult()` cannot fail before it, but the change has made failing there the designed way to report an error.
- **Importance:** 3 — rare, but the result is a camera left in the wrong hardware state and a thread that outlives the task, on exactly the path the change sets up to report errors.
- **Action:** fix
- **Solutions:**
  - **F1.1** Collect frames and run the camera restore in a `try/finally` around the DAQ call, so the future is stopped and the camera restored whatever `DAQGenericTask.getResult` does. Restoring the device is not optional, so it should not depend on result assembly succeeding.
  - **F1.2** Call `DAQGenericTask.getResult(self)` after the frame wait, `_future.stop()`/`wait()` and the restore. The camera side is then finished before the call that can raise. This changes the order of a hardware-facing method, so check it against the "DAQ first" assumptions in `stop()`.

### F2. If the final frames do not extend the partial ones, `getResult()` returns a different object with only a warning

- **Where:** acq4/devices/Camera/Camera.py:775–785, 949–952
- **Scope:** in-diff
- **Problem:** The stated intent says that when final data disagree with what was published, `getResult()` "logs and raises instead of returning a different object". The DAQ path does that (`ResultAccumulator._fail`). The camera path instead logs a warning, builds a fresh `CameraTaskResult` and returns it. Docks and handlers that kept the partial object then hold one whose `isComplete()` stays `False` forever, and its frames are not the stored ones. Nothing tells them the result was replaced. The branch also cannot run today: the final list comes from `FrameAcquisitionFuture._frames`, which is append-only, and the partial frames are slices of copies of it. It is a fallback that hides a broken invariant. `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` pins it.
- **Importance:** 2 — unreachable now, but it contradicts the stated loud-failure contract and would hide a real regression if the frame source ever changed.
- **Action:** fix
- **Solutions:**
  - **F2.1** Delete the prefix check and the fallback, and always `_finish()` the existing object. Frames are append-only by construction, so there is no state to guard. Delete the test that pins the fallback.
  - **F2.2** If a check is wanted, make it fail like the DAQ path: `logger.error` and raise `RuntimeError`, never substitute a new object. Change the test to expect the raise.

### F3. Per-run partial-result state is never reset, so a re-executed task publishes and returns the previous run's camera result

- **Where:** acq4/devices/Camera/Camera.py:629–632 (init only), 646–717 (`configure` does not reset), 799–800, 766
- **Scope:** in-diff
- **Problem:** `Manager.Task.execute()` can run the same Task again; `PatchClamp/testpulse.py` does this, and `DAQGenericTask.configure()` calls `self._resultAcc.reset()` "for a new run". `CameraTask` sets `resultObj`, `_resultComplete` and `_exposureEdges` only in `__init__`. On a second run, `partialResult()` returns at once with the first run's completed result, and `getResult()` skips everything because `_resultComplete` is already `True`. That means no `_future.stop()` and no camera restore. The DAQ half of the task has meanwhile been reset and refilled, so the camera result no longer pairs with this run's DAQ data. Returning a stale final result was already the case before this change (`if self.resultObj is None`). The change adds a stale partial and a stale `_exposureEdges` to it.
- **Importance:** 2 — no current caller re-executes a task that contains a camera, but the DAQ side already supports re-runs and the camera side quietly does not.
- **Action:** fix
- **Solutions:**
  - **F3.1** Reset `resultObj`, `_resultComplete` and `_exposureEdges` at the start of `configure()` (under `_partialLock`), matching `ResultAccumulator.reset()`.
