# Bugs review: acq4/devices/Camera/Camera.py

Change: `mini-rig` 175c16bf4..`claude/partial-task-results` 8fe76c610, limited to `acq4/devices/Camera/Camera.py`. I traced callers and callees: `Manager.Task._emitPartialResults`, `NiDAQ._onChunk`, `DAQGenericTask`/`ResultAccumulator`, `FrameAcquisitionFuture`, `CameraTaskGui`, `TaskRunner.partialUpdateReport`.

What I checked and found sound:
- The core claim holds: a settled frame's time in a partial equals its final time. `_ExposureEdges` finds the same on-edges as `frameTimes()` and needs a falling edge before it counts one. Settled frames therefore always fall inside the `times[:len(onTimes)] = onTimes` branch, so no extrapolation is involved. In the timestamp modes, `times - times[0]` gives the same values for any prefix of the frames.
- Partial frames are always a prefix of the final frames, because `FrameAcquisitionFuture._frames` only grows by appending.
- Locks: no ordering cycle among `CameraTask._partialLock`, `ResultAccumulator._lock` and `CameraTaskResult.lock`.
- `test_camera_partial_results.py`: 36 passed (acq4 env, PyQt5). `test_camera_task_mock.py` and `test_camera_task_gui.py` abort inside Qt in this environment, so I could not run them.

### F1. Camera frames report live updates even when nothing will drive a partial

- **Where:** acq4/devices/Camera/Camera.py:818–829
- **Scope:** in-diff
- **Problem:** Only `NiDAQ._onChunk` calls `Task.emitPartialResults()` (nidaq.py:292). A camera partial therefore exists only when some DAQ in the same task is reading in chunks. `settleSpecs()` ignores this. Outside fixed-count mode with no precise timing, it always returns `frames: SettleSpec(0.0, "camera timestamps")`.
  - **Camera-only task** (Normal trigger mode, no DAQ device): the user sets "Update every", and every component claims to update. `partialUpdateReport` returns `''`, so the red `!` stays hidden, yet the camera dock never updates during the run.
  - **Update interval not shorter than the acquisition:** NiDAQ declares `'': SettleSpec(inf, ...)` and installs no chunk handler. The report still lists the camera frames with an "expected lag", although they will not update either.

  The PR lists "tasks with no buffered DAQ channels get none" as a known limit. The indicator built to report exactly this case stays silent about it.
- **Importance:** 2 — wrong indicator in a plausible setup; no live view, but no data is lost.
- **Action:** fix
- **Solutions:**
  - **F1.1** In `Manager.Task.settleSpecs()`, mark every component of every device as not updating when no device task will deliver DAQ chunks. The reason would read e.g. "no buffered DAQ channels in this task".
  - **F1.2** If the fix should stay in the camera: report `frames` as `SettleSpec(inf, ...)` when no task in `self.parentTask().tasks` is a DAQ task with chunked input channels.

### F2. A failure in the DAQ half of `getResult()` skips the camera stop/restart

- **Where:** acq4/devices/Camera/Camera.py:765–791 (raise at 767; restart skipped at 786–790)
- **Scope:** in-diff (the restart block is unchanged, but this change adds new ways for line 767 to raise)
- **Problem:** `CameraTask.getResult()` calls `DAQGenericTask.getResult(self)` first. With this change, that call raises `RuntimeError` in new cases (`ResultAccumulator._fail`):
  - a chunk listener holds the lock for more than 2 s;
  - layout, dtype or settled values differ from the final data.

  When it raises, the rest of `getResult()` never runs: `self._future.stop()` and the `_dev_needs_restart / _dev_was_running` block (786–790) are both skipped.
  - A camera the task started stays running.
  - A camera that `stop()` halted with `stopCamera()` for a restart is never restarted, so the live view stays frozen after the failed run.

  `Manager.Task.stop()` logs the error, then calls `storeResult()`, which calls `getResult()` again. That call can raise again, uncaught.
- **Importance:** 2 — rare path, but it leaves the device in the wrong state after the very failures this PR makes loud.
- **Action:** fix
- **Solutions:**
  - **F2.1** Wrap the result-building part of `getResult()` in `try/finally`, so the future stop and the camera stop/restart always run once. Keep `_dev_needs_restart = False` inside the `finally` so the restore runs only once.

### F3. When final frames do not extend the partial, `getResult()` swaps in a new object with only a warning

