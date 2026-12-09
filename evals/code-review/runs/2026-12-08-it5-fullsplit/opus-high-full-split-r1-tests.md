# Tests lens: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Tests read: acq4/devices/Camera/tests/{test_camera_partial_results.py, test_camera_task_mock.py, test_camera_task_gui.py, camera_fakes.py, legacy_camera_result.py}, plus DAQGeneric/resultAccumulator.py and MockCamera/mock_camera.py for what the fakes stand in for. I did not run the tests: pytest fails to start in the acq4-torch env (pytest-qt `AttributeError: module 'PyQt5' has no attribute 'QtCore'`). Everything below comes from reading the code.

The unit tests for the camera are strong overall. They compare the final result against a frozen copy of the old code under two accessor orders, with and without partial caches. They check edge detection across random chunk boundaries, including 1-sample chunks, and that already-scanned samples are never re-read. They cover the busy-lock skip, the fixed-count case, settleSpecs, and the camera-timestamp and no-DAQ modes. The gaps are in how the camera logic connects to the real DAQ and device, and in a few edge paths.

### F1. The only test of precise timing against a real DAQ cannot fail, even if no frame ever settles

- **Where:** acq4/devices/Camera/tests/test_camera_task_mock.py:63–89; acq4/devices/MockCamera/mock_camera.py:595–616; acq4/devices/Camera/Camera.py:840–850
- **Scope:** in-diff
- **Problem:** `_settledFrameCount` reads three things from the real DAQ partial result: the exposure row index, the settlement key `"exposure"` (it falls back silently to 0), and the row's dtype after `ResultAccumulator._allocate` promotes it (a DI uint8 merged with other channels). Only `SyntheticDaq` exercises this, and it hard-codes the key, the row order and float data. `test_partials_are_settled_prefixes_of_the_final_result[TriggerStart]` runs against the real accumulator. But the mock builds its exposure wave once, before any frame has arrived, so the trace is all zeros (the test's comment admits this). It then checks only `prev <= len(finalFrames)`. Suppose a real result names the column differently or orders the rows differently, or the edge scan misreads the promoted dtype. Then precise-timing cameras would show no live frames until the end of the run, and every test would still pass. The PR says camera behaviour was not checked on hardware, so this test is the only safeguard.
- **Importance:** 3 — a headline feature (live camera frames with precise timing) can break silently. The final data would still be correct.
- **Action:** fix
- **Solutions:**
  - **F1.1** Drive a test with precise timing through the real `ResultAccumulator` and a known exposure row (for example a WaveDAQ channel that carries a pulse train), and assert that `settlement()['frames']` rises above 0 before the run completes.
  - **F1.2** Make the mock's exposure wave reflect frames chunk by chunk, so the TriggerStart case can assert `prev > 0` just as the Normal case does.

### F2. No test checks the camera stop/restart that `getResult()` now gates on `_resultComplete`

- **Where:** acq4/devices/Camera/Camera.py:766, 786–791; acq4/devices/Camera/tests/camera_fakes.py:131–156
- **Scope:** in-diff
- **Problem:** The block that restores the camera after a task (`dev.stop()`, then `dev.start()` if the camera was running) used to run when `resultObj is None`. It now runs when `not self._resultComplete`, because a partial creates `resultObj` early. That change is what keeps the camera restored once a partial exists. `FakeCameraDev` records its `stop`/`start` calls, but no test asserts them. `makeTask` always sets `_dev_was_running = True`, so the `not _dev_was_running` branch never runs. If the guard went back to `resultObj is None`, or `_resultComplete` were set too early, any task with partials would leave the camera stopped (or running) when it should not be, and no test would notice.
- **Importance:** 3 — a device-state regression on the path this PR changed.
- **Action:** fix
- **Solutions:**
  - **F2.1** Parametrise a fake-task test over `_dev_was_running` and `_dev_needs_restart`, with and without a prior `partialResult()`. Assert `task.dev.calls` after `getResult()`, and assert that a second `getResult()` adds no calls.

### F3. A test locks in camera behaviour that contradicts the PR's "loud failures" contract

- **Where:** acq4/devices/Camera/Camera.py:776–783; acq4/devices/Camera/tests/test_camera_partial_results.py:298–306
- **Scope:** in-diff
- **Problem:** The PR says that when the final data disagrees with what was settled, `getResult()` "logs and raises instead of returning a different object". The DAQ accumulator does raise. The camera instead logs a warning and returns a *new* `CameraTaskResult`, and `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` asserts exactly that. Docks and analysis modules that kept the partial object then hold one that never completes and is not what was stored. The test makes this divergence look intended, without the PR saying so.
- **Importance:** 3 — either the contract or the camera is wrong, and the test hides the question.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** If cameras should follow the contract: raise as the DAQ path does, and change the test to `pytest.raises` plus a check on the log.
  - **F3.2** If the new-object fallback is intended: say so in the PR and the docstring, and add a test that a consumer can tell the stale partial was replaced.

