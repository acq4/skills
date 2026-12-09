# Correctness review: acq4/devices/Camera/Camera.py (175c16bf..8fe76c61)

**What I checked and found sound:**

- **Frame times.** The settled-frame rule never publishes a frame time that later changes. A frame settles only when `min(arrived, completePulses) > i`, and frame `i`'s time comes only from `onTimes[i]`. The zero-filled unsettled tail of the DAQ result cannot add an earlier rising edge. The partial and final Time axes are built identically (same rate and numPts arithmetic in the NiDAQ accumulator and in `_resultInfo`).
- **Randomized probe** (scratch script, not committed): 3000 random pulse trains, covering both modes, start-high and end-high traces, 1-sample pulses, amplitude 1 or 8, random chunking and random frame arrival. In 39,741 settled partial snapshots, `frameTimes()` and `precise` always equalled the final values.
- **Frame identity.** `peekAtResult()` and `wait()` share Frame objects from an append-only list, so `_isPrefixOf` holds in normal runs.
- **Locks.** There is no lock-order inversion between `_partialLock`, `ResultAccumulator._lock` and `CameraTaskResult.lock`. The reader thread only uses non-blocking acquires, and `Manager.Task.stop()` stops every device (joining the reader) before any `getResult()`.
- **Tests.** The existing camera tests pass: `test_camera_partial_results.py` and `test_camera_task_mock.py`, 40 passed.
- **Performance.** Each partial costs one list copy of the arrived frames plus an incremental edge scan of only the newly settled samples. That is negligible at realistic sizes (thousands of frames, 20 Hz updates).

### F1. Precise-timing camera partials are never tested end to end; the integration test passes with zero settled frames

- **Where:** acq4/devices/Camera/tests/test_camera_task_mock.py:65–90; acq4/devices/Camera/Camera.py:839–850
- **Scope:** in-diff
- **Problem:** The exposure-gated path (`_settledFrameCount`, `_ExposureEdges`) is the camera's main new behaviour, and only the `SyntheticDaq` fakes test it. The one test that goes through a real `Manager.Task`, the NiDAQ mock driver and `ResultAccumulator` does run `TriggerStart`. But `MockCameraTask.makeExpWave` builds the exposure trace once, at the first chunk, as the test's own comment admits.
  - I instrumented that test: over 8 TriggerStart partials, 6 frames arrived and 0 settled.
  - Its assertions (`len(frames) == settled >= prev`, prefix identity, final equals legacy) would pass even if `_settledFrameCount` always returned 0.
  - So a break in how the camera reads the real DAQ result would go unnoticed: the row lookup, the `'exposure'` settlement key, the DI dtype after `mapFromDaq`, or listener-before-emit ordering.
  - The PR also lists camera and DI chunked reads as untested on hardware, so nothing outside the fakes exercises this path.
- **Importance:** 3 — this is the headline camera behaviour of the PR, and the only evidence for it is fake-level.
- **Action:** fix
- **Solutions:**
  - **F1.1** In the mock integration test, give the exposure channel a fixed pulse train with early pulses (for example a `mockFunc` that returns a precomputed trace). Then assert that some partial has `settlement()['frames'] > 0`, and that its `frameTimes()` on the settled prefix equal the final ones.

### F2. A failure in the DAQ half of `getResult()` skips the camera's cleanup

- **Where:** acq4/devices/Camera/Camera.py:766–790
- **Scope:** in-diff. The function was rewritten; the unguarded shape was already there.
- **Problem:** `DAQGenericTask.getResult(self)` runs first, with no guard.
  - It can now raise on purpose: `ResultAccumulator._finish` raises `RuntimeError` on a settled-value mismatch, a layout or dtype mismatch, or a 2 s lock timeout. Earlier failures (for example `getData`) can raise too.
  - When it raises, `self._future.stop()` never runs, and the restart block at 786–790 is skipped.
  - A camera that was live before a restart-requiring task (TriggerStart, triggerProtocol) is left stopped; `stop()` already called `stopCamera()`. A camera that the task started keeps running.
  - `Manager.Task.stop()` just logs the error and sets the result to None, so nothing restores the device.
- **Importance:** 2 — this only happens on paths that should never be taken, but when it does the user's camera is left in the wrong state, and the fix is easy.
- **Action:** fix
- **Solutions:**
  - **F2.1** Run the future stop and the stop/restart block in a `finally`, so they happen whether or not the result can be completed.

### F3. `getResult()` silently returns a different object when the final frames do not extend the partial

- **Where:** acq4/devices/Camera/Camera.py:777–779; acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** The PR's contract says getResult "logs and raises instead of returning a different object", and `ResultAccumulator._fail` does exactly that in the matching DAQ case. Here the code logs a warning and builds a new `CameraTaskResult`.
  - Any consumer that kept the partial object (docks, analysis modules, programmatic handlers) holds an object whose `isComplete()` stays False forever, and whose frames differ from what `storeResult()` saves.
  - As far as I can tell this is unreachable today: `FrameAcquisitionFuture._frames` is append-only, and `wait()` returns that same list. Fixed-count futures never publish frames.
  - The test pins the soft behaviour.
