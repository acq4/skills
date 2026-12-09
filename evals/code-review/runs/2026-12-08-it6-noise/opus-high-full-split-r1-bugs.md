# Bugs review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

I traced the camera partial-result path end to end: `CameraTask.partialResult` and `getResult`, `_ExposureEdges`, `CameraTaskResult._updatePartial`, `_finish` and `_computeFrameTimes`, and what they call (`ResultAccumulator` in `acq4/devices/DAQGeneric/resultAccumulator.py`, `FrameAcquisitionFuture`, `Manager.Task._emitPartialResults`).

The central claim holds. A settled frame's time matches the final time:
- In the precise-timing case, a settled frame is matched to the i-th on-edge. That edge comes from settled exposure samples, which are never rewritten. Frames are only settled up to the number of completed pulses, so in both the partial and the final `frameTimes()` every settled frame gets its exact `onTimes[i]` and never an extrapolated time.
- In the camera-timestamp case, the final frames are an append-only extension of the peeked frames, because `FrameAcquisitionFuture._frames` is only ever appended to.

The locks are safe. `getResult` takes `_partialLock` and then the result lock. `partialResult` takes `_partialLock` without blocking and the result lock with `tryLock`. Nobody waits on `_partialLock` while holding the result lock, so the two cannot deadlock.

The remaining problems sit on failure paths and in a docstring.

### F1. A loud DAQ failure in getResult() skips the camera stop/restore and leaves the published camera result incomplete forever

- **Where:** acq4/devices/Camera/Camera.py:764–791
- **Scope:** in-diff
- **Problem:** `getResult()` calls `DAQGenericTask.getResult(self)` first, outside any try/finally. This change makes that call raise on purpose: `ResultAccumulator._finish` raises `RuntimeError` if settled values, layout or dtype disagree, or if a chunk listener holds the lock for more than 2 s. When it raises:
  - `self._future.stop()` never runs.
  - The camera restore below the `with` block never runs. A camera stopped with `stopCamera()` in `stop()` (when `_dev_needs_restart and _dev_was_running`) stays stopped, so the user's live view does not come back.
  - The `CameraTaskResult` that partial handlers and docks already hold never gets `_finish()`. Its `isComplete()` stays False for good.
  - Each retry of `getResult()` hits the same DAQ failure.

  Before this change, `DAQGenericTask.getResult` raised only on hardware or read errors. This change adds deliberate raise paths, so the gap now matters on a path it designed.
- **Importance:** 3 — the trigger is rare (it needs a bug or a stuck listener elsewhere), but the camera is left stopped after a failed task with no hint why.
- **Action:** fix
- **Solutions:**
  - **F1.1** Put the frame-future stop and the camera stop/restart in a `try/finally` around the DAQ `getResult()` and the frame wait, so they run whether or not the DAQ result can be completed. Then re-raise.

### F2. When final frames don't extend the partial, getResult() warns and returns a different object instead of failing loudly

- **Where:** acq4/devices/Camera/Camera.py:776–784
- **Scope:** in-diff
- **Problem:** The stated contract says that if settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object". The DAQ accumulator does that. The camera does the opposite: it logs a warning, builds a new `CameraTaskResult`, and returns it. The object that partial handlers, docks and `AnalysisModule.newPartialFrame` consumers already received is then never completed (`isComplete()` stays False), and its settled frames may differ from what is finally stored. Consumers that track the partial object by identity would never see it finish. With today's `FrameAcquisitionFuture` (frames are only appended) and the fixed-count future (partials are always empty), this branch should not be reachable. That makes the fallback a silent substitute for an invariant violation rather than useful recovery.
- **Importance:** 2 — not reachable with the current futures, but it contradicts the stated contract and hides a real settled-value violation if a future implementation changes.
- **Action:** fix
- **Solutions:**
  - **F2.1** Log an error and raise `RuntimeError` when `_isPrefixOf(frames)` is false, matching `ResultAccumulator._fail`.

### F3. _ExposureEdges docstring misstates frameTimes()' off-edge rule, and the off-edge requirement it adds is not reflected in the reported lag

- **Where:** acq4/devices/Camera/Camera.py:865–904, 818–828; compare 1048
- **Scope:** in-diff
- **Problem:** The docstring says it "Uses CameraTaskResult.frameTimes()' edge rule", including an off-edge defined as a drop of more than 0.5. `frameTimes()` actually computes off-times with `exd < 0.5`, which matches almost every sample, and uses off-times only for the unused `txLen`/`expLen`. Frame times there depend on on-edges alone. The off-edge test in `completePulses()` is therefore an extra, stricter rule, not frameTimes' rule:
  - Each frame settles one exposure duration later than its time actually becomes final.
  - On a line that stays high across back-to-back exposures, even frame 0 never settles during the run.
  - `settleSpecs()` reports `frames` with only the exposure channel's DAQ delay. The TaskRunner's "expected lag" leaves out that wait for the off-edge, and also the frame transfer latency.

  Settled values remain correct. The cost is a comment a reader will trust wrongly, plus understated lag.
- **Importance:** 2 — the false comment invites a later "fix" that breaks the conservative gating; the lag underreport is cosmetic.
- **Action:** fix
- **Solutions:**
  - **F3.1** Reword the docstring: on-edges follow frameTimes' rule, and a pulse also needs a later drop of more than 0.5, which is this class's own conservative completeness test.
  - **F3.2** Optionally, describe the extra exposure-length and frame-transfer lag in the `frames` SettleSpec reason, or add it to the delay.
