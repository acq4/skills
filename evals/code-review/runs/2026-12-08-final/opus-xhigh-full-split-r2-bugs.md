# Bugs review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Checked and found sound: the incremental exposure-edge detection matches frameTimes()' on-edge rule across chunk boundaries, including the triggerProtocol sample-0 rule. Settled frames get the same times as in the final result, because the time axis of the partial and the final DAQ result is computed the same way. The prefix and settled-count updates are monotonic. The lock ordering between partialResult() (on the reader thread) and getResult() cannot deadlock. The camera tests pass: 36 passed in the `acq4` env.

### F1. getResult() skips camera cleanup when an earlier step raises, and this change adds intentional raise paths in front of it

- **Where:** acq4/devices/Camera/Camera.py:766–790 (DAQ result at 767, `_future.wait` at 774, cleanup at 773 and 786–790)
- **Scope:** in-diff
- **Problem:** `CameraTask.getResult()` calls `DAQGenericTask.getResult()` first. With this change that call is now meant to log and raise `RuntimeError` in its "loud failure" cases: settled values or layout disagree with the final data, or the result lock is held past `_FINISH_LOCK_TIMEOUT`. A raise there, or from `self._future.wait(timeout=1)`, jumps past `self._future.stop()` and the restart block:
  - A camera that the task started (`not _dev_was_running`) keeps running after the task.
  - A running camera that had to be restarted for the task (`_dev_needs_restart`) stays stopped, so the live view freezes.
  - The indefinite `FrameAcquisitionFuture` keeps collecting frames until its stopWhen frame arrives or its 10 s timeout fails it.

  Manager catches the exception and records `None` for the device, so nothing restores the camera. The missing try/finally predates this PR. The PR makes it worse by adding new, deliberate raise paths ahead of the cleanup.
- **Importance:** 2: it needs a rare invariant violation, but it leaves device state half-restored, and the fix is small.
- **Action:** fix
- **Solutions:**
  - **F1.1** Put the result assembly (lines 767–785) in `try:` and move `self._future.stop()` and the camera stop/restart block into `finally:`, so they run on every exit path.
  - **F1.2** At minimum, catch around `DAQGenericTask.getResult()`, stop the future and restore the camera, then re-raise.

### F2. frameTimes() and asMetaArray() on an early partial result emit numpy RuntimeWarnings every run

- **Where:** acq4/devices/Camera/Camera.py:1051–1055 (`txLen`/`expLen` means), 1074–1077 (`framePeriod`), reached via 1008–1010 and 986–1002 on partial objects
- **Scope:** in-diff (the change publishes these objects while they hold one frame or a short trace)
- **Problem:** Before this change, frameTimes() only saw short traces for one-frame records. Partial results now hand every consumer a live `CameraTaskResult` at the start of each run. Calling `frameTimes()` or `asMetaArray()` on it while at most one exposure on-edge has settled produces:
  - `Mean of empty slice.` and `invalid value encountered in scalar divide` from `expLen`;
  - a `0/0` in `framePeriod` when there is exactly one frame and one on-edge.

  I ran a probe with the PR's fakes: 1 settled frame, with the trace settled to sample 105 (precise mode) and to samples 105 and 50 (normal mode). All three cases emit both warnings. The returned times are correct, because `txLen` and `expLen` are never used and the `framePeriod` loop is empty. So this is log noise, not wrong data. The PR's own test module hides it with an autouse `warnings.simplefilter('ignore', RuntimeWarning)` fixture, which would also hide real warnings. No in-repo consumer calls these on partials today (the camera dock reads only `frames()`). The documented API for analysis modules and programmatic consumers invites it.
- **Importance:** 2: harmless values, but routine warning spam for the API's stated use, and the test suite masks it.
- **Action:** fix
- **Solutions:**
  - **F2.1** Delete the unused `txLen`/`expLen` computation, or guard it on non-empty slices. Compute `framePeriod` only when `len(times) > len(onTimes)`. The final times do not change, so the legacy-oracle tests still hold.
  - **F2.2** Then remove the blanket RuntimeWarning suppression from `test_camera_partial_results.py`.

### F3. The `'frames'` SettleSpec understates frame lag and can report updates that never arrive

- **Where:** acq4/devices/Camera/Camera.py:818–829 (`settleSpecs`), 839–850 (`_settledFrameCount`), 901–903 (`completePulses`)
- **Scope:** in-diff
- **Problem:**
  - **Precise mode:** the frames delay is just the exposure channel's delay, often 0 for an undownsampled DI/AI line. A frame settles only after the falling edge of its exposure pulse has settled and the frame has arrived, so the real lag is at least the exposure time plus readout. TaskRunner shows `updateInterval + delay`. With 50 ms updates and a 500 ms exposure it reports "50 ms expected lag" while frames appear at least 550 ms late.
  - **Camera-timestamp mode:** the delay is `0.0`, but frames appear only after exposure, readout and processing.
  - **No falling edge during the run:** this happens with a rolling-shutter "any row exposing" output that stays high during continuous acquisition, or a mis-wired line. `completePulses()` stays 0 and no frame is ever published live. The spec still has a finite delay (`updates == True`), so the red `!` report does not list frames as "no updates until the task ends", and the empty live view goes unexplained.

  Final data is unaffected; this is the user-facing estimate only.
- **Importance:** 2: misleading UI estimate, and the results are correct.
- **Action:** fix
- **Solutions:**
  - **F3.1** Add the commanded exposure time (`camCmd['params'].get('exposure')`, or `dev.getParam('exposure')`) to the frames delay in both timed modes, and give the reason as "a frame settles after its exposure ends".
  - **F3.2** In the precise-mode reason, say that frames need a falling edge on the exposure line, so a stuck-high line is diagnosable from the report.

### F4. When the final frames do not extend the partial, getResult() returns a different object instead of failing loudly

- **Where:** acq4/devices/Camera/Camera.py:776–783, 949–952
- **Scope:** in-diff
- **Problem:** The PR's contract is that getResult() returns the object it published as the partial, or logs and raises. The camera instead logs a warning and returns a fresh `CameraTaskResult`. The published object is never `_setComplete()`d, so anything still holding it never sees completion. That includes the dock key, analysis modules, and code that polls `isComplete()`. The data then differs from the published object with only a log line to show for it. With the real `FrameAcquisitionFuture`, frames only append and the partial frames are a prefix copy of `peekAtResult()`, so this branch cannot run today. It would run only if the future were replaced or reordered frames.
- **Importance:** 1: unreachable with the real future, and the choice is deliberate and tested.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Raise as `ResultAccumulator._fail` does, so the camera follows the same loud-failure policy as the DAQ result.