- **Importance:** 2 — a contract inconsistency on a path that looks unreachable.
- **Action:** ask_human. Raising matches the contract but drops the camera's final data for that run (Manager stores None).
- **Solutions:**
  - **F3.1** Log at error level and raise `RuntimeError`, as `ResultAccumulator._fail` does, and change the test to expect the raise.
  - **F3.2** Keep returning the new object, but log at error level and state the deviation in the contract docs.

### F4. The frames SettleSpec understates the lag in exposure-timed mode

- **Where:** acq4/devices/Camera/Camera.py:823–826, 901–903
- **Scope:** in-diff
- **Problem:** A frame settles only after two things happen. Its pulse's falling edge must have settled (`completePulses` counts on-edges before the latest off-edge), and the frame itself must have arrived from the camera.
  - The spec gives only the exposure channel's own delay, which is 0 s for an undownsampled DI line. TaskRunner's live-update report therefore shows the expected lag as just `updateInterval`.
  - Example: 100 ms exposures with 50 ms updates. The report says 50 ms. A frame actually trails its own timestamp by 100–150 ms, plus readout and transfer.
- **Importance:** 2 — it only affects what is displayed, but it is the number the live-update report exists to show.
- **Action:** fix
- **Solutions:**
  - **F4.1** Add the commanded exposure time to the delay when `camCmd['params']` gives one. Otherwise, say in the reason that frames also wait for the end of their exposure and for the frame transfer.

### F5. Early partials make `frameTimes()` / `asMetaArray()` emit RuntimeWarnings, and the tests hide every RuntimeWarning

- **Where:** acq4/devices/Camera/Camera.py:1052, 1055, 1077; acq4/devices/Camera/tests/test_camera_partial_results.py:23–28; acq4/devices/Camera/tests/test_camera_task_mock.py:44–48
- **Scope:** in-diff. The trigger is new; the arithmetic was already there.
- **Problem:** With one settled frame, which is the usual first partial in exposure-timed mode, `frameTimes()` takes the mean of an empty slice (`expLen`) and computes `framePeriod` as 0/0.
  - I reproduced it: with 1 settled frame, I got `Mean of empty slice` (line 1055) and `invalid value encountered in scalar divide`, twice (numpy's mean, and line 1077). The returned times were still correct.
  - Before this change, only one-frame final results reached that code. Now any consumer that reads a partial does.
  - Both camera test modules silence RuntimeWarning for the whole module with autouse fixtures, so any new RuntimeWarning from the code under test would also be hidden.
  - `txLen` and `expLen` are computed and never used.
- **Importance:** 2 — noisy rather than wrong, and the blanket filter weakens the tests.
- **Action:** fix
- **Solutions:**
  - **F5.1** Guard the `txLen`/`expLen` means on non-empty slices and the `len(times) == 1` case of `framePeriod`. Then remove the blanket filters, or narrow them to the specific message.

### F6. The frames SettleSpec says frames will update when nothing drives partials

- **Where:** acq4/devices/Camera/Camera.py:818–829
- **Scope:** in-diff
- **Problem:** Camera partials come only from a DAQ reader thread.
  - Some tasks have no buffered DAQ channels at all: a camera-only protocol, or a camera that records no DAQ channels with no other DAQ device in the task. In those tasks no partial is ever emitted.
  - Even so, `settleSpecs()` reports frames at 0 s lag ("camera timestamps").
  - `partialUpdateReport` shows the `!` only when some component will not update. So the user sees no live image and no explanation.
  - The `partialResult()` docstring states this limitation; `settleSpecs()` does not reflect it.
- **Importance:** 2 — a misleading status in an uncommon setup; the fix sits across modules.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Mark every component as not updating (`SettleSpec(math.inf, ...)`) when no device task in the parent Task has buffered DAQ channels. The best place for this is `Manager.Task.settleSpecs()`, which can see every device task.

### F7. The `_ExposureEdges` docstring misstates frameTimes()' off-edge rule

- **Where:** acq4/devices/Camera/Camera.py:868–870 (compare 1048)
- **Scope:** in-diff
- **Problem:** The docstring says the class "Uses CameraTaskResult.frameTimes()' edge rule … (an off-edge, less by more than 0.5)". In fact `frameTimes()` selects `exd < 0.5`, which is every sample that is not a rising edge.
  - This is harmless today: frameTimes' `offTimes` only feed the unused `txLen`/`expLen`, and only on-edges set frame times.
  - But the docstring claims an equivalence that does not hold. A reader who trusts it and "aligns" one side to the other, or who starts using `txLen`, would be misled.
- **Importance:** 2 — a false claim in a comment; the fix is one line.
- **Action:** fix
- **Solutions:**
  - **F7.1** Say that the on-edge rule matches `frameTimes()`, and that off-edges here are true falling edges, used only to decide that a pulse is complete.
