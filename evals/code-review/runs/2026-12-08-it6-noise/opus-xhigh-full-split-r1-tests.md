# Tests review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: tests. All 45 camera tests pass (`acq4/devices/Camera/tests`, run from a scratch copy using the `acq4` env, `QT_QPA_PLATFORM=minimal`). The frozen oracle `legacy_camera_result.py` matches the base `CameraTaskResult` exactly, apart from one trailing blank line.

I mutated a copy of Camera.py to see what the tests catch:
- **Caught:** dropping the partial cache clear; raising on a frame mismatch; reading the wrong settlement key; rescanning past the settled prefix.
- **Equivalent mutants, rightly not caught:** off-by-one shifts of `_ExposureEdges` indices.
- **Not caught** (these back the findings below): removing `self._daqResult = daqResult` from `_finish`, removing the `frameTimes()` lock, and making the `_partialLock` acquire blocking.

### F1. "Settled frames have final times" is only checked in one mode, and one test passes on a fixture that breaks it

- **Where:** acq4/devices/Camera/Camera.py:831–850, 1008–1092; acq4/devices/Camera/tests/test_camera_partial_results.py:133–146, 259–277
- **Scope:** in-diff
- **Problem:** The camera feature promises that a frame counted as settled already has its final time. `_preciseTimingApplies()` and `_ExposureEdges` re-implement decisions that `frameTimes()` makes separately, so the two can drift apart. Only `test_partial_frame_times_are_final_times` compares partial times with final times, and it covers PRECISE mode on `SyntheticDaq` only. Normal (camera timestamps), triggerProtocol (the sample-0 on-edge rule) and no-DAQ partials are never compared with the final result. The count oracle `completePulses` copies `_ExposureEdges`' own edge rule, so it is not an independent check.
  - The PRECISE + `buffered=('trigger',)` case of `test_camera_timestamp_mode_settles_every_arrived_frame` shows the gap. Its `SyntheticDaq` still has an exposure row. I ran that fixture through `getResult()`: the partial publishes 6 frames as settled with `precise=False` times `[0, 0.0107, 0.0218, …]`, but the same task's final result has `precise=True` times `[0.006, 0.021, 0.036, …]`. The test passes because it never looks at the final result.
  - Production can't reach that state today, because the DAQ result's columns are exactly `bufferedChannels`. But if someone edits `frameTimes()` (its Normal-mode branch invites a "good guess" change) without touching `_preciseTimingApplies()`, frames would be published with times that later change. Nothing compares the two paths, so no test would flag it. It would only show up as legacy-oracle failures, which someone might "fix" by updating the oracle.
  - The current code is correct. A throwaway test comparing every partial's `frameTimes()` with the final result passed in all 4 modes × 4 chunk schedules.
- **Importance:** 3 — this is the camera's core invariant, and three of its four modes have no test for it.
- **Action:** fix
- **Solutions:**
  - **F1.1** Parametrize `test_partial_frame_times_are_final_times` over precise / triggerProtocol / normal / noDaq, using `chunkSchedule` and staggered frame arrivals. Assert that every partial's `(times, precise)` equals the final `frameTimes()` prefix.
  - **F1.2** Give the "triggered but exposure not recorded" case a DAQ fake with no exposure column. Also make it call `getResult()` and assert that partial times equal final times.

### F2. The end-to-end camera test never produces an exposure pulse, so precise timing is never run through the real DAQ path

- **Where:** acq4/devices/Camera/tests/test_camera_task_mock.py:51–90; acq4/devices/Camera/Camera.py:839–850; acq4/devices/MockCamera/mock_camera.py:597–618 (unchanged)
- **Scope:** in-diff
- **Problem:** `MockCameraTask.makeExpWave` builds the exposure trace once, from the frames already arrived at the first DAQ read, which is none. I ran both modes with a probe:
  - Normal: settled counts `[0, 2, 2, 2, 4, 4, 6, 6]`; final exposure trace has 0 pulses; `preciseTiming` is False.
  - TriggerStart: settled counts `[0]*8`; final exposure trace has 0 pulses; `preciseTiming` is False.

  So the TriggerStart partial test passes with no settled frames at all, and the legacy comparison in `test_no_update_interval_matches_original[TriggerStart]` only checks camera-timestamp times. The hold-back logic is never run against a real `ResultAccumulator` `TaskResultArray` inside a real `Manager.Task`. `_settledFrameCount` reads `settlement().get("exposure", 0)`, which falls back to 0 silently. If the key, the row lookup, or the unsettled-zero assumption broke on real DAQ results, the triggered-mode live image would just never update, and this test accepts that. The PR also says the camera was not tested on hardware, so the unit tests on `SyntheticDaq` are the only coverage.
- **Importance:** 3 — the only end-to-end check of triggered-camera partials can't fail on the bug it should catch most easily (frames never settle).
- **Action:** fix
- **Solutions:**
  - **F2.1** In the test, monkeypatch `MockCameraTask.makeExpWave` to return a fixed pulse train for the run (one pulse per expected frame). Then for TriggerStart assert `prev > 0`, and assert that partial `frameTimes()` equal the final ones.
  - **F2.2** Or add a narrower integration test: real `DAQGenericTask` + NiDAQ mock (`WaveDAQ`) recording a known DI pulse train, fed to `CameraTask.partialResult()` with a `FakeFuture`.

