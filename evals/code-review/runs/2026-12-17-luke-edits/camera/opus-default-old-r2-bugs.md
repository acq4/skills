# Bugs review: acq4/devices/Camera/Camera.py (175c16bf..8fe76c61)

What I traced: `CameraTask.partialResult()` / `getResult()` / `settleSpecs()`, `_ExposureEdges` against `CameraTaskResult.frameTimes()`, `FrameAcquisitionFuture` (peek / stopWhen / `_resolveOnStop`), `ResultAccumulator` (`partialResult`, `_onChunk`, `getResult`), NiDAQ `Task._onChunk` → `Manager.Task.emitPartialResults`, and the camera dock's `handlePartialResult`.

Checked and found sound:
- **Lock order.** `_partialLock` → accumulator `_lock` on the reader thread. `getResult` takes the accumulator lock and releases it before it takes `_partialLock`, so the two can't deadlock. Emits happen after the chunk listeners return, so a listener never holds the accumulator lock during an emit.
- **Edge detection matches.** `_ExposureEdges` finds on-edges at the same indices as `frameTimes()`, including the `triggerProtocol` / `ex[0] > 0.5` case.
- **Settled frame times are final.** The time axis is the same `linspace` in the partial and the final result. A partial's settled frame count is at most the number of on-edges in the settled exposure prefix. So every settled frame's time is `onTimes[i]`, the same value the final result computes, and a settled frame is never given an extrapolated time.
- **Published frames are a prefix of the final list.** They are copies of the future's `_frames`, and the final frames are that same list.

### F1. If DAQ `getResult()` raises, the camera is left in the wrong state and the frame future is never stopped

- **Where:** acq4/devices/Camera/Camera.py:764–791
- **Scope:** in-diff
- **Problem:** `CameraTask.getResult()` first calls `DAQGenericTask.getResult(self)`. This change makes that call raise on purpose ("loud failures"). `ResultAccumulator._fail` raises when the layout or dtype doesn't match, when settled values differ, or when a chunk listener holds the lock for more than 2 s. The accumulator also raises if an output waveform changed. When any of these fires for a camera task, everything after the call is skipped:
  - `self._future.stop()` never runs. A continuous `FrameAcquisitionFuture` keeps its monitor thread running and collecting frames until `stopWhen` matches or the 10 s timeout fails it.
  - The restore block never runs:
    - A camera that was running before the task and needed a restart was already stopped with `stopCamera()` in `stop()`, and it stays stopped (live view dead).
    - A camera that was not running before the task stays running.
  - `_resultComplete` stays False, so the object already published by `partialResult()` never becomes complete.
  - `Manager.Task.stop` logs the error, stores `None` for the device, then calls `storeResult()`, which calls `getResult()` again. That retries the whole finish against DAQ tasks that are already stopped.

  These are rare assertion-style failures, but when one fires the camera ends in the wrong state, on top of the error the change set out to report.
- **Importance:** 2 — rare trigger, but it leaves hardware in the wrong state after a failure the change raises deliberately.
- **Action:** fix
- **Solutions:**
  - **F1.1** Do the frame-future stop and the camera stop/restart in a `try/finally` around the DAQ result and frame collection, so they run whether or not `DAQGenericTask.getResult` raises.

### F2. When the final frames don't extend the partial ones, `getResult()` swaps in a new object with only a warning

- **Where:** acq4/devices/Camera/Camera.py:775–785, 950–953
- **Scope:** in-diff
- **Problem:** The stated contract says that if settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object". `ResultAccumulator` follows that. The camera instead logs a warning and returns a new `CameraTaskResult`. Consumers that kept the published partial object, such as AnalysisModules and handlers that cache `id(result)`, are left with an object that never becomes complete (`isComplete()` stays False) and holds frames that disagree with the stored data.

  The check also compares only frame identity, not the frame times that were published as settled. AGENTS.md forbids turning a failure into a plausible-looking substitute.

  From the current `FrameAcquisitionFuture`, the branch looks unreachable: partials are copies of the list that `wait()` returns. So this is a contract violation rather than a live wrong answer.
- **Importance:** 2 — contradicts the stated contract and the project's error-handling rule; not reachable today.
- **Action:** fix
- **Solutions:**
  - **F2.1** Log an error and raise `RuntimeError`, like `ResultAccumulator._fail`, instead of building a new object.
  - **F2.2** Drop the check as unreachable and document the prefix guarantee that `FrameAcquisitionFuture` provides.

### F3. The `'frames'` SettleSpec understates the lag the TaskRunner `!` report shows

- **Where:** acq4/devices/Camera/Camera.py:817–828, 846–850, 897–899
- **Scope:** in-diff
- **Problem:** The two branches understate the lag in different ways:
  - **Precise timing.** `_settledFrameCount` counts a frame only after its exposure pulse's off-edge has settled (`completePulses`: on-edges before the last off-edge). Yet `settleSpecs()` reports only the exposure channel's downsampling delay. The real lag also includes the full exposure width plus frame transfer. With long exposures (hundreds of ms), the report shows a near-zero lag while frames trail by a whole exposure.
  - **"camera timestamps".** This branch reports `0.0`, but frames are settled only when they arrive.

  The intent says the report shows the "expected lag". Requiring the off-edge doesn't affect correctness: frame *i*'s time is `onTimes[i]`, which is final once the on-edge is settled. So it only adds lag.
- **Importance:** 2 — the user-facing report is misleading; no data is wrong.
- **Action:** fix
- **Solutions:**
  - **F3.1** Count settled on-edges instead of complete pulses, which removes the extra exposure-width lag.
  - **F3.2** Keep complete pulses, and state in the SettleSpec reason that the lag includes the exposure and readout time.

### F4. The camera's per-run result state is not reset on reconfigure, while the DAQ part is

- **Where:** acq4/devices/Camera/Camera.py:629–633, 643–735
- **Scope:** in-diff
- **Problem:** `Manager.Task.execute()` resets its own per-run state, and `DAQGenericTask.configure()` now calls `self._resultAcc.reset()` so the device task can run again. `CameraTask.configure()` does not reset `resultObj`, `_resultComplete` or `_exposureEdges`.

  If a `Manager.Task` containing a camera is executed a second time, the second run's `getResult()` and every `partialResult()` return the first run's completed result. Meanwhile its DAQ part starts a fresh accumulator. If the result were ever cleared, the stale `_exposureEdges` (with `_scanned` at full length) would hold back every frame. The stale `getResult()` behaviour was already there before this change (`if self.resultObj is None`); the new state copies it. TaskRunner creates a new task per run, so the main GUI path is not affected.
- **Importance:** 2 — affects only callers that re-execute a task, and the core of it predates this change.
- **Action:** fix
- **Solutions:**
  - **F4.1** Reset `resultObj`, `_resultComplete` and `_exposureEdges` (under `_partialLock`) at the start of `configure()`, matching `_resultAcc.reset()`.
