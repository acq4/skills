# Tests-lens review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

What I checked: the Camera.py diff, plus the tests that cover it: `acq4/devices/Camera/tests/test_camera_partial_results.py`, `test_camera_task_mock.py`, `camera_fakes.py`, `legacy_camera_result.py`, the MockCamera exposure generator and the mock NI-DAQ driver.

Test run: `test_camera_partial_results.py` gave 36 passed (acq4 env, gentletask on PYTHONPATH, QT_QPA_PLATFORM=offscreen, with bytecode and cache writes turned off). `test_camera_task_mock.py` did not run here. The process aborts at Qt start-up with "Cannot mix incompatible Qt library (5.15.18) with this library (5.15.15)". That is an environment problem, not a problem in the code, so what I say about the mock test comes from reading it.

Overall the unit coverage is strong. The chunking schedules hit 1-sample chunks and chunk boundaries that land exactly on edges. There is a test that rewrites already-examined samples to show they are never rescanned, a frozen-oracle comparison against the legacy result in both accessor orders, and tests for the lock-busy skip, fixed frame count, no-DAQ and no-future cases. The gaps sit where the unit fakes stop matching production, and in one place where a test asserts the opposite of the stated contract.

### F1. No test shows precise-timing frames settling through the real DAQ path, and the mock TriggerStart test passes with zero settled frames

- **Where:** acq4/devices/Camera/tests/test_camera_task_mock.py:66–92 (comment at :67, the `prev > 0` check only for Normal at :86); acq4/devices/MockCamera/mock_camera.py:597–616; acq4/drivers/nidaq/mock.py:260–266; acq4/devices/Camera/Camera.py:839–850
- **Scope:** outside-diff (the mock test is in the PR, the mock generator is not); it tests in-diff code
- **Problem:** The PR's main camera claim is that frames settle once the DAQ exposure data that times them has settled. Only `SyntheticDaq` exercises this, and that fake hard-codes three things: the settlement key `'exposure'`, an exposure row next to `'trigger'`, and a clean 0/1 float trace. The only test that goes through the real `ResultAccumulator`, `SuperTask` chunks and a DI exposure line is the mock test. Its own comment says the mock exposure trace is generated once at the first chunk (`makeExpWave` calls `peekAtResult()` when the record is first produced), so TriggerStart partials see no pulses. The test then asserts nothing about settled counts in that mode. Things that could break unnoticed:
  - `_settledFrameCount` reads `daqResult.settlement().get("exposure", 0)`. If that key and the accumulator's column name ever differ, it silently returns 0.
  - The exposure row index or DI dtype handling in `_ExposureEdges` could be wrong.
  - Any regression that stops precise-mode frames from settling would leave every test green.
  The PR already lists "Camera on real hardware" as not verified, so this mock path is the only end-to-end evidence the feature has.
- **Importance:** 3 — the feature's main camera behaviour has no end-to-end test that fails when it stops working.
- **Action:** fix
- **Solutions:**
  - **F1.1** In the integration test, give the exposure channel a scripted `mockFunc` (fixed pulse train in the TriggerStart case) and assert `prev > 0` and `prev < len(finalFrames)` mid-run for TriggerStart.
  - **F1.2** Have the handler also snapshot `res.frameTimes()[0].copy()`, then check each snapshot against the matching prefix of `final.frameTimes()[0]`. Today it snapshots only `frames()`, so "settled times are final" is never compared end to end.

### F2. The test for "camera triggered and frames not pulse-timed" encodes a state where settled frame times later change

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py:133–146; acq4/devices/Camera/tests/camera_fakes.py:77–90 (`SyntheticDaq` always stacks an `exposure` row), :145–153 (`makeTask(buffered=...)`); acq4/devices/Camera/Camera.py:831–837 vs :1030–1033
- **Scope:** outside-diff (test fixture added by the PR)
- **Problem:** The `(PRECISE, ('trigger',))` case is labelled "triggered but exposure not recorded". The fixture removes `exposure` only from `bufferedChannels`, so `daqResult` still has an exposure column full of pulses.
  - `_preciseTimingApplies()` checks `bufferedChannels`, so every arrived frame settles with camera timestamps.
  - The final `frameTimes()` checks `daqResult.hasColumn("Channel", "exposure")`, so it overwrites those times with exposure on-times.
  The test passes while asserting that frames are settled whose times then change, which breaks "settled means final". In production `bufferedChannels` and the result columns coincide, so the fixture models a state that cannot happen. The real "exposure not recorded" case (no exposure row) is never tested. The test also cannot catch a future divergence between the two conditions (`bufferedChannels` vs `hasColumn`) that decide whether timing is precise.
