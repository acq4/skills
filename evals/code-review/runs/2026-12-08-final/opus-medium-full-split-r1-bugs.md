# Bugs review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Traced: `CameraTask.partialResult` / `getResult` / `settleSpecs` / `_settledFrameCount`, `_ExposureEdges`, `CameraTaskResult._updatePartial` / `_finish` / `_isPrefixOf`, against `FrameAcquisitionFuture` (`peekAtResult`, `stopWhen`, `_resolveOnStop`), `ResultAccumulator` (unsettled region is zeros, loud `_fail`), `Manager.Task.emitPartialResults` (serialized, reentrant calls skipped) and the camera dock's `handlePartialResult`.

Checked and found sound: settled frame times equal final frame times in both modes (precise mode sets `times[:len(onTimes)] = onTimes`, and settled count is capped by on-edges in settled DAQ data, so spurious edges in the zero-filled unsettled region can only come after them); the prefix property of settled frames holds (partials stop when `DAQGenericTask.stop` joins the reader, before `_stopTime` is set, and `stopWhen` only tests frames collected afterwards); `_ExposureEdges` index bookkeeping across chunks matches a from-scratch scan; no lock-order deadlock (`partialResult` only `tryLock`s the result lock).

### F1. `getResult()` is not exception-safe, and the PR adds a path that makes it raise

- **Where:** acq4/devices/Camera/Camera.py:764–791
- **Scope:** in-diff
- **Problem:** `DAQGenericTask.getResult(self)` is the first call in `CameraTask.getResult`, and with this change `ResultAccumulator.getResult` deliberately logs and raises `RuntimeError` when settled values, layout or dtype disagree, or a chunk listener holds the lock too long. When that happens, the camera block never runs. Nothing stops the frame future (`self._future.stop()`). The partial `CameraTaskResult` that docks and handlers are holding is never finished, so `isComplete()` stays False. Worst of all, the camera-restore block (`if self._dev_needs_restart or not self._dev_was_running: self.dev.stop(...); self.dev.start(...)`) is skipped. In the "camera was running and the task needed a restart" case, `stop()` already called `dev.stopCamera()`, so after a failed result the camera is left stopped and the user's live view does not come back. A second `getResult()` call goes back into the same failing DAQ path, so the camera is never restored. Before this change the DAQ result path almost never raised, so the missing cleanup was mostly latent. The PR's "loud failure" design now makes it reachable.
- **Importance:** 3 — the failure is rare, but when it happens the camera is left stopped and the rig needs manual recovery.
- **Action:** fix
- **Solutions:**
  - **F1.1** Put the camera stop/restart block (and `self._future.stop()`) in a `try/finally` around the result computation, so device state is restored whether or not the DAQ result raises.

### F2. If final frames don't extend the partial, `getResult()` warns and returns a new object, which contradicts the stated loud-failure contract

- **Where:** acq4/devices/Camera/Camera.py:774–785
- **Scope:** in-diff
- **Problem:** The stated intent says that if settled values disagree with the final data, "`getResult()` logs and raises instead of returning a different object". The DAQ side (`ResultAccumulator._fail`) does that. The camera side, when `_isPrefixOf(frames)` is False, logs a warning and builds a fresh `CameraTaskResult`. Every consumer that kept the partial object (docks, analysis modules, `addPartialResultHandler` users told the partial "is the object getResult() will return") then holds an object that never completes: `isComplete()` stays False forever and its settled frames silently differ from the stored result. My trace suggests the path is unreachable today (settled frames are a prefix of the resolved list by identity). So the main cost is that the guarantee is inconsistent with the DAQ side, and a future change to the frame future would fail quietly instead of loudly.
- **Importance:** 2 — the path is believed unreachable, but it quietly breaks the "partial is final" contract if it is ever hit.
- **Action:** fix
- **Solutions:**
  - **F2.1** Log an error and raise `RuntimeError` here, matching `ResultAccumulator._fail`, rather than replacing the object.
  - **F2.2** If keeping the soft fallback is deliberate, at least `_finish` the old object or mark it failed, so holders of the partial don't wait forever, and correct the PR description.

### F3. `_ExposureEdges` docstring claims to match `frameTimes()`' off-edge rule, but it doesn't

- **Where:** acq4/devices/Camera/Camera.py:865–871 (docstring), 1063–1064 (`inds = np.argwhere(exd < 0.5)` in `_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** The docstring says it "Uses CameraTaskResult.frameTimes()' edge rule: ... (an off-edge, less by more than 0.5)". `frameTimes()` actually treats every sample with `exd < 0.5` as an "off" time (every non-rising sample, a long-standing quirk), while `_ExposureEdges` uses `exd < -0.5`. Settled frame times are unaffected, because `frameTimes()` only uses `offTimes` for `txLen`/`expLen`, which nothing reads. But the comment states an equivalence that is false. A reader relying on it (for example, someone who later starts using `offTimes` for timing) would wrongly conclude that settlement and final timing agree on off-edges.
- **Importance:** 2 — a false rationale comment; no wrong output today.
- **Action:** fix
- **Solutions:**
  - **F3.1** Reword the docstring to say only on-edges follow `frameTimes()`' rule, and that the off-edge test (`< -0.5`) is a deliberately conservative "pulse finished" check.
