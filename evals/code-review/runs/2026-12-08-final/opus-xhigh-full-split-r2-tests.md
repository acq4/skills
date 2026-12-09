# Tests review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: tests. All 45 tests under `acq4/devices/Camera/tests/` pass, with clean output, in the `acq4-gl` env (the `acq4` env aborts in pytest-qt because of a Qt 5.15.15/5.15.18 library mismatch, which is an environment problem). I checked the frozen oracle `legacy_camera_result.py` against the base `CameraTaskResult`: the only differences are the class name and type hints. Probes and mutation runs used test files and plugins in the scratchpad, so the worktree was not changed.

### F1. The only real-pipeline test of exposure-timed (precise) camera partials never runs that path

- **Where:** acq4/devices/Camera/tests/test_camera_task_mock.py:65–90; acq4/devices/Camera/Camera.py:831–849, 865–905; acq4/devices/MockCamera/mock_camera.py:597–607; acq4/drivers/nidaq/mock.py:259–268
- **Scope:** in-diff
- **Problem:** `test_partials_are_settled_prefixes_of_the_final_result[TriggerStart]` is the only test that drives `_settledFrameCount`/`_ExposureEdges` through a real `Manager.Task`, NiDAQ chunked reads and `ResultAccumulator`. It exercises nothing on that path. The mock driver builds the whole exposure record at the first `readInto`, when `MockCameraTask.makeExpWave` has no frames yet from `peekAtResult()`. A probe of this exact run gave 0 high exposure samples, `maxSettled=0` over 8 partials, and a final with `preciseTiming=False`. The test asserts only `prev <= len(finalFrames)`, and the test's own comment admits the gap. So the legacy comparison for that case covers only camera-timestamp times. All other precise-mode coverage uses `SyntheticDaq`, where partial and final share one `TaskResultArray` whose Time axis never changes. The real accumulator replaces `_info`, including the Time axis, at `getResult()`. Partial frame times are `timeVals[onEdge]` read from the partial's axis, so "settled frame times are final" also depends on DAQGeneric's partial Time axis matching `_resultInfo`'s. No camera or DAQ test checks that. The PR also says the camera was never run on real hardware. Any of these could break unnoticed: precise frames never settling mid-run (wrong settlement key or row, or DI exposure values from the real accumulator), or settled frame times differing from the stored ones.
- **Importance:** 4 — this is the camera's main new logic, and its only end-to-end test would pass if it were completely broken.
- **Action:** fix
- **Solutions:**
  - **F1.1** In the TriggerStart case, monkeypatch `MockCameraTask.makeExpWave` to return a fixed pulse train that does not depend on frames. Then assert `prev > 0`, assert `final.frameTimes()[1]` is True, and assert that each partial's `frameTimes()` (copied inside the handler) equals the final's prefix with the same precise flag. A probe of this setup settled 6 of 11 frames mid-run, and partial times matched final times exactly.

### F2. Partial frame times are compared with final frame times in only one setup, and another existing fixture publishes wrong times unnoticed

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py:55–90, 133–146, 258–277; acq4/devices/Camera/tests/camera_fakes.py:77–90, 148–153; acq4/devices/Camera/Camera.py:831–837, 1012–1032
- **Scope:** in-diff
- **Problem:** The PR's central camera promise is that a settled frame's time is its final time. Only `test_partial_frame_times_are_final_times` checks it. That test covers PRECISE only, with all frames present from the start, regular 111-sample steps and exactly one frame per pulse. Several tests check settled counts but never times: the random-chunk, late-arrival and extra-frame tests in both precise modes, the triggerProtocol mode (where sample 0 counts as an on-edge), and the camera-timestamp modes. Their oracle `completePulses` is a third copy of the edge rule. Its docstring says it matches frameTimes(), but frameTimes() actually finds off-edges with `exd < 0.5`. So the hand-copied rules in `_preciseTimingApplies` and `_ExposureEdges` are compared only with each other, never with `_computeFrameTimes`.
  - Concrete evidence: in the suite's own `(PRECISE, ('trigger',))` case of `test_camera_timestamp_mode_settles_every_arrived_frame`, `makeTask` leaves `exposure` out of `bufferedChannels`, but `SyntheticDaq` still has an exposure column. `_preciseTimingApplies` reads `bufferedChannels` and settles every arriving frame with camera timestamps. `frameTimes()` reads the result's columns, so the final uses exposure times. A probe found all 6 of 6 published partials with times and precise flag different from the final. The test passes because it checks only counts.
  - What could break unnoticed: any change to frameTimes' branch conditions (for example, filling in the Normal-mode "last complete exposure" guess), or to how DAQ columns relate to `bufferedChannels`. Either would make published frame times disagree with stored ones.
- **Importance:** 3 — a cheap check is missing for the contract the feature exists to keep, and the existing fixture already violates that contract.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `runPartials` (and the camera-timestamp test) snapshot `res.frameTimes()`. After `getResult()`, assert each snapshot equals `final.frameTimes()[0][:settled]` and has the same precise flag. This runs the real invariant across both precise modes, random chunks, late frames and extra frames.
  - **F2.2** Make the `(PRECISE, ('trigger',))` fixture's `SyntheticDaq` drop the exposure column, as DAQGeneric derives columns from `bufferedChannels`. Or, if that state is meant to be possible, have `_preciseTimingApplies` decide from the result's exposure column, the same source `frameTimes()` uses.

### F3. A test pins "warn and return a new object" when the final frames don't extend the partial, which contradicts the stated loud-failure contract

- **Where:** acq4/devices/Camera/Camera.py:764–790; acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** The PR says that when settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object". `CameraTask.getResult`'s docstring says it returns "the object partialResult() returned". When the settled frames are not a prefix of the final frames, the camera instead logs a warning and returns a new object. `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` locks that in. Any consumer still holding the partial (dock, analysis module) is left with an object that never completes. With the real `FrameAcquisitionFuture`, the frame list only grows, so this branch is effectively defensive, but the test makes the contract mismatch permanent.
- **Importance:** 2 — the test codifies behaviour the PR text says the system does not have.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Decide the contract. If loud is intended, log an error, raise, and have the test expect the raise. Otherwise, correct the PR text and the `getResult` docstring.

### F4. No test exercises the non-blocking `_partialLock` and the in-lock `_resultComplete` re-check

- **Where:** acq4/devices/Camera/Camera.py:793–815
- **Scope:** in-diff
- **Problem:** `partialResult()` is documented as never waiting. It returns at once if `_partialLock` is busy (held by `getResult` while it finishes the result) and re-checks `_resultComplete` under the lock. Two mutation runs left every camera test green: making the acquire blocking, and deleting the inner re-check (45 passed each time). `test_reader_does_not_wait_for_a_busy_result` covers only the result's own `lock` (`_updatePartial`'s tryLock). In the Manager flow, `stop()` joins the DAQ reader before `getResult()`, so these paths are rarely or never reached today. That makes them guards no test protects.
- **Importance:** 2 — minor; a short threaded test would cover it.
- **Action:** fix
- **Solutions:**
  - **F4.1** Add a test that holds `task._partialLock` on another thread and asserts `partialResult()` returns the current object promptly without updating it. Or, if the join-before-getResult order is the guarantee, drop the defensive paths rather than keep untested ones.
