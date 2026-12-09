# Bugs review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: bugs. Scope: `acq4/devices/Camera/Camera.py`. The context I read was `DAQGeneric/resultAccumulator.py`, `util/partial_results.py`, `Manager.Task` partial emission and stop paths, the pyqtgraph `Mutex`, and the frame acquisition future.

What I checked and found correct:
- **Edge detection.** `_ExposureEdges` plus `completePulses()` was compared against a brute-force prefix oracle. The oracle applies the final `frameTimes()` edge rule (on `> 0.5`, off `< -0.5`, optional `startsHigh`). It was run on 2000 random signals with random chunk splits, and there were 0 mismatches. This covers chunk boundaries and the `startsHigh` case.
- **Frame time stability.** Settled frame times cannot change between partial and final. Frame i takes `onTimes[i]`, an on-edge inside the settled prefix, and the extrapolation branch only touches frames at or beyond `len(onTimes)`. Those frames are never settled.
- **Locking.** There is no lock-order inversion between `_partialLock`, the `ResultAccumulator` lock and `CameraTaskResult.lock`. `getResult` takes `_partialLock` blocking, `partialResult` takes it non-blocking, and `_updatePartial` only uses `tryLock`.
- **Prefix check.** The final frame list always extends the partial one. The future's `_frames` is append-only and `_resolveOnStop` only appends. The `_isPrefixOf` fallback should therefore be unreachable in normal runs.
- **Settle counts.** `_setSettled` cannot decrease: frames only grow and `_isPrefixOf` guards the final step.

### F1. A "loud failure" from the DAQ result completion now leaves the camera stopped

- **Where:** acq4/devices/Camera/Camera.py:765-791 (`CameraTask.getResult`)
- **Scope:** in-diff (the restart block's position is pre-existing; the new raise sources are what this change adds)
- **Problem:** `DAQGenericTask.getResult(self)` is the first statement in `getResult`, and the camera restart block runs only after the result object is built. The change adds new ways for that call to raise: settled values that disagree with the final data, a layout or dtype mismatch, and a chunk listener holding the lock past 2 s (`ResultAccumulator._fail`). If it raises, `getResult` exits before `self.dev.stop/start`. `CameraTask.stop()` already called `stopCamera()` when `_dev_needs_restart and _dev_was_running`, so the camera is left stopped although it was running before the task. `_resultComplete` stays False, so a second `getResult` call retries the whole sequence. `Manager.Task.stop` catches the exception, logs it and sets that device's result to None. The run's frames are lost and the camera stays down.
- **Importance:** 2. The trigger should be rare and the failure mode was reachable before (e.g. `getData` errors), but the new loud-failure paths make it more likely.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Wrap the DAQ/frames result assembly in `try/finally` so the camera restore block always runs, setting `_dev_needs_restart = False` only after it ran.

### F2. `validFrames` is missing from `info()` when a result has zero frames

- **Where:** acq4/devices/Camera/Camera.py:966-978 (`CameraTaskResult.info`)
- **Scope:** in-diff
- **Problem:** The stated contract is that every result records `validFrames` (the camera counterpart of `validSamples`). `info()` still returns `{}` when there are no frames, so there is no key. A consumer that reads `info()['validFrames']` on an early partial (the first partials hold zero settled frames, or all of them for a fixed-count acquisition) or on a final empty result gets a `KeyError`. `info()` is called directly by `storeResult`, which writes it only when frames exist.
- **Importance:** 2. Consumers can use `.get()` or `settlement()['frames']`, but the contract is uneven.
- **Action:** fix
- **Solutions:**
  - **F2.1** Return `{"validFrames": 0}` when there are no frames, or document that `{}` means zero frames.

### F3. Dead `txLen`/`expLen` computations now emit RuntimeWarnings on early partials

- **Where:** acq4/devices/Camera/Camera.py:1034-1040 (`_computeFrameTimes`)
- **Scope:** outside-diff (code unchanged by the diff, but newly reachable with 0-1 pulse prefixes)
- **Problem:** `txLen` and `expLen` are computed and never used. With a partial exposure prefix holding fewer than two settled pulses, `.mean()` runs on an empty slice and emits "Mean of empty slice" RuntimeWarnings, with nan results. It runs on every cache invalidation, i.e. every new settled frame. This is harmless to results; the cost is log noise, and test runs that turn warnings into errors would fail.
- **Importance:** 1. Cosmetic.
- **Action:** ignore
- **Solutions:**
  - **F3.1** Remove the unused computations.

### F4. Pre-existing: `isDone()` is always True

- **Where:** acq4/devices/Camera/Camera.py:`CameraTask.isDone` (`self._stopTime is not None`, with `_stopTime` initialised to 0)
- **Scope:** outside-diff
- **Problem:** `_stopTime` is initialised to `0`, never `None`, so `isDone()` returns True from the start. This is not changed by the diff. It means camera tasks never gate end-of-task detection, which matters slightly more now that partial results run while the task is still in flight. `Manager.Task.isDone` only consults devices after the duration elapses, so there is no observed misbehaviour.
- **Importance:** 1
- **Action:** ignore
- **Solutions:**
  - **F4.1** Initialise `_stopTime` to `None` and adjust the `getResult` wait loop, in a separate change.