- **Where:** acq4/devices/Camera/Camera.py:774–785 (warning at 778)
- **Scope:** in-diff
- **Problem:** The PR's contract says the partial result *is* the final result, and that a disagreement makes `getResult()` "log and raise instead of returning a different object". `ResultAccumulator` follows this. The camera does not: it logs a warning, abandons the partial object and returns a new `CameraTaskResult`. Anything that kept the partial object then holds one that never becomes `isComplete()`. Its published settled frames also differ from what gets stored, which breaks "a published settled value is the stored value". With the real `FrameAcquisitionFuture` this path cannot happen, since its frame list only grows by appending. If it ever does fire, it means a broken invariant that the DAQ side would treat as an error. `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` locks in this fallback.
- **Importance:** 2 — unreachable today, but it breaks the stated contract quietly.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Log at error level and raise, as `ResultAccumulator._fail` does, and update the test.
  - **F3.2** If keeping the frames matters more than the contract, keep the fallback but log at error level and state the exception in the PR's "Loud failures" section.

### F4. The SettleSpec for precisely timed frames understates their lag by at least the exposure time

- **Where:** acq4/devices/Camera/Camera.py:823–826, 839–849
- **Scope:** in-diff
- **Problem:** With precise timing, frame *i* settles only once the falling edge of exposure pulse *i* has settled (`completePulses()`) and the frame has arrived. Its time is its rising edge. So it settles at least one exposure length plus readout after its own time. The declared delay is just the exposure channel's DAQ delay, which is 0 without downsampling. `partialUpdateReport` shows `updateInterval + delay` as "expected lag". Example: 200 ms exposures at 50 ms updates are reported as ~50 ms lag; the real lag is ≥250 ms.
- **Importance:** 2 — wrong number in an informational report; worst for long fluorescence exposures.
- **Action:** fix
- **Solutions:**
  - **F4.1** Add the commanded or current camera exposure time to `exposure.delay` (e.g. `self.camCmd['params'].get('exposure')`, falling back to `self.dev.getParam('exposure')` when configuring).

### F5. Early precise partials make `frameTimes()` emit RuntimeWarnings, and the camera tests mute them

- **Where:** acq4/devices/Camera/Camera.py:1052–1055, 1074–1077
- **Scope:** in-diff (re-indented hunk)
- **Problem:** A final result rarely has only one exposure pulse. A precise partial passes through that state routinely: its first settled frame often arrives before the second rising edge has settled. In that state, `frameTimes()` on the partial computes `expLen` as the mean of an empty slice. It also computes `framePeriod` as `0/0`. I reproduced this with the test fakes: settle 150 samples of the test trace, then call `partialResult().frameTimes()`. The result:

  ```
  RuntimeWarning Mean of empty slice (Camera.py:1055)
  RuntimeWarning invalid value encountered in scalar divide (numpy _methods.py:138)
  RuntimeWarning invalid value encountered in scalar divide (Camera.py:1077)
  ```

  The returned times are correct. But any partial consumer that calls `frameTimes()`/`asMetaArray()`, such as an analysis module's `newPartialFrame`, gets warnings on every such update. `txLen` and `expLen` are never used. The module's autouse `_quietMeans` fixture ignores *all* RuntimeWarnings, which would also hide new ones.
- **Importance:** 2 — noisy rather than wrong, and the fix is easy.
- **Action:** fix
- **Solutions:**
  - **F5.1** Delete the unused `txLen`/`expLen` lines. Only compute `framePeriod` when it is needed (`len(times) > len(onTimes)`). Then narrow the test fixture to the warnings that remain.

### F6. `_ExposureEdges` docstring claims `frameTimes()`' off-edge rule, but that rule is different

- **Where:** acq4/devices/Camera/Camera.py:866–871 vs 1048
- **Scope:** in-diff
- **Problem:** The docstring says it uses `frameTimes()`' edge rule, "an off-edge, less by more than 0.5". `frameTimes()` actually builds `offTimes` from `exd < 0.5`, which matches every sample that is not rising. Behaviour is still correct: only the on-edges determine frame times, and those match. The claim of parity, though, is false. A reader who trusts it could "align" one rule to the other.
- **Importance:** 2 — wrong comment; trivial fix.
- **Action:** fix
- **Solutions:**
  - **F6.1** Reword: on-edges match `frameTimes()`; off-edges here are true falling edges (`< -0.5`), used only to tell when a pulse is complete. (`frameTimes()`' own `offTimes` feed only unused values.)
