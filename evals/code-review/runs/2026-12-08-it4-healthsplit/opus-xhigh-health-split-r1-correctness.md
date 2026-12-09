# Correctness review: acq4/devices/Camera/Camera.py, mini-rig@175c16bf..claude/partial-task-results@8fe76c61

Overall, the core claim holds for the camera. A frame counts as settled only when `min(nArrived, completePulses)` allows it. `_ExposureEdges` finds on-edges in the settled exposure prefix the same way, incrementally, and it is conservative (it requires a falling edge too). `FrameAcquisitionFuture._frames` is append-only. Together these mean the times of settled frames equal the final times, and the partial frames always form a prefix of the final ones. The lock order (`_partialLock` → accumulator `_lock` / `result.lock`) has no inversion with `getResult()`. The findings below are mostly about edges and the contract.

### F1. A DAQ "loud failure" in getResult() skips the camera's cleanup and loses its frames

- **Where:** acq4/devices/Camera/Camera.py:764–791 (call at 767, restore block at 786–790); raise paths in acq4/devices/DAQGeneric/resultAccumulator.py:190–207
- **Scope:** in-diff
- **Problem:** `CameraTask.getResult()` calls `DAQGenericTask.getResult()` first, with no try/finally. The change makes that call raise on purpose in new cases: settled values differ from final, layout or dtype mismatch, and a chunk listener holding the lock for more than 2 s. When it raises:
  - `self._future.stop()`/`wait()` never run, so frames that are good are dropped. Manager sets `result['Camera'] = None`.
  - The camera restore block is skipped. A camera that `stop()` halted with `stopCamera()` (`_dev_needs_restart and _dev_was_running`) stays stopped, and a camera that was not running before the task stays running.
  - The partial `CameraTaskResult` that consumers already hold never completes.

  The structure was there before, but before the change the call raised only on hardware or driver errors. This change turns its assertions into hardware-state side effects for the one device whose `getResult()` does cleanup after the DAQ call.
- **Importance:** 3 — rare by design, but when it fires the camera is left in the wrong run state for the next task and the frames are discarded.
- **Action:** fix
- **Solutions:**
  - **F1.1** Collect the frames and run the restart/stop block in a `finally` (or before the DAQ call), then re-raise the DAQ error.
  - **F1.2** Catch the DAQ error, finish the camera result with `daqResult=None`, and flag it in `info()` or `partialResultErrors`, so the frames survive.

### F2. The "frames do not extend the partial" path returns a different object with only a warning, against the stated contract

- **Where:** acq4/devices/Camera/Camera.py:775–785
- **Scope:** in-diff
- **Problem:** The intent says the partial result *is* the final result, and that on disagreement `getResult()` "logs and raises instead of returning a different object". `ResultAccumulator` does exactly that. The camera instead logs a warning and builds a new `CameraTaskResult`, so any consumer holding the partial object keeps one where `isComplete()` stays False forever. The branch is also dead in production. `peekAtResult()` returns prefixes of `FrameAcquisitionFuture._frames`, which is append-only, and `wait()` returns that same list. Fixed-count futures publish `[]`. Only a test that swaps `future._frames` reaches the branch (test_camera_partial_results.py:316–323).
- **Importance:** 2 — unreachable today, but it encodes a contract violation that a future change to the frame future would expose silently.
- **Action:** fix
- **Solutions:**
  - **F2.1** Log an error and raise, as `ResultAccumulator._fail` does, and update the test to expect that.
  - **F2.2** Drop the check and assert that the frames form a prefix, since the future guarantees it.

### F3. The 'frames' SettleSpec misstates when frames update

- **Where:** acq4/devices/Camera/Camera.py:818–829
- **Scope:** in-diff
- **Problem:** TaskRunner reports the expected lag as `updateInterval + delay` (TaskRunner.py:53–54).
  - In precise mode, `delay` is only the exposure channel's delay. A frame settles only after its pulse's falling edge has settled and the frame has arrived, which adds the exposure duration plus readout and transfer. A 200 ms exposure at 50 ms updates is reported as about 50 ms of lag when the real lag is over 250 ms.
  - In camera-timestamp mode, `0.0` likewise ignores exposure and readout.
  - The camera also reports `SettleSpec(0.0)` when it has no DAQ channels of its own. Partials come only from DAQ chunks, so a task with a camera and no buffered DAQ channels gets no updates, yet the `!` indicator stays hidden. The test asserts this (test_camera_partial_results.py:186).
- **Importance:** 2 — the user-facing report is misleading, but data correctness is unaffected.
- **Action:** fix
- **Solutions:**
  - **F3.1** Add the commanded or current exposure time (and a readout estimate, if the camera has one) to the frames delay in both timed modes.
  - **F3.2** In `Task.settleSpecs()`, mark every component as not updating when no device task has a chunk source.

### F4. frameTimes() on early partials emits RuntimeWarnings, and the tests suppress all RuntimeWarnings to hide them

- **Where:** acq4/devices/Camera/Camera.py:1052, 1055, 1077; acq4/devices/Camera/tests/test_camera_partial_results.py:23–28; acq4/devices/Camera/tests/test_camera_task_mock.py:45–49
- **Scope:** in-diff
- **Problem:** I reproduced this. In precise mode with one settled frame and one pulse, `res.frameTimes()` emits "Mean of empty slice" and two "invalid value encountered in scalar divide" warnings. The cause is `expLen` over empty slices plus `framePeriod = 0/0`. Before this change, only a final result with a single pulse hit this. Now every precise-mode run passes through such partials, and `AnalysisModule.newPartialFrame` invites consumers to read times from them. The autouse fixture `warnings.simplefilter('ignore', RuntimeWarning)` silences these and any other RuntimeWarning (for example, int32 overflow in the edge diff) in both camera test modules, so the tests cannot catch a new one.
- **Importance:** 2 — noise for future consumers, and the blanket filter weakens the tests.
- **Action:** fix
- **Solutions:**
  - **F4.1** Guard `txLen`/`expLen`/`framePeriod` for short arrays (they are unused for the returned times anyway), then remove the blanket filter or narrow it to an expected-warning assertion.

### F5. Per-run camera state is never reset, unlike the DAQ part of the same task

- **Where:** acq4/devices/Camera/Camera.py:629–632, 646–717
- **Scope:** in-diff
- **Problem:** `resultObj`, `_resultComplete` and `_exposureEdges` are set only in `__init__`. Meanwhile `DAQGenericTask.configure()` now calls `_resultAcc.reset()`, and `Manager.Task.execute()` resets per-run partial state. Task objects do get re-executed (TestPulse reuses `_lastTask`). A re-executed camera task would return the first run's completed result from both `partialResult()` and `getResult()`, and it would skip the future stop and the camera restore. The staleness of `resultObj` was there before, and no current caller re-executes a camera task, but the new state follows the same pattern.
- **Importance:** 2 — latent, with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F5.1** Reset `resultObj`, `_resultComplete` and `_exposureEdges` at the start of `configure()`.

---

Checks: 36/36 tests in `acq4/devices/Camera/tests/test_camera_partial_results.py` pass (acq4 conda env with PyQt5, gentletask on PYTHONPATH, no bytecode or cache written to the worktree). `test_camera_task_mock.py` aborts inside Qt in this environment, so the mock-rig path was not run.