### F3. The test pins warn-and-return-a-new-object on a frame mismatch, which contradicts the stated "loud failures" contract

- **Where:** acq4/devices/Camera/Camera.py:775–785; acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** The PR says that when settled data disagrees with the final data, `getResult()` "logs and raises instead of returning a different object". It also says "The partial result *is* the final result." The DAQ side does this: `ResultAccumulator._fail` raises at resultAccumulator.py:173–175 and 200–207, and test_daqgeneric_result.py:187–196 asserts the raise. The camera instead logs a warning and returns a new `CameraTaskResult`, and `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` enshrines that. Any consumer holding the partial (docks keyed by `id(result)`, `AnalysisModule.newPartialFrame` users) keeps an object that never becomes complete, and only a warning shows it. Code and test agree with each other, but both disagree with the stated contract, so the tests can't tell which behaviour is intended.
- **Importance:** 3 — the camera and DAQ handle the same "settled data changed" case in opposite ways, and the test locks in the camera's version without saying why.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** If raising is intended: log an error and raise `RuntimeError` as the DAQ side does, and change the test to `pytest.raises` plus an ERROR-level caplog check.
  - **F3.2** If replacing is intended: state the camera exception in the PR and in `getResult()`'s docstring, and have the test assert that the stale partial stays incomplete, so the cost is visible.

### F4. Nothing tests that the final camera result picks up a DAQ result that did not exist during the run

- **Where:** acq4/devices/Camera/Camera.py:954–961 (line 958), 806–808
- **Scope:** in-diff
- **Problem:** If the DAQ part has no partial result, the camera partial is still created, with `daqResult=None`, and Normal-mode frames keep settling. This happens when `ResultAccumulator._ensureResult` fails and logs "No partial results for this task". The final DAQ result is then a new object, and only `_finish` puts it into the camera result. Deleting `self._daqResult = daqResult` from `_finish` still passes all 45 tests, because every fake returns the same DAQ object from `partialResult()` and `getResult()`. Without that line the final camera result would keep `daqResult=None`. `storeResult` would then silently skip the DAQ recording, and `frameTimes()` would lose its exposure-based precise times. The PR's own goal is that a failing device should be isolated, so this is the case where it matters.
- **Importance:** 2 — rare path, but if it broke, data would be lost from storage without any error.
- **Action:** fix
- **Solutions:**
  - **F4.1** Add a test whose DAQ fake returns None from `partialResult()` and the array from `getResult()`. Assert that `final is partial`, that `final.daqResult()` is the final array, and that `_checkSameAsLegacy` passes.

### F5. The wider `frameTimes()` lock, added so partials can be updated from the DAQ reader thread, has no test

- **Where:** acq4/devices/Camera/Camera.py:1008–1012, 933–947
- **Scope:** in-diff
- **Problem:** `frameTimes()` now holds `self.lock` for the whole computation. That way `_updatePartial`, running on the DAQ reader thread, can't swap `_frames` or `_daqResult` mid-computation, and stale times can't be cached after `_clearCaches()`. Removing the lock still passes every test. `test_reader_does_not_wait_for_a_busy_result` shows that `_updatePartial` respects a held lock, but no test shows that readers actually take it. A regression would occasionally leave a partial with cached times whose length doesn't match its frames, or that came from a mix of old and new data. That is the kind of rare reader-thread bug users report as "live view glitch".
- **Importance:** 2 — the race is rare, but the lock exists only for this feature and nothing guards it.
- **Action:** fix
- **Solutions:**
  - **F5.1** Write a deterministic test. Give the first frame an `info()` that blocks on an Event and call `res.frameTimes()` on a thread. While it is blocked, add frames and call `task.partialResult()`; assert it returns promptly with settlement unchanged. Then release the Event and assert that `len(res.frameTimes()[0]) == res.settlement()['frames']` after the next partial.

### F6. Blanket RuntimeWarning suppression hides any new numeric warnings from the code under test

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py:23–28; acq4/devices/Camera/tests/test_camera_task_mock.py:44–48
- **Scope:** in-diff
- **Problem:** Both modules have an autouse fixture that ignores every `RuntimeWarning`, citing `frameTimes()`' empty-slice means. With the fixture removed, the suite emits exactly these warnings:
  - "Mean of empty slice" (Camera.py:1055)
  - "invalid value encountered in scalar divide" (numpy `_methods`, and Camera.py:1077, where `framePeriod` is 0/0 for a partial with one frame and one pulse)

  Anything new is hidden too, such as "invalid value encountered in cast" if a DAQ partial's unsettled region ever held NaN and reached the `astype(np.int32)` in `_ExposureEdges.update` or `frameTimes()`. Exposure-edge detection depends on exactly that cast.
- **Importance:** 2 — the suite goes quiet about the cast-and-divide warnings that would point to wrong edge detection.
- **Action:** fix
- **Solutions:**
  - **F6.1** Replace the fixtures with `pytest.mark.filterwarnings` entries that match only the known messages ("Mean of empty slice", "invalid value encountered in scalar divide"), so any other RuntimeWarning still shows up.