### F4. When the DAQ result raises, camera `getResult()` exits before it stops the frame future or restores the camera, and no test covers it

- **Where:** acq4/devices/Camera/Camera.py:766–791
- **Scope:** in-diff
- **Problem:** The PR adds deliberate `RuntimeError` paths to `DAQGenericTask.getResult()`: layout or settled-value mismatch, or a chunk listener holding the lock too long. `CameraTask.getResult()` calls it first. If it raises, `self._future.stop()` never runs, `_resultComplete` stays False, and the restart block is skipped. A camera that `stop()` halted with `stopCamera()` (when `_dev_needs_restart and _dev_was_running`) is never restarted. None of the fakes can make `getResult()` raise (`SyntheticDaq.getResult()` always succeeds), so nothing checks that this failure is loud and also leaves the camera usable.
- **Importance:** 3 — the PR's new failure mode can leave the rig in a bad state, and nothing tests it.
- **Action:** fix
- **Solutions:**
  - **F4.1** Add a fake DAQ whose `getResult()` raises. Assert that the camera `getResult()` re-raises, that the future was stopped, and that `dev.calls` shows the camera restored (this probably needs a `try/finally` in `getResult`).

### F5. Partial frame times are compared with final frame times only in one mode, against an oracle that copies the code under test

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py:31–43, 236–254; acq4/devices/Camera/Camera.py:865–871, 1046–1047
- **Scope:** in-diff
- **Problem:** The property that matters is that a settled frame's time equals its final time. Only `test_partial_frame_times_are_final_times` checks it, and only in PRECISE mode, with every frame present from the start. The triggerProtocol case adds an onset at sample 0 only once sample 0 has settled (`ex[0] > 0.5`, and unsettled samples are 0). Its partial times are never compared with the final times, and neither are those of frames that arrive after their pulses. The other settlement tests compare against `completePulses()`, which re-implements `_ExposureEdges`' own rule (off-edge `exd < -0.5`), not anything in `frameTimes()`. Both claim to follow "frameTimes()' edge rule", but `frameTimes()` marks off-edges with `exd < 0.5` and never uses them to decide when a frame is complete. So those tests show the edge scan is consistent with itself, not that the times are final.
- **Importance:** 2 — the logic looks right today, but a change to `frameTimes()` or to the triggerProtocol handling could make published partial times differ from the stored times, and no test would catch it.
- **Action:** fix
- **Solutions:**
  - **F5.1** Parametrise `test_partial_frame_times_are_final_times` over precise/triggerProtocol and over frames arriving in batches (reuse `runPartials`), and correct the "frameTimes()' edge rule" wording in the oracle and class docstrings.

### F6. No test covers `partialResult()` running while `getResult()` holds `_partialLock`

- **Where:** acq4/devices/Camera/Camera.py:793–816
- **Scope:** in-diff
- **Problem:** When `_partialLock` is busy, `partialResult()` returns `self.resultObj` without blocking. That object may be `None` (no partial yet), may be in the middle of `_finish`, or may be about to be replaced (the F3 path). The existing busy test only covers the *result's* lock. If the non-blocking acquire turned blocking, a late reader chunk could deadlock against `getResult()`. If handlers can't cope with the `None`/stale cases, that breaks unnoticed too.
- **Importance:** 2 — a race at the end of a task, reachable only if a reader chunk overlaps `getResult()`.
- **Action:** fix
- **Solutions:**
  - **F6.1** Hold `task._partialLock` from another thread, call `partialResult()`, and assert that it returns quickly with the current `resultObj`, whether that is the partial or None.

### F7. Autouse fixtures silence every RuntimeWarning, including any raised by the new code

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py:23–28; acq4/devices/Camera/tests/test_camera_task_mock.py:43–47
- **Scope:** in-diff
- **Problem:** The suppression exists for the legacy `frameTimes()` mean of empty slices. It also covers `_ExposureEdges.update` and the rest of the partial path. For example, numpy 2 warns when it casts NaN or out-of-range values to int32, which would happen if unsettled samples were ever NaN instead of 0. Such warnings would never show up in test output.
- **Importance:** 2 — easy to narrow, and the project expects clean test output.
- **Action:** fix
- **Solutions:**
  - **F7.1** Filter only the empty-slice warnings (`message='Mean of empty slice'` and `'invalid value encountered in scalar divide'`), or wrap just the `frameTimes()` calls.
