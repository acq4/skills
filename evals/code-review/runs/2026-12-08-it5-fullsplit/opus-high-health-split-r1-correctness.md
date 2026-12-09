# Correctness review: acq4/devices/Camera/Camera.py

Range: mini-rig 175c16bf..claude/partial-task-results 8fe76c61, scoped to `acq4/devices/Camera/Camera.py`.

I traced `CameraTask.partialResult()` and `getResult()` through `FrameAcquisitionFuture` (peekAtResult/stopWhen/_resolveOnStop), `DAQGenericTask` → `ResultAccumulator` (in-place `TaskResultArray`, zero-filled beyond settlement, Time axis built the same way as the final info), `NiDAQ` accumulator `outputRate` vs `finalize()` rate, `Manager.Task.emitPartialResults`, and the camera dock. The core claim holds. In precise-timing mode, frame *i* gets `onTimes[i]`. `_ExposureEdges` counts only on-edges whose samples are settled, so every frame it lets through has a final time. In camera-timestamp mode, times depend only on the frames, and the final frame list always extends the partial one, because the future only appends and `wait()` resolves with the same list. The index math in `_ExposureEdges.update` is correct for the first chunk and for later chunks, and it does not rescan samples. The locking cannot deadlock: the reader thread only ever try-locks, and `getResult` takes `_partialLock` and then `result.lock`. The tests (`test_camera_partial_results.py`, `test_camera_task_mock.py`) cover chunk straddling, pulses before frames, legacy parity of the final result, and the busy-result skip.

### F1. Camera `getResult()` quietly returns a different object when the partial is not a prefix, which breaks the PR's "loud failure" contract

- **Where:** acq4/devices/Camera/Camera.py:775–783; codified by acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** The stated intent says that when settled data disagrees with the final data, `getResult()` "logs and raises instead of returning a different object", and `ResultAccumulator._fail` does exactly that for DAQ channels. The camera does the opposite. It logs a warning, builds a new `CameraTaskResult`, and leaves the published partial object incomplete for good (`isComplete()` stays False). A consumer that kept the partial (an analysis module, or a programmatic handler that waits for `isComplete()`) never sees completion. Nothing at the API level marks the substitution, only a warning in the log. The path is hard to reach today, since the future only appends to its list. That makes it a guard against a broken invariant, and such a guard should fail the same loud way the DAQ guard does.
- **Importance:** 3. The device behaves against the documented contract, and a test enshrines that behaviour.
- **Action:** fix
- **Solutions:**
  - **F1.1** Log an error and raise `RuntimeError` here, as `ResultAccumulator._fail` does, and change the test to expect the raise.
  - **F1.2** If substituting is deliberate for cameras, say so in the PR and in the `getResult` docstring, and mark the abandoned partial (for example, set it complete with a failure flag) so holders are not left waiting.

### F2. The new raise paths in `DAQGenericTask.getResult()` skip the camera's future stop and device-state restore

- **Where:** acq4/devices/Camera/Camera.py:766–791
- **Scope:** in-diff (the ordering itself predates the change, but this change adds raise paths in front of it)
- **Problem:** `getResult()` calls `DAQGenericTask.getResult(self)` first. That call can now raise `RuntimeError` for a layout mismatch, for settled values that differ from the final data, for a chunk listener holding the lock longer than 2 s, or for an output waveform that changed after settling. When it raises, the camera code below it never runs: `self._future.stop()` and the `_dev_needs_restart` / `_dev_was_running` restore (`dev.stop` / `dev.start`). A camera that was stopped for a triggered run stays stopped. A camera that was not running before the task stays running in task trigger mode. The next task or the live view then finds the device in the wrong state. Retrying `getResult()` (for example from `storeResult`) runs the DAQ finish again and raises again, so the restore never happens.
- **Importance:** 2. It only happens after another loud failure, but it turns one failed run into a device left misconfigured.
- **Action:** fix
- **Solutions:**
  - **F2.1** Wrap the DAQ and frame collection in `try/finally` so that `_future.stop()` and the camera-state restore always run, then re-raise.

### F3. The frames `SettleSpec` understates the lag in precise-timing mode, because frames also wait for the pulse's falling edge

- **Where:** acq4/devices/Camera/Camera.py:818–829, 901–903
- **Scope:** in-diff
- **Problem:** `settleSpecs()` reports the exposure channel's delay as the frames' lag. `_settledFrameCount` settles a frame only when its exposure pulse has a settled *off*-edge (`completePulses`). So the real lag is at least the exposure channel's delay plus one exposure duration (often 10–500 ms), on top of the frame's readout and arrival time. The TaskRunner `!` report, which exists to show expected lag, under-reports it. The off-edge condition is also stricter than `frameTimes()` needs: frame *i*'s final time is `onTimes[i]`, which is final once its on-edge samples are settled.
- **Importance:** 2. The values are still correct, but the lag shown to users is misleading, and frames arrive later than they could.
- **Action:** fix
- **Solutions:**
  - **F3.1** Count settled on-edges rather than completed pulses. This may need a test that asserts settling on the rising edge, or a short note on why the falling edge is required.
  - **F3.2** Keep the falling-edge rule, and change the frames `SettleSpec` reason (and its delay, if it is known from the camera's exposure parameter) to say that frames also wait one exposure duration.

### F4. The `_ExposureEdges` docstring misstates the off-edge rule in `frameTimes()`

- **Where:** acq4/devices/Camera/Camera.py:868–870 vs 1048
- **Scope:** in-diff
- **Problem:** The docstring says it uses "`CameraTaskResult.frameTimes()`' edge rule … an off-edge, less by more than 0.5". `frameTimes()` actually computes `offTimes` with `np.argwhere(exd < 0.5)`, which matches every sample that does not rise, not only falling edges. That is a bug that predates the change. Its only effect is on `txLen`/`expLen`, which nothing uses. The new comment claims a parity that does not exist, so a reader who trusts it could "align" one side with the other and change behaviour.
- **Importance:** 2. The comment makes a false claim about code it says it mirrors.
- **Action:** fix
- **Solutions:**
  - **F4.1** Say that only the on-edge rule (and the first-sample rule) matches `frameTimes()`, and that the off-edge test here is a true falling edge used only to decide that a pulse has finished.
