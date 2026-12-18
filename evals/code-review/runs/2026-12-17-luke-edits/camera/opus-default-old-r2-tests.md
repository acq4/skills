# Tests lens: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Tests read: `acq4/devices/Camera/tests/test_camera_partial_results.py`, `camera_fakes.py`, `legacy_camera_result.py`, `test_camera_task_mock.py`, `test_camera_task_gui.py`. I checked that the frozen oracle `LegacyCameraTaskResult` matches the base `CameraTaskResult` exactly; only the type annotations differ.

Already well covered, so no finding: the partial is the object `getResult()` returns, and the result is complete with `settlement()=={'frames': n}`. Incremental `_ExposureEdges` matches a from-scratch count under random chunking, and samples already scanned are never read again. Frames that arrive before their pulse are held back, and frames that arrive late settle when they arrive. Camera-timestamp mode, no-DAQ mode and fixed-frame-count mode are tested, as is `settleSpecs()`. The final result equals the legacy result with or without the partial caches filled, in two orders of accessor calls. A busy `result.lock` skips the update without losing it. In PRECISE mode, partial frame times equal the prefix of the final frame times. `validFrames` is checked in `info()` and in the MetaArray info.

### F1. Precise-timing settlement never runs end to end; only the SyntheticDaq exercises it

- **Where:** acq4/devices/Camera/Camera.py:793–850; acq4/devices/Camera/tests/test_camera_task_mock.py:67–93
- **Scope:** in-diff
- **Problem:** Every test that settles frames from the exposure channel uses `SyntheticDaq`. That fake builds the exposure settlement key, the row layout, the dtype and an always-allocated DAQ result to fit what `_settledFrameCount` expects. The one integration test that goes through the real Manager.Task, NiDAQ mock and `ResultAccumulator` runs `TriggerStart`, but its own comment says the mock's exposure trace is generated once at the first chunk. That trace holds no pulses, so `_preciseTimingApplies()` is true, no frame ever settles mid-run, and the test only asserts `prev <= len(finalFrames)`. In the final result, `frameTimes()` also finds no pulses, so the precise path is not exercised there either. Several things could break with no test failing:
  - `_settledFrameCount` could always return 0 on a real run, so the camera dock never shows a frame for triggered acquisitions.
  - The DAQ partial could be `None` at the first call and appear later (the real `ResultAccumulator` returns `None` until it allocates), and the swap of `daqResult` in `_updatePartial` could go wrong.
  - A DI exposure row stored with the merged dtype could detect edges differently.

  The stated intent says the camera was not tested on hardware, so this mock path is the only end-to-end evidence for the "frames settle only once the exposure data has settled" claim.
- **Importance:** 3 — a headline camera behavior has no end-to-end test, and there is no hardware check to fall back on.
- **Action:** fix
- **Solutions:**
  - **F1.1** For the mock test, generate exposure pulses that exist from the first chunk. One way is to have `makeExpWave` lay out the expected pulses as its fixed-frame-count branch already does. Another is to use `triggerProtocol` with a synthetic pulse train. Then assert that some frames settle mid-run (`prev > 0`) and that each snapshot's `frameTimes()` equals the start of the final `frameTimes()`.
  - **F1.2** If changing the mock is too much, add a unit test where the DAQ part returns `None` for the first partials and a result later, in PRECISE mode. Run it through a real `ResultAccumulator`/`DaqChannelAccumulator` (from `daq_task_fakes`) rather than `SyntheticDaq`.

### F2. Partial and final timing are compared only in PRECISE mode, and never through `asMetaArray()`

- **Where:** acq4/devices/Camera/Camera.py:839–850, 1012–1088; acq4/devices/Camera/tests/test_camera_partial_results.py:276–293
- **Scope:** in-diff
- **Problem:** "Settled means final" for cameras rests on two separate pieces of code agreeing. `_ExposureEdges` (plus `_preciseTimingApplies`) decides which frames are settled, and `_computeFrameTimes()` assigns their times by its own edge rule. The test adds a third copy of the rule (`completePulses`), and `_ExposureEdges` is checked against that copy. Comparing the real outputs is left to `test_partial_frame_times_are_final_times`, which covers only PRECISE mode with one clean 0/1 trace. Several cases are never compared:
  - `triggerProtocol` mode, which has its own branch where sample 0 counts as an on-edge in both places.
  - Normal mode.
  - The time axis and the `preciseTiming`/`validFrames` info of a partial's `asMetaArray()`, which is what the dock and analysis modules actually use. `test_final_matches_legacy(usePartialCaches=True)` only checks shapes and counts on the partial.

  If the edge rule in `frameTimes()` changes (threshold, the triggerProtocol special case), partials could publish frame times that differ from the stored ones while every test still passes.
- **Importance:** 3 — this equivalence is the camera half of the PR's core promise, and two of its three modes are not compared.
- **Action:** fix
- **Solutions:**
  - **F2.1** Parametrize `test_partial_frame_times_are_final_times` over precise, triggerProtocol and normal. In each snapshot also compare `asMetaArray().xvals('Time')` and `info()['preciseTiming']` against the start of the final result.

### F3. A test enforces the camera's warn-and-return-a-new-object fallback, which the stated intent rules out

