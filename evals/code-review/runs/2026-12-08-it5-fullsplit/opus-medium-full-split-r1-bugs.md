# Bugs review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: bugs. Scope: acq4/devices/Camera/Camera.py only. I also read the code it calls (DAQGeneric `ResultAccumulator`, `SettlementMixin`, `FrameAcquisitionFuture`, `Manager.Task.emitPartialResults`) to trace behaviour.

Checked and found sound: `_ExposureEdges` on-edge detection matches `frameTimes()`'s on-edge rule, including the `triggerProtocol` first-sample case. Settled frames only ever take times from on-edges that are already settled, so the precise times they publish are final. Zeros in the unsettled DAQ region come after the settled prefix and cannot shift the first n `onTimes`. `Manager._partialEmitLock` serializes `partialResult()` across reader threads, so the non-blocking `_partialLock` can only collide with `getResult()`. The pyqtgraph `Mutex.tryLock()` that `_updatePartial` uses returns a bool. Settled counts cannot decrease.

### F1. If the DAQ result fails to complete, CameraTask.getResult skips the camera cleanup and leaves the camera stopped or not restarted

- **Where:** acq4/devices/Camera/Camera.py:764–791
- **Scope:** in-diff
- **Problem:** `getResult()` calls `DAQGenericTask.getResult(self)` first. That call can now raise `RuntimeError` in new cases: settled values differ from the final data, the layout or dtype differs, or a chunk listener holds the lock longer than `_FINISH_LOCK_TIMEOUT` (see `ResultAccumulator._finish`). When it raises, the rest of `getResult()` does not run. That includes `self._future.stop()` and the `_dev_needs_restart` / `_dev_was_running` block that stops the camera and starts it again. `_resultComplete` stays False. A camera that was running before the task and needed a restart then stays stopped, and a camera the task started is never stopped. The PR's "loud failure" therefore leaves the device in the wrong state as well as raising.
- **Importance:** 3 — the failure path is new and rare, but when it happens the camera is left in the wrong state after the task.
- **Action:** fix
- **Solutions:**
  - **F1.1** Run the future stop and the camera restart/stop in a `try/finally` around the DAQ result and frame collection, then re-raise.

### F2. If the final frames do not extend the partial, getResult quietly returns a different object, contrary to the stated "loud failures" contract

- **Where:** acq4/devices/Camera/Camera.py:775–785
- **Scope:** in-diff
- **Problem:** The stated intent says: "If settled values, layout or dtype disagree with the final data ... `getResult()` logs and raises instead of returning a different object". The partial result is meant to be the final result. When the final frames are not an identity prefix-extension of the published settled frames, the camera only logs a warning and builds a new `CameraTaskResult`. Any consumer that kept the partial object (docks, analysis modules, `addPartialResultHandler` users) then holds an object that never reaches `isComplete()`. That object also contains frames that are missing from the stored result, which is exactly the silent divergence the design is meant to prevent. The DAQ side (`ResultAccumulator._fail`) raises in the matching case, so the two devices treat the same failure differently.
- **Importance:** 3 — the case should be rare, but when it happens the behaviour is the silent divergence the PR says cannot happen.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Log an error and raise, matching `ResultAccumulator._fail`. Make sure the camera cleanup from F1 still runs.
  - **F2.2** If returning a new object is intended for cameras, document the exception in the PR and mark the old partial complete or invalid so its holders can tell.

### F3. Partials with one settled frame make frameTimes() emit numpy RuntimeWarnings on every early repaint

- **Where:** acq4/devices/Camera/Camera.py:1044–1067 (called via `asMetaArray()` on partial results)
- **Scope:** in-diff (the code is unchanged, but this PR is what makes it run on 1-frame partials)
- **Problem:** In precise-timing mode the first partials often hold exactly one settled frame while the settled DAQ prefix holds one on-edge. `expLen = (offTimes[1:len(onTimes)] - onTimes[1:len(offTimes)]).mean()` then takes the mean of an empty slice. `framePeriod = (times[-1]-times[0])/(len(times)-1)` divides 0.0 by 0. Each raises a numpy `RuntimeWarning` ("Mean of empty slice", "invalid value encountered"). The camera dock calls this on the GUI thread for every partial that is repainted. Before this PR the path ran only for whole-task results with a single frame. Now it runs at the start of most triggered runs. The values computed are unused or NaN, but the warnings pollute logs and test output.
- **Importance:** 2 — noise rather than wrong data, but it occurs routinely, and test output is expected to be clean.
- **Action:** fix
- **Solutions:**
  - **F3.1** Skip the `expLen`/`txLen`/`framePeriod` computations when there are too few samples (they are unused or only used for extrapolated frames), or wrap them in `np.errstate`.

### F4. The `_ExposureEdges` docstring claims to use frameTimes()' off-edge rule, but frameTimes() detects off-edges with `exd < 0.5`

- **Where:** acq4/devices/Camera/Camera.py:865–871 vs 1040–1041
- **Scope:** in-diff
- **Problem:** The docstring says off-edges are samples whose value drops "by more than 0.5", as in `frameTimes()`. But `frameTimes()` computes `offTimes` from `np.argwhere(exd < 0.5)`, which matches every flat sample too, not only falling edges. That is an existing bug in `frameTimes()`, and its only effect today is on the unused `txLen`/`expLen`. The new class uses the correct `< -0.5`, so settlement is right. The comment, however, claims an equivalence that does not hold, and a reader who trusts it may "align" one function with the other in the wrong direction.
- **Importance:** 2 — the comment is false, though nothing behaves wrongly today.
- **Action:** fix
- **Solutions:**
  - **F4.1** Say in the docstring that only the on-edge rule matches `frameTimes()`, or fix `frameTimes()`'s off-edge test to `< -0.5` in a separate change.

### F5. A reused CameraTask never resets its result state, while its DAQ part does

- **Where:** acq4/devices/Camera/Camera.py:629–632, 645–733 (`configure`)
- **Scope:** in-diff
- **Problem:** `DAQGenericTask.configure()` calls `self._resultAcc.reset()` so that a re-executed `Manager.Task` starts with a fresh DAQ result. `CameraTask.configure()` does not reset `resultObj`, `_resultComplete` or `_exposureEdges`. On a second `execute()` of the same Task, `partialResult()` and `getResult()` return the first run's completed `CameraTaskResult`, and its `daqResult` refers to the old DAQ array. The stale `resultObj` is pre-existing (`if self.resultObj is None`), but the PR adds more state that is never reset and makes the camera result's DAQ part disagree with the DAQ device's own fresh result.
- **Importance:** 2 — it depends on Task objects being re-executed, which is uncommon. Mostly pre-existing.
- **Action:** ask_human
- **Solutions:**
  - **F5.1** Reset `resultObj`, `_resultComplete` and `_exposureEdges` at the top of `CameraTask.configure()`, matching the DAQ reset.
