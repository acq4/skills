# Tests review: claude/partial-task-results (175c16bf..84a26ece)

Lens: tests. Would the tests catch this change breaking?

## How this was checked

- I copied the worktree to a scratch directory, leaving the original untouched, and ran the in-scope and adjacent suites in the `acq4-gl` env: util partial_results and repaint_throttle, Manager Task, drivers/nidaq, Camera, DAQGeneric, NiDAQ, MultiClamp and TaskRunner tests. Result: 414 passed, 1 skipped. I ran them 3 more times with the CPU 2× oversubscribed; all passed, so no timing flakiness showed up.
- I made about 55 single-point mutations to the in-scope files and reran the relevant tests after each one. Most were caught. Every finding below comes from a mutation that **survived**, or from a path I ran directly.
- Caught (so not reported):
  - **Emitter:** settlement de-duplication; stop check before handlers; wake clear order; self-join in `PartialRun.stop`; `row()` copy; `settlement()` copy.
  - **`Manager.Task.stop` and run state:** joining the emitter inside `taskLock` in `stop()`; dropping emitter stop; per-run reset; `updateInterval <= 0`.
  - **Result buffer (`daq_result.py`):** `ResultAccumulator` dtype; refill-from-zero; lock; the unsettled-column `RuntimeError`; `validSamples`; Time axis.
  - **`SuperTask` reader:** join in `stop()`; stop check before handler; per-run raw buffers; reader-error propagation; channel count from `GetTaskNumChans`.
  - **Camera:** onset cut; boundary-sample scan; `startsHigh`; fixed-count settling; per-run reset; Normal-mode timing; `complete` flag; `validFrames`.
  - **Docks and laser:** live-curve x-range release in `remove()`; sequence clear before the live curve; Laser `partialResult`; `liveDisplayWidgets` default.
  - **`RepaintThrottle`:** budget recheck, paint charging, re-entry guard, min interval.

Overall the suite is strong. Partial and final results are compared bit for bit at the accumulator level (`test_settled_values_are_final`), the device level (`checkPartials`) and the camera level (frame times of every partial against the final). The gaps below are narrow.

### F1. The rule that `stop()` must not run under `taskLock` is tested only for direct `stop()` calls; the timeout path and `getResult()` can go back under the lock without any test failing

- **Where:** acq4/Manager.py:1215–1254 (`isDone`, now calls `self.stop(abort=True)` after leaving `taskLock`), acq4/Manager.py:1340–1342 (`getResult`, no longer takes `taskLock`); acq4/tests/test_task_partial_results.py:229–263, 362–388
- **Scope:** in-diff
- **Problem:** The change moved two calls out of `taskLock`: the timeout `stop()` in `isDone()`, and `stop()` inside `getResult()`. `stop()` joins the emitter for up to `_EMITTER_JOIN_TIMEOUT` (5 s), so calling it under `taskLock` while a handler is inside `isDone()` stalls for 5 s and logs an error. The `addPartialResultHandler` docstring explicitly allows a handler to call `isDone()` and `getResult()`.
  - I put `self.stop(abort=True)` back inside the lock on the timeout path. `test_timeout_aborts_promptly_while_a_handler_calls_isDone` passed 15 runs out of 15. The test only fails if the emitter happens to be inside `isDone()` at the moment the main thread's `isDone()` times out. Handlers run only when settlement changes, about every 10 ms, and each call takes microseconds, so that almost never happens.
  - I wrapped `getResult()` in `with self.taskLock:` again. The whole file passed. `test_handler_calling_isDone_and_getResult_does_not_stall_stop` drives the stop from a thread that calls `task.stop()`, never `getResult()`. But `getResult()` is the call TaskRunner makes (TaskRunner.py:1205), and how most callers end a task.
  - **Cost:** either regression would bring back the 5 s stall and its error log for any programmatic handler that polls `isDone()`, and CI would stay green. The timeout test's name says it covers this, which makes the gap easy to miss.
- **Importance:** 3 — the change's own deadlock fix on two of its three paths has no deterministic test, and one test looks like it covers it.
- **Action:** fix
- **Solutions:**
  - **F1.1** Make the timeout test deterministic. In the test, wrap `task._partialRun.stop` so that, before delegating, it releases the handler to call `task.isDone()` and waits (bounded, e.g. 1 s) for that call to return. Correct code is not holding `taskLock` there, so the handler returns. If a regression holds the lock, the wait times out and the test fails.
  - **F1.2** Parametrize `test_handler_calling_isDone_and_getResult_does_not_stall_stop` over the stopping call (`task.stop` / `task.getResult`), so the path TaskRunner uses is covered.

### F2. Calling `execute()` again on a Task that was never stopped orphans the previous run's emitter for good and doubles every later delivery; no test covers this