- **Importance:** 3 — the test certifies a partial-vs-final mismatch and misses the real case it names.
- **Action:** fix
- **Solutions:**
  - **F2.1** Build a `SyntheticDaq` variant with only a `trigger` row for this case, and assert that the partial `frameTimes()` equal the prefix of the final `frameTimes()`.
  - **F2.2** Optionally add a guard test that `_preciseTimingApplies()` agrees with whether the final `frameTimes()` returns `precise=True` across NORMAL / PRECISE / TRIGGER_PROTOCOL × exposure recorded or not.

### F3. A test locks in warn-and-return-a-new-object, while the stated contract says getResult() raises

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py:310–318; acq4/devices/Camera/Camera.py:775–784
- **Scope:** in-diff
- **Problem:** The PR says that when settled values disagree with the final data, "`getResult()` logs and raises instead of returning a different object." When the final frames do not extend the partial, `CameraTask.getResult()` logs a warning and returns a new `CameraTaskResult`. `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` asserts exactly that. Consumers holding the partial object (TaskRunner docks, `AnalysisModule.newPartialFrame`) silently keep a stale object. If the stated contract is the intended one, this test guards the wrong behaviour and would fail a correct fix. If the camera exception is intended, the PR text is wrong for cameras. No test checks that settled frame times agree with the final ones at `getResult()` time either. Frame identity is the only runtime check.
- **Importance:** 3 — the test and the stated behaviour contradict each other, and someone needs to decide which one is right.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** If raising is intended: make `getResult()` raise on a non-prefix and change the test to `pytest.raises` plus a check that the log line is there.
  - **F3.2** If warn-and-replace is intended for cameras: state the camera exception in the PR and the `getResult()` docstring, and keep the test.

### F4. Partial-vs-final frame times are compared in only one configuration

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py:259–276
- **Scope:** outside-diff (test added by the PR)
- **Problem:** `test_partial_frame_times_are_final_times` is the only test that compares a partial's `frameTimes()` with the final ones. It runs PRECISE mode only, with every frame present before the first partial. Three cases go uncompared:
  - triggerProtocol mode, where frame 0's time comes from the `timeVals[0]` prepend when the trace starts high (`_ExposureEdges` handles this with `startsHigh`);
  - frames that arrive after their pulses have settled;
  - the time axis of the partial `asMetaArray()`.
  `test_final_matches_legacy(usePartialCaches=True)` fills the partial caches but checks only shapes, not values. A change to the start-high rule in either `_ExposureEdges` or `frameTimes()` could make the published frame-0 time differ from the stored one, and no test would fail.
- **Importance:** 2 — a cheap extension of an existing test closes it.
- **Action:** fix
- **Solutions:**
  - **F4.1** Parametrize the test over `precise`/`triggerProtocol` and over upfront vs staggered frame arrival. Also compare `asMetaArray().xvals('Time')` with the final prefix.

### F5. The edge-rule oracle and the `_ExposureEdges` docstring misdescribe frameTimes()

- **Where:** acq4/devices/Camera/Camera.py:865–871; acq4/devices/Camera/Camera.py:1048; acq4/devices/Camera/tests/test_camera_partial_results.py:31–43
- **Scope:** in-diff
- **Problem:** The `_ExposureEdges` docstring says it uses `frameTimes()`' edge rule, with an off-edge being a drop of more than 0.5. `frameTimes()` actually takes off-times from `exd < 0.5`, which matches every sample that is not rising. The test oracle `completePulses` repeats the implementation's `< -0.5` rule and describes itself as "Pulses ... that frameTimes() would see as complete". The test therefore checks the implementation against a copy of itself, not against `frameTimes()`. This happens to be harmless: off-times only feed `txLen`/`expLen`, which the final times never use, and settlement only needs on-edges in the settled prefix. But a reader who trusts the docstring will believe the two rules are shared and tested.
- **Importance:** 2 — a false claim in a comment and in a test docstring, easy to correct.
- **Action:** fix
- **Solutions:**
  - **F5.1** Change both docstrings to say that completion means a falling edge (a drop of more than 0.5) after the on-edge, and that `frameTimes()` uses only the on-edges, by the same rule.
