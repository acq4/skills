# Tests review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: would the tests catch this change breaking?

Tests read: `acq4/devices/Camera/tests/test_camera_partial_results.py`, `camera_fakes.py`, `legacy_camera_result.py`, `test_camera_task_mock.py`. The legacy oracle is a faithful frozen copy of the base `CameraTaskResult` (I diffed it against base: only the class name and annotations differ), so the "final equals legacy" tests are a sound regression net. Coverage is good for: the final result matching legacy (4 modes x 2 accessor orders x with or without partial caches); the final result being the partial object; incremental edge detection never rescanning samples; a pulse that straddles a chunk boundary; frames that arrive after their pulse; fixed frame count; a busy `result.lock` being skipped without losing the update; the "do not extend" fallback; settleSpecs.

I could not run the tests. The `acq4-torch` env fails at collection because `PyQt5.QtCore` is missing, under both the default and pyqt6 pytest-qt APIs. Everything below comes from reading the code.

### F1. No test settles a frame through the exposure-pulse path on the real DAQ plumbing

- **Where:** acq4/devices/Camera/tests/test_camera_task_mock.py:65–90; acq4/devices/Camera/Camera.py:831–850; acq4/devices/Camera/tests/camera_fakes.py:482–491
- **Scope:** in-diff
- **Problem:** The PR's main camera claim is that frames settle only once the exposure data that times them has settled. The only test that runs this through a real `DAQGenericTask`, `ResultAccumulator` and NiDAQ mock is `test_partials_are_settled_prefixes_of_the_final_result[TriggerStart]`. Its own comment admits the mock exposure trace is fixed at the first chunk, so no frame ever settles. For TriggerStart it asserts only `prev <= len(finalFrames)`, which a constant 0 also satisfies. Every unit test reaches `_settledFrameCount` through `makeTask`, which sets `bufferedChannels` and `_resultAcc` by hand and uses a `SyntheticDaq` whose settlement keys are exactly `'exposure'`/`'trigger'`. So if the real link breaks, nothing fails. Example: the real settlement key for the exposure column is not `'exposure'`, or the count is in a different unit after downsampling. Then `daqResult.settlement().get("exposure", 0)` at Camera.py:849 quietly returns 0, triggered-camera partials never show a frame, and the docks show nothing until the end. Camera hardware is also listed as not verified, so nothing else catches this.
- **Importance:** 3. The headline camera behaviour is only proven against hand-built fakes, and the one integration test cannot fail on it.
- **Action:** fix
- **Solutions:**
  - **F1.1** Add a mock-rig test whose exposure waveform has known pulses that are already in place when the DAQ reads. Example: a `mockFunc` on the exposure channel that returns a fixed pulse train, with frames fed in beforehand. Assert `prev > 0` for TriggerStart, and that each partial's `frameTimes()` equals the final times over the same frames.
  - **F1.2** At minimum, have the TriggerStart branch assert something the code under test controls. Example: the settled count equals the complete pulses in the partial's own exposure row at each snapshot.

### F2. The test that ties settled counts to final frame times covers one mode only, and the count oracle copies the implementation's rule

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py:31–43, 66–90, 259–277; acq4/devices/Camera/Camera.py:865–906, 1008–1100
- **Scope:** in-diff
- **Problem:** "Settled means final" means a settled frame's time never changes. `_ExposureEdges` re-implements the `frameTimes()` edge rule incrementally, including the triggerProtocol rule that sample 0 counts as an on-edge when high. The count tests (`test_settled_frames_follow_complete_pulses_across_chunks`, the straddle test, the rescan test) check against `completePulses()` in the test file. That function restates `_ExposureEdges`'s rule rather than deriving anything from `frameTimes()`, so if both drift together from `frameTimes()` they still agree. The one independent check is `test_partial_frame_times_are_final_times`, which compares partial times with final times. It runs only in PRECISE mode, with every frame present from the start and a single 111-sample schedule. In triggerProtocol mode the startsHigh handling could drift between `_ExposureEdges` and `frameTimes()`, and settled frames' times would then change at completion with no test failing. The `usePartialCaches` branch of `test_final_matches_legacy` does run triggerProtocol, but on partials it checks only shapes.
- **Importance:** 3. This is the core correctness guarantee for camera partials, and it is tested against the real oracle in only one of the two modes that take precise timing.
- **Action:** fix
- **Solutions:**
  - **F2.1** Parametrize `test_partial_frame_times_are_final_times` over `precise`/`triggerProtocol`, with seeded `chunkSchedule` steps and staggered frame arrivals. In each partial, assert `frameTimes()` and `precise` equal the final prefix.
  - **F2.2** Alternatively, in `runPartials`, compare each snapshot's `res.frameTimes()[0]` with the final result's times. Every count test then also checks times.

