# Bugs review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: bugs. Scope: acq4/devices/Camera/Camera.py. I read the code each hunk calls and is called by: ResultAccumulator, partial_results, Manager.Task.emitPartialResults, NiDAQ chunk handling, FrameAcquisitionFuture, and the camera taskGUI.

I checked these and found them sound:
- `_ExposureEdges` finds the same on-edges and startsHigh edge as `frameTimes()` over the settled prefix, including at chunk boundaries.
- For every settled frame i, `times[i] = onTimes[i]` in both the partial and the final result. Extrapolated frames never get settled.
- Unsettled DAQ samples are zeros (`_allocate`), so they cannot add on-edges.
- `FrameAcquisitionFuture._frames` is append-only, and `peekAtResult()` returns the same Frame objects, so the final frames always extend the partial ones.
- `emitPartialResults` serializes calls to `partialResult()`, and `stop()` joins the reader before `getResult()` runs.
- `"exposure" in bufferedChannels` matches exactly whether the final daqResult has an exposure column.
- Lock order is always `_partialLock` then `result.lock`. No path takes them in the reverse order.

### F1. A frame-prefix mismatch makes getResult() return a different object with only a warning, against the stated loud-failure contract

- **Where:** acq4/devices/Camera/Camera.py:775–785
- **Scope:** in-diff
- **Problem:** When the final frames do not extend the published partial frames, `getResult()` logs a warning and builds a new `CameraTaskResult`. The PR says this case must log and raise: "getResult() logs and raises instead of returning a different object". `ResultAccumulator._finish` does raise in the same situation. Anyone holding the live partial object (a handler, a dock, a programmatic consumer polling `isComplete()`) keeps an object that never completes, and frames already published as settled are silently replaced. With the current FrameAcquisitionFuture, whose list is append-only, this cannot happen, so the impact is latent. It matters for any future implementation, or any other future that offers `peekAtResult()`.
- **Importance:** 2 — goes against the stated contract, but the real future cannot reach this path today.
- **Action:** fix
- **Solutions:**
  - **F1.1** Log an error and raise RuntimeError, as `ResultAccumulator._fail` does, instead of building a new object.

### F2. The new DAQ loud-failure raise in getResult() skips stopping the frame future and restoring the camera's run state

- **Where:** acq4/devices/Camera/Camera.py:766–791
- **Scope:** in-diff
- **Problem:** `CameraTask.getResult()` calls `DAQGenericTask.getResult()` first. That call can now raise RuntimeError on purpose (layout, dtype or settled-value mismatch, or the 2 s lock timeout). When it raises, `self._future.stop()` and the restart block (`dev.stop(block=True)` / `dev.start()`) never run:
  - A camera that was not running before the task, and was started in `start()`, keeps running after the task.
  - A camera that `stop()` halted because it needed a restart is never restarted, so the user's live view is dead.

  `_resultComplete` stays False, so the later `storeResult()` → `getResult()` call raises again and never restores either. The base code could also raise here, for example on a concatenate error, but this PR adds deliberate raise conditions.
- **Importance:** 2 — only on failure paths that are themselves bugs, but it leaves hardware in the wrong state.
- **Action:** fix
- **Solutions:**
  - **F2.1** Put the frame wait and the camera stop/restart in a `try/finally`, so they run whether or not the DAQ result raises, then re-raise.

### F3. Per-run partial-result state is not reset in configure(), so re-executing a Task republishes the previous run's completed result as the new run's partial

- **Where:** acq4/devices/Camera/Camera.py:629–632, 793–815
- **Scope:** in-diff
- **Problem:** `resultObj`, `_resultComplete` and `_exposureEdges` are set only in `__init__`. `Manager.Task.execute()` reconfigures the same device tasks on each call. The PR treats re-execution as supported: `DAQGenericTask.configure()` calls `self._resultAcc.reset()`, and `Task.execute()` calls `_resetPartialResults()`. On a second `execute()`:
  - `partialResult()` returns the previous run's completed result straight away, because `_resultComplete` is True, so docks and handlers get stale frames marked `isComplete()`.
  - `getResult()` returns the stale object, paired with a stale daqResult, while the DAQ side holds fresh data.

  The base already reused `resultObj` the same way, so the stale `getResult()` is pre-existing. The stale partials and the camera/DAQ mismatch are new. No in-repo caller re-executes a Task today.
- **Importance:** 2 — hypothetical for current callers, and the fix is easy and obvious.
- **Action:** fix
- **Solutions:**
  - **F3.1** Reset `resultObj = None`, `_resultComplete = False` and `_exposureEdges = None` at the top of `configure()`. Do it under `_partialLock`.

### F4. The 'frames' SettleSpec for precise timing understates the lag

- **Where:** acq4/devices/Camera/Camera.py:818–829, 846–851
- **Scope:** in-diff
- **Problem:** `settleSpecs()` reports the exposure channel's delay as the frames' delay. `_settledFrameCount` actually holds back a frame until its pulse's off-edge has settled (`completePulses`) and the frame has arrived from the camera. So the real lag is about the exposure delay plus the exposure duration plus readout. With long exposures, for example 100 ms against 50 ms updates, the TaskRunner "expected lag" report is clearly too optimistic. This is only a displayed estimate. No data is wrong.
- **Importance:** 1 — wrong estimate in a report, no effect on results.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Add the commanded exposure time to the delay, or say in the reason that the delay is a lower bound.