- **Where:** acq4/Manager.py:1116–1117 (`execute` → `_resetPartialResults`), acq4/Manager.py:1369–1372
- **Scope:** in-diff
- **Problem:** `_resetPartialResults()` replaces `self._partialRun` without stopping the old one. I ran this: one run of a task with `updateInterval`, `waitUntil(task.isDone)` without `stop()`/`getResult()`, then a second `execute()`.
  - After the second `execute()` there were 2 emitter threads, and each new settlement reached the handler twice.
  - After `task.stop()`, one emitter thread was still alive. Nothing can stop it any more, because nothing holds a reference to it.
  - No test re-executes without stopping first. `test_a_hung_handler_…` and `test_the_next_execute_restarts_…` both stop in between.
  - This calling pattern is unusual (TaskRunner makes a new Task per run). But nothing rejects it, and with the API open to programmatic consumers it is how a leak would show up.
- **Importance:** 2 — uncommon calling pattern; the cost is a leaked thread and duplicate deliveries, not wrong data.
- **Action:** fix
- **Solutions:**
  - **F2.1** Stop the previous `PartialRun` in `_resetPartialResults()` (`self._partialRun.stop(0)` before replacing it). Add a test: execute, wait for `isDone`, execute again, then assert there is one emitter and one delivery per settlement.
  - **F2.2** Or document that `execute()` needs a `stop()`/`getResult()` first, and assert that in `execute()`.

### F3. The live curve leaves a manual x range alone (no takeover of a user's zoom); no test covers this

- **Where:** acq4/util/live_curve.py:26–33, 48–51
- **Scope:** in-diff
- **Problem:** `LiveCurve.show()` holds the x range only if x auto-range was on, so it leaves a user's manual zoom alone. I removed the `vb.autoRangeEnabled()[0]` guard, so the curve always sets the x range and always re-enables auto-range on release. Every DAQGeneric, MultiClamp, Camera and TaskRunner test still passed. `test_live_curve_spans_the_whole_record_then_final_autoranges` only covers the auto-range-on case.
- **Importance:** 2 — a visible annoyance if it regresses (the user's zoom is reset on every run); the test is easy to add.
- **Action:** fix
- **Solutions:**
  - **F3.1** Add a dock test: set a manual x range (auto-range off), run partials and a final result, then assert the range and auto-range state are unchanged.

### F4. Per-run reset of the DAQ result buffer (`ResultAccumulator.reset`) is never tested

- **Where:** acq4/devices/daq_result.py:48–57; callers DAQGeneric.py:298 and multiclamp.py:472 (outside the paths in scope)
- **Scope:** in-diff
- **Problem:** I made `reset()` a no-op and the whole suite (414 tests) still passed. If reset broke, a re-executed DAQ device task would keep the first run's buffer and fill counts. Its second-run partials would claim full settlement at once, and `getResult()` would return the **first run's data** without any error.
  - No test re-executes a DAQ device task. The mock can't: when I re-ran a DAQGeneric task with an output channel, `NiDAQ.Task.configure` raised `IndexError` in `SuperTask.outputChannelData` (nidaq.py:213), because channels are added a second time. The camera test notes this at test_camera_task_mock.py:225.
  - Production doesn't reuse DAQ tasks today (testpulse.py:144: "Can't reuse tasks yet"), so this matters only once reuse lands. The `Device.partialResult` docstring and `ResultAccumulator` already promise per-run behaviour, though.
- **Importance:** 2 — the failure would be silent stale data, but the path can't be reached today.
- **Action:** fix
- **Solutions:**
  - **F4.1** Add a unit test with the existing `_FakeDaqTask` in test_daqgeneric_result.py: fill, `getResult()`, `reset()`, new data, `getResult()`. Assert that the second result holds the new data, does not share memory with the first, and that the first is unchanged.

### F5. After `stop()`, `PartialRun.emit` calls no further device `partialResult()`; no test pins this

- **Where:** acq4/util/partial_results.py:113–117
- **Scope:** in-diff
- **Problem:** `emit()` checks `_stopRequested` before each device as well as before each handler. Its docstring and `PartialRun.stop` promise that a stopped emitter "calls nothing more". That limits how far a late emission can overlap the next run's `configure()`.
  - I deleted the per-device check and the Manager, PartialRun, Camera and DAQGeneric tests all passed. The hung-handler test pins only the handler half.
- **Importance:** 2 — the overlap is limited by design either way, but the promise is unpinned.
- **Action:** fix
- **Solutions:**
  - **F5.1** Add a PartialRun test with two devices: the first blocks in `partialResult()` until the test calls `stop(0.01)`; then assert that the second device's `partialResult()` is never called.

### F6. The rewritten camera frame-time extrapolation with exactly one exposure edge has no test

- **Where:** acq4/devices/Camera/Camera.py:990–1003
- **Scope:** in-diff
- **Problem:** `frameTimes()` was rewritten. When frames outnumber the exposure edges, later frames are extrapolated, and with a single edge the period comes from camera timestamps (`(times[-1] - times[0]) / (len(times) - 1)`). I replaced that period with `0.0` and all 58 camera tests passed. Every camera test has 12 pulses and 14 frames, so only the multi-edge branch runs.
  - This branch is reached by a triggered or exposure-timed final result whose record caught one exposure pulse but more frames. Partials never reach it, because they cut frames to the onset count.
- **Importance:** 2 — rarely reached, and the old semantics carried over, but a rewrite of it is unchecked.
- **Action:** fix
- **Solutions:**
  - **F6.1** Add a `test_final_result`-style case with one pulse and three frames that asserts the explicit expected times.
