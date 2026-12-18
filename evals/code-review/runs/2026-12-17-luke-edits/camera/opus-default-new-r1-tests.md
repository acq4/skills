# Tests review: acq4/devices/Camera/Camera.py (mini-rig..claude/partial-task-results)

Lens: would the tests catch this change breaking?

Tests read: `acq4/devices/Camera/tests/test_camera_partial_results.py`, `camera_fakes.py`, `legacy_camera_result.py`, `test_camera_task_mock.py` (plus `test_camera_task_gui.py` for context), and the DAQ side they lean on (`resultAccumulator.py`, `drivers/nidaq/mock.py`, `MockCameraTask.makeExpWave`).

Overall the unit coverage of Camera.py is strong:
- Settled count against a from-scratch pulse count over random chunk schedules, including chunk boundaries on edges.
- A pulse that straddles a chunk boundary.
- A "never rescans" check that writes garbage into samples already scanned.
- Frames that arrive late, camera-timestamp mode, no DAQ, no acquisition yet, fixed frame count, and settleSpecs.
- Final results compared with a frozen legacy oracle, with accessors called in two orders and with and without filling the partial's caches.
- A busy `result.lock`, and `validFrames`.

The gaps are in the end-to-end exposure path, in which result values are compared, and in one test that locks in behaviour the stated intent rules out.

### F1. Precise-timing settlement never yields a nonzero count outside the synthetic DAQ fake

- **Where:** acq4/devices/Camera/Camera.py:839–850 (`_settledFrameCount`), 825–837 (`_preciseTimingApplies`); acq4/devices/Camera/tests/test_camera_task_mock.py:66–92; acq4/devices/Camera/tests/camera_fakes.py (`SyntheticDaq`)
- **Scope:** in-diff
- **Problem:** Every test that sees precise-timing frames settle uses `SyntheticDaq`. That is a hand-built `TaskResultArray`: a float 0/1 exposure row, filled in place, with settlement keyed `'exposure'`. Only `test_camera_task_mock.py` runs the real `ResultAccumulator` and the mock NI-DAQ driver, and there the TriggerStart case can't see a single pulse. The test's own comment says the mock's exposure trace is fixed at the first chunk (`_fullRecord()` runs `makeExpWave` once, from the frames peeked at that moment). So the test only asserts `prev <= len(finalFrames)`, which is true even when nothing ever settles. Several things are therefore checked against the fake only: that the real DAQ partial keys its settlement by the channel name, that it returns the same filled-in-place object on every call (the `_ExposureEdges` row and scan offset are cached against it), and that real DI data (uint32 in the mock) passes the `astype(np.int32)` edge rule. A regression in any of them would leave every triggered camera's frames held back until the final result. Partials would still look valid, all tests would pass, and only the TaskRunner dock would show it, by never updating. The PR says Camera was not run on hardware, so this mock is the only integration check of the feature's main camera claim.
- **Importance:** 3 — the headline camera behaviour ("frames settle once the exposure data explaining them has settled") has no integration test that can fail.
- **Action:** fix
- **Solutions:**
  - **F1.1** In the TriggerStart mock test, give the exposure channel a deterministic pulse train that doesn't depend on frames. For example, monkeypatch `MockCameraTask.makeExpWave` or set `lowLevelConf['mockFunc']` to a fixed train of pulses. Then assert that frames settle mid-run (`prev > 0`), that each snapshot's settled count is `min(arrived, complete pulses in the settled prefix)`, and that it ends at the final count.
  - **F1.2** Alternatively, add a unit test that drives `CameraTask.partialResult()` through a real `ResultAccumulator` fed by a fake DAQ task, as `daq_task_fakes` does for DAQGeneric, with a DI exposure channel. This replaces `SyntheticDaq` for at least one precise-mode case.

### F2. The mismatch test locks in "warn and return a new object", which the stated contract forbids

- **Where:** acq4/devices/Camera/Camera.py:775–785; acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** The stated intent says that if settled values, layout or dtype disagree with the final data, "`getResult()` logs and raises instead of returning a different object". `ResultAccumulator` does exactly that (`_fail` raises `RuntimeError`). When the final frames don't extend the published partial, `CameraTask.getResult()` instead logs a *warning* and returns a new `CameraTaskResult`. `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` asserts that behaviour (`final is not partial`, `'do not extend' in caplog.text`). As a result:
  - A consumer that kept the partial (the camera dock, an analysis module) holds an object that never becomes complete, and the test doesn't check that.
  - A caller of `getResult()` gets a different object from the one partial handlers were given, with no error.
  - A future change that makes this case raise, as the contract requires, would be reported as a regression.

  This is the implementer's decision to diverge for the camera. Neither the intent nor the code explains it.
- **Importance:** 3 — the test fixes in place behaviour that contradicts the PR's "loud failures" contract and its "the partial result *is* the final result" promise.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Make the camera match the DAQ contract: log an error and raise, and rewrite the test as `pytest.raises(RuntimeError)` with the error logged. This removes the orphaned-partial state instead of documenting it.
  - **F2.2** If a lenient camera is wanted, say so in the stated intent. Then have the test also assert what happens to the abandoned partial, for example that it stays incomplete, so consumers have a defined signal.

### F3. Published frame times are checked against the final ones only in one precise-mode schedule

- **Where:** acq4/devices/Camera/Camera.py:800–814, 1008–1090 (`frameTimes` / `_computeFrameTimes`); acq4/devices/Camera/tests/test_camera_partial_results.py:259–277; acq4/devices/Camera/tests/test_camera_task_mock.py:70–73
- **Scope:** in-diff
- **Problem:** For a camera the "settled value" is a frame's time, plus the `preciseTiming` flag. `getResult()` checks only frame identity (`_isPrefixOf`), never that published times still hold. The only test that compares partial times with final times is `test_partial_frame_times_are_final_times`, which has these limits:
  - It uses PRECISE only.
  - All frames are present from the start.
  - It uses one fixed step of 111 samples.

  Two modes are therefore never compared:
  - The triggerProtocol mode, where `frameTimes()` prepends `timeVals[0]` when sample 0 is high (and `_ExposureEdges` counts sample 0 as an on-edge).
  - Frames that arrive after their pulses.

  In `test_camera_task_mock.py` the handler records frames but not times, so no end-to-end comparison happens either. The settled count could drift one pulse ahead of the times `frameTimes()` can finalize in triggerProtocol mode, for example if the two edge rules diverge at sample 0. A dock or analysis module would then get times that change in the final result, and no test would fail.
- **Importance:** 2 — the code looks right today, but the "settled means final" claim for camera times rests on one narrow test.
- **Action:** fix
- **Solutions:**
  - **F3.1** Parametrize `test_partial_frame_times_are_final_times` over precise and triggerProtocol modes, and run it through `runPartials` with staggered frame arrivals. Have the snapshots keep `res.frameTimes()` copies and compare each against `final.frameTimes()[0][:settled]`, including the `precise` flag.
  - **F3.2** Also record `res.frameTimes()` in the mock-test handler, once F1 makes TriggerStart frames settle there, and compare against the final times.