### F3. A fake models an impossible setup, and the real "precise timing without an exposure column" branch is untested

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py:133–146; acq4/devices/Camera/tests/camera_fakes.py:411–427, 482–488; acq4/devices/Camera/Camera.py:839–845
- **Scope:** in-diff
- **Problem:** The `(PRECISE, ('trigger',))` case sets `bufferedChannels=['trigger']` but still passes a `SyntheticDaq` whose result has an `'exposure'` column. In real code the DAQGeneric result columns are exactly the buffered channels (DAQGeneric.py:356–387), so this cannot happen. If it did, the final `frameTimes()` would use the exposure column while partials settle frames on camera timestamps, so partial times would differ from final times. The test checks counts only, so it stays green. Meanwhile the branch where precise timing applies but the result has no exposure column yet (`return 0`, Camera.py:843–844) has no test.
- **Importance:** 2. Misleading fixture plus one small uncovered branch. An easy fix.
- **Action:** fix
- **Solutions:**
  - **F3.1** Let `SyntheticDaq` take the channel list and build only the `buffered` columns. Add a case where precise timing applies but the DAQ result is `None` or has no exposure column, and assert 0 settled frames.

### F4. The `_partialLock` contention and the second completion check have no test

- **Where:** acq4/devices/Camera/Camera.py:793–816, 774–785
- **Scope:** in-diff
- **Problem:** `partialResult()` must never block the DAQ reader thread. While `getResult()` holds `_partialLock`, it also blocks on `result.lock` inside `_finish()`, so a GUI consumer can stretch that hold. `partialResult()` therefore tries the lock without blocking and checks `_resultComplete` a second time after acquiring it. `test_reader_does_not_wait_for_a_busy_result` covers only a busy `result.lock`. If someone made the `_partialLock` acquire blocking, or dropped the second check, nothing would fail. The first change would stall the reader and every other device's partials. The second would update a completed result with partial data.
- **Importance:** 2. A latency and threading guard with no regression test. The test is cheap to write.
- **Action:** fix
- **Solutions:**
  - **F4.1** Hold `task._partialLock` on another thread. Assert that `partialResult()` returns `task.resultObj` within a short bound and leaves its settlement unchanged. Then release the lock, set `_resultComplete`, and assert the result is returned without an update.

### F5. `CameraTask.storeResult` has no test, though stored metadata now includes `validFrames`

- **Where:** acq4/devices/Camera/Camera.py:852–862, 967–978
- **Scope:** in-diff
- **Problem:** `info()` now adds `validFrames`, and that dict goes to disk through `storeResult` as file info and in the MetaArray's last info entry. DAQGeneric, AxoPatch and Laser each gained `storeResult` tests (`_Dir()` fakes in test_daqgeneric_result.py and test_daqgeneric_subclass_results.py), but the camera has none. A wrong or unserializable value in the stored metadata, or a `storeResult` that writes a partial instead of the completed result, would go unnoticed.
- **Importance:** 2. Persisted format change with no test. The fake directory helper already exists.
- **Action:** fix
- **Solutions:**
  - **F5.1** Reuse the `_Dir()` fake to call `storeResult` after partials. Assert the written `frames` info has `validFrames == len(frames)` and that the data matches `getResult().asMetaArray()`.

### F6. Both camera test modules suppress every RuntimeWarning

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py:23–28; acq4/devices/Camera/tests/test_camera_task_mock.py:44–48
- **Scope:** in-diff
- **Problem:** The autouse `_quietMeans` fixture exists for the old empty-slice means in `frameTimes()`. But `simplefilter('ignore', RuntimeWarning)` also hides any RuntimeWarning from the new code: `astype(np.int32)` casts in `_ExposureEdges`, and divide-by-zero or invalid-value warnings in partial `frameTimes()` on short prefixes. A new numerical problem in the incremental path would stay silent, against the "pristine output" bar.
- **Importance:** 2. Broad suppression hides exactly the class of problem these tests should surface. Narrowing it is trivial.
- **Action:** fix
- **Solutions:**
  - **F6.1** Filter by message instead, e.g. `warnings.filterwarnings('ignore', 'Mean of empty slice', RuntimeWarning)` and `'invalid value encountered in (scalar )?divide'`.

### F7. A test pins a quiet "new object" fallback that contradicts the PR's loud-failure contract

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py:310–318; acq4/devices/Camera/Camera.py:775–785
- **Scope:** in-diff
- **Problem:** The stated intent says that when settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object". When the final frames do not extend the published partial, `CameraTask.getResult()` instead logs a warning and returns a new `CameraTaskResult`. `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` enshrines that. The partial already handed to docks and handlers is left incomplete forever, and the test does not check its state either. Either the camera is a deliberate exception that the description should state, or the test locks in a contract breach.
- **Importance:** 2. The behaviour is tested, but against a different contract than the one stated. A human should decide which one is intended.
- **Action:** ask_human
- **Solutions:**
  - **F7.1** If the stated contract holds, make `getResult()` raise here and change the test to `pytest.raises`, keeping the log assertion.
  - **F7.2** If the fallback is intended, document the camera exception in the PR, and assert in the test what the abandoned partial reports (`isComplete()` false).