- **Where:** acq4/devices/Camera/Camera.py:774–781; acq4/devices/Camera/tests/test_camera_partial_results.py:325–333
- **Scope:** in-diff
- **Problem:** The intent says that when settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object". The camera does the opposite: when the final frames do not extend the partial, it logs a warning and returns a new `CameraTaskResult`. `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` asserts `final is not partial`, so that divergence is now enforced. The test also reaches the state by swapping in a new `future._frames` list. The real `FrameAcquisitionFuture` only ever appends to the list that partials peek at, so the test may be covering a branch that cannot happen while making it look like supported behavior. A consumer that kept the partial object would end up holding a stale, never-completed result, which is the silent failure the intent says this PR prevents.
- **Importance:** 3 — the test enforces behavior that contradicts the stated contract, and which of the two is right is a human's call.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Make the camera follow the DAQ contract: log and raise when the frames are not a prefix, and change the test to expect the exception.
  - **F3.2** Keep the fallback, and change the PR description to say that cameras fall back to a new object with a warning.
  - **F3.3** If the branch really cannot happen, delete the check and its test. `_finish` then always completes the partial.

### F4. One test's configuration can't occur in a real task and hides a disagreement between how partials and `frameTimes()` choose precise timing

- **Where:** acq4/devices/Camera/Camera.py:831–837; acq4/devices/Camera/tests/test_camera_partial_results.py:131–144
- **Scope:** in-diff
- **Problem:** `test_camera_timestamp_mode_settles_every_arrived_frame[PRECISE, ('trigger',)]` uses a `SyntheticDaq` that has an `exposure` row while `bufferedChannels` leaves it out. In DAQGeneric the result columns are exactly the buffered channels, so this pairing never happens in a real task. The pairing does matter for correctness, though:
  - `_preciseTimingApplies()` decides from `bufferedChannels`, so the partial settles frames by camera timestamp.
  - `frameTimes()` decides from whether the result has an exposure column, so the final result would use precise exposure times.

  The partial times would therefore not be final. The test asserts only the settlement counts, so it both models an impossible state and passes over the disagreement. Nothing else checks that the two decisions agree.
- **Importance:** 2 — the test is misleading and the gap is narrow, but the fix is easy.
- **Action:** fix
- **Solutions:**
  - **F4.1** Build that case's `SyntheticDaq` without an exposure row, so the fixture matches DAQGeneric. Optionally also assert that partial `frameTimes()` equals the start of the final result.
  - **F4.2** Have `_preciseTimingApplies` decide from the same source as `frameTimes()` (an exposure column in the DAQ result), and test it that way.

### F5. No test covers the `_partialLock` contention paths

- **Where:** acq4/devices/Camera/Camera.py:798–816, 773–786
- **Scope:** in-diff
- **Problem:** `partialResult()` takes `_partialLock` without waiting and returns the current object when the lock is busy. That covers two cases: two DAQ reader threads on a multi-board task, and a partial that arrives while `getResult()` is finishing. Neither case has a test. Only `result.lock` contention is tested. Removing the lock, or making it a blocking acquire, would pass every test. Without the lock, two readers could run `_ExposureEdges.update` at the same time and corrupt `_scanned`/`_onEdges`, which miscounts settled frames.
- **Importance:** 2 — the race is real but rare, and a small test would cover it.
- **Action:** fix
- **Solutions:**
  - **F5.1** Hold `task._partialLock` from another thread. Assert that `partialResult()` returns promptly with the settlement unchanged, and that the next call updates.

### F6. After partials exist, nothing checks that the camera is stopped/restarted once

- **Where:** acq4/devices/Camera/Camera.py:764–791; acq4/devices/Camera/tests/camera_fakes.py:133–143
- **Scope:** in-diff
- **Problem:** The test for "first `getResult()`" changed from `resultObj is None` to `_resultComplete`, because `partialResult()` now creates `resultObj` early. The camera stop/restart block depends on that test. `FakeCameraDev` records `stop`/`start` calls, but every test sets `_dev_was_running=True`, `_dev_needs_restart=False`, and no test reads `calls`. If the code went back to the `resultObj is None` check, a task that had partials would skip restoring the camera state. If repeated `getResult()` calls ran the restart again, that would go unnoticed too.
- **Importance:** 2 — the code is correct now, and the test would be cheap.
- **Action:** fix
- **Solutions:**
  - **F6.1** Add a test with `_dev_needs_restart=True` that calls `partialResult()`, then `getResult()` twice, and asserts `dev.calls == ['stop', 'start']`.

### F7. The random chunk schedule never targets the triggerProtocol first-pulse edges or makes a 1-sample first chunk

- **Where:** acq4/devices/Camera/Camera.py:881–899; acq4/devices/Camera/tests/test_camera_partial_results.py:45–52
- **Scope:** in-diff
- **Problem:** `chunkSchedule` picks boundaries from the edges of `PULSES`. In triggerProtocol mode the first pulse is replaced by `(0, 30)`, so its edges (0, 1, 30, 31) are never boundaries on purpose. For seeds 0–2 the first boundaries are 6, 56 and 80. No schedule settles sample 0 alone in the first chunk, which is the case where `update()` takes its `_last is None` path with an empty `exd` and records an on-edge at sample 0 that only `startsHigh` adds. An off-by-one in the `base` offset of the first chunk compared with later chunks, or in the `startsHigh` handling at a 1-sample chunk, could go unnoticed.
- **Importance:** 2 — a cheap edge case in incremental logic.
- **Action:** fix
- **Solutions:**
  - **F7.1** Pass the mode's own `pulses` to `chunkSchedule`, and always include boundaries 1 and 2 in the schedule.
