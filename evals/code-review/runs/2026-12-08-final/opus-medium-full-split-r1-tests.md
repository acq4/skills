# Tests lens: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Tests read: `acq4/devices/Camera/tests/test_camera_partial_results.py`, `test_camera_task_mock.py`, `camera_fakes.py`, `legacy_camera_result.py`. Overall the coverage is strong. There are frozen-oracle comparisons of the final result (two accessor call orders, with and without partial caches filled). Incremental edge detection is checked against a from-scratch count over random chunk schedules, including the case where already-scanned samples hold garbage. Also covered: the busy-lock skip, fixed-count and no-DAQ paths, settleSpecs, and the prefix-mismatch fallback. The fixed-count fake (no `peekAtResult`) matches the real `asynch(...)` future, which has no `peekAtResult` in `acq4/util`. I could not run the tests here: pytest-qt fails at configure in this environment (`module 'PyQt5' has no attribute 'QtCore'`).

### F1. No test drives precise-timing frame settlement through the real DAQ result path

- **Where:** acq4/devices/Camera/Camera.py:839–851; acq4/devices/Camera/tests/test_camera_task_mock.py:66–90
- **Scope:** in-diff
- **Problem:** `_settledFrameCount` is checked only against `SyntheticDaq`, a hand-written stand-in. The stand-in assumes three things: the settlement key is `'exposure'`, unsettled samples are 0, and exposure values are 0/1 floats. The one integration test that uses the real `DAQGenericTask` accumulator and NiDAQ mock driver is `test_partials_are_settled_prefixes_of_the_final_result[TriggerStart]`. Its comment says the mock exposure trace never shows pulses in partials, and it checks `prev > 0` only for `Normal`. So in the precise case every partial settles 0 frames, and the prefix assertions pass trivially. Several things could break unnoticed: a mismatch between the real accumulator's settlement keys or DI row layout and what `_settledFrameCount` reads, a row-index cache (`_exposureEdges`) bound to the wrong row, or frames settling too early. Any of these would only show up on hardware, and the PR says the camera was not tested on hardware.
- **Importance:** 3 — the PR's central camera claim ("frames settle only once exposure data settled") has no end-to-end check, and the test looks like it covers it.
- **Action:** fix
- **Solutions:**
  - **F1.1** Make the mock (or a test-local WaveDAQ waveform) produce exposure pulses that track the mock camera's frames across chunks. Then assert `prev > 0` for `TriggerStart`, and assert that partial `frameTimes()` equal the final ones.
  - **F1.2** If that is too costly, add an integration assertion that the real partial `daqResult` has `settlement()['exposure']` advancing and that `_settledFrameCount` reads the exposure row index. Log the missing pulse simulation as friction.

### F2. A test locks in returning a new object on prefix mismatch, but the stated intent says getResult() raises

- **Where:** acq4/devices/Camera/Camera.py:775–783; acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** The PR's "Loud failures" section says `getResult()` "logs and raises instead of returning a different object" when settled values disagree with the final data. Instead, the camera logs a warning and returns a new `CameraTaskResult`. `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` asserts that behaviour. Consumers that kept the partial object (the docks, `AnalysisModule.newPartialFrame`) would quietly keep a result that never completes. Because the test is green, nothing flags the gap between the code and the documented contract.
- **Importance:** 3 — the test pins down behaviour that contradicts the documented contract, so one of the two is wrong.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** If raising is the contract, change the code to raise and the test to `pytest.raises`, with a caplog check.
  - **F2.2** If returning a new object is intended for cameras, document the exception in the PR and in the `getResult` docstring, and keep the test.

### F3. Partial frame times are compared with final ones only in TriggerStart mode, not with triggerProtocol (startsHigh)

- **Where:** acq4/devices/Camera/Camera.py:865–903; acq4/devices/Camera/tests/test_camera_partial_results.py:31–44, 259–276
- **Scope:** in-diff
- **Problem:** `completePulses` in the test is a reimplementation of the same counting rule `_ExposureEdges` uses. So the settlement-count tests check incremental against from-scratch, not against what `frameTimes()` actually does. The only independent check, partial times equal to final times, is `test_partial_frame_times_are_final_times`. It runs only with `PRECISE` and with as many frames as pulses. Two cases are left out:
  - The startsHigh branch, where an on-edge at sample 0 counts only on the first `update()`.
  - Extra frames beyond the detected pulses, which `frameTimes()` extrapolates with `framePeriod`.

  If a frame's time were not yet final when it settled in those cases, the "published settled value is the final value" guarantee could break with no test failing.
- **Importance:** 2 — a cheap parametrization closes a gap in the only oracle that is independent of the implementation.
- **Action:** fix
- **Solutions:**
  - **F3.1** Parametrize `test_partial_frame_times_are_final_times` over `precise`/`triggerProtocol` (with the `(0, 30)` first pulse). Use `len(PULSES) + 2` frames and random chunk schedules from `chunkSchedule`.

### F4. getResult() racing an in-flight partialResult() is untested

- **Where:** acq4/devices/Camera/Camera.py:764–790, 793–815
- **Scope:** in-diff
- **Problem:** The handoff between the reader thread's non-blocking `_partialLock` acquire and `getResult()`'s blocking acquire has no concurrent test. That includes the `_resultComplete` re-check inside the lock. The busy-result test covers only `CameraTaskResult.lock`. A later change could break this handoff without any test failing: for example, `_finish` running before a pending `_updatePartial`, or a blocking acquire on the reader thread.
- **Importance:** 2 — the risk is low with the current code, but the threading invariant has no regression guard.
- **Action:** fix
- **Solutions:**
  - **F4.1** Add a test that holds `_partialLock` from another thread (or blocks inside a fake `peekAtResult`) while `getResult()` runs. Assert that `getResult()` waits, then returns a complete result, and that a later `partialResult()` returns the same completed object unchanged.
