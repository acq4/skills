# Bugs review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: bugs. Scope: `acq4/devices/Camera/Camera.py`. I traced the camera code into `DAQGenericTask` / `ResultAccumulator`, `FrameAcquisitionFuture`, `Manager.Task` (stop, getResult and partial emission) and `SettlementMixin`.

What I checked and found sound:
- Settled frame times equal the final ones in precise mode. The *i*-th settled frame takes the *i*-th on-edge, which lies inside the settled exposure prefix. That prefix is checked bit-for-bit against the final data, and its Time axis uses the same `rate` and `numPts` as the final one. The zero-filled unsettled tail can only add edges after the settled ones.
- In camera-timestamp mode, frame times equal the final ones.
- `_ExposureEdges` handles chunk boundaries correctly.
- There is no lock-order deadlock between `_partialLock` and `result.lock`, because the reader thread only uses non-blocking acquires.
- The final frame list is a superset of every peek, since `FrameAcquisitionFuture._frames` is append-only and `peekAtResult` returns a copy.

### F1. When final frames don't extend the partial, getResult() logs a warning and quietly returns a different object instead of raising

- **Where:** acq4/devices/Camera/Camera.py:775–785
- **Scope:** in-diff
- **Problem:** The stated intent says: "If settled values, layout or dtype disagree with the final data … `getResult()` logs and raises instead of returning a different object". `ResultAccumulator._fail` does that for DAQ data. The camera path does the opposite:
  - It logs only a warning.
  - It builds a fresh `CameraTaskResult` and returns it.
  - The object every partial consumer holds (TaskRunner camera dock, analysis modules, handlers) is never completed: `isComplete()` stays False and its frames stay at the last partial.

  AGENTS.md says not to turn a failure into a result that looks plausible. `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` pins this fallback. With the real `FrameAcquisitionFuture` the branch appears unreachable, because the final list is the same append-only list the partials were copied from. So either it is dead defensive code, or, if a future or driver change makes it reachable, it hides a real mismatch behind a warning and leaves consumers with a stale object.
- **Importance:** 3 — the code contradicts the PR's stated failure contract and the project's error-handling rule, and orphans the published object.
- **Action:** fix
- **Solutions:**
  - **F1.1** Log an error and raise `RuntimeError`, as `ResultAccumulator._fail` does. Change the test to expect the raise.
  - **F1.2** Delete the `_isPrefixOf` check and the fallback as a state that cannot occur. Always call `_finish()` on the existing object, and drop the test.
  - **F1.3** Keep the fallback, but weaken the PR description's "loud failures" claim so it covers DAQ data only. Also mark the orphaned partial object complete, or failed, so consumers stop waiting on it.

### F2. When the DAQ result raises, CameraTask.getResult() skips stopping the frame future and restoring the camera

- **Where:** acq4/devices/Camera/Camera.py:766–790
- **Scope:** in-diff
- **Problem:** `getResult()` calls `DAQGenericTask.getResult(self)` first. This change adds raises there on purpose: `ResultAccumulator._fail` covers layout or settled-value mismatch and a listener holding the lock for more than 2 s, and `DaqChannelAccumulator.finalize` raises on a changed output waveform. If any of these raise, the rest of `getResult()` is skipped:
  - `_future.stop()` and the frame collection.
  - The camera stop/restart block at 786–790.

  What goes wrong depends on the camera's state before the task:
  - If it was not running before the task, it is left running.
  - If it needed a restart and was running, it was halted in `stop()` (`stopCamera()`) and is not restarted, so live imaging stays frozen.

  `Manager.Task.stop` catches the exception and then calls `storeResult()` → `getResult()`, which repeats the same failure. Any exception from `DAQGenericTask.getResult` already behaved this way, but the change adds deliberate raise paths, so it now happens on purpose.
- **Importance:** 2 — it only follows an already-loud failure, but leaves the camera in the wrong state.
- **Action:** fix
- **Solutions:**
  - **F2.1** Wrap the DAQ-result/frames section in `try/finally` so the future stop and the camera restore at 786–790 always run, then re-raise.

### F3. Per-run state is not reset in configure(), so a re-executed Task republishes the previous run's camera result

- **Where:** acq4/devices/Camera/Camera.py:629–632, 646–717, 799–800
- **Scope:** in-diff
- **Problem:** `Manager.Task.execute()` can be called more than once on the same Task. `TestPulse` reuses `_lastTask` this way, and `execute()` resets `result` and the partial-result state on each run. `DAQGenericTask.configure()` now calls `self._resultAcc.reset()` so each run gets a fresh result. `CameraTask` never resets `resultObj`, `_resultComplete` or `_exposureEdges`. On a second run:
  - `partialResult()` and `getResult()` both return run 1's completed object, with run 1's frames and DAQ data.
  - The DAQ device in the same partial carries run 2's new object.

  If `_resultComplete` were reset alone, the stale `_exposureEdges` (its `_scanned` offset and run 1's edges) would give wrong settled frame counts. `getResult()`'s staleness existed before (`if self.resultObj is None`); the partial path and the mismatch with the DAQ reset are new.
- **Importance:** 2 — no current caller re-executes a camera task, but the DAQ base class now supports it and the camera does not.
- **Action:** fix
- **Solutions:**
  - **F3.1** In `configure()`, reset `resultObj = None`, `_resultComplete = False` and `_exposureEdges = None` under `_partialLock`, next to the `DAQGenericTask.configure` call.

### F4. The _ExposureEdges docstring claims frameTimes()' off-edge rule, but frameTimes() uses `exd < 0.5`

- **Where:** acq4/devices/Camera/Camera.py:868–870, 895, 1048
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` treats an off-edge as a drop of more than 0.5 (`exd < -0.5`) and says this matches `frameTimes()`. `frameTimes()` actually uses `exd < 0.5`, which counts every non-rising sample as an off-edge. That is an old bug, and harmless today because `offTimes` only feeds the unused `txLen` and `expLen`. The settled frame count does not depend on that rule, so results are correct. The docstring is wrong, though, and the two rules will diverge if `offTimes` is ever used.
- **Importance:** 1 — documentation mismatch; no wrong output today.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Fix `frameTimes()` to `exd < -0.5`, or reword the docstring to say only the on-edge rule is shared.
