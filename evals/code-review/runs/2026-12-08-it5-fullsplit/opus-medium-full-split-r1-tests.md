# Tests lens review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

I reviewed the Camera.py diff against `acq4/devices/Camera/tests/{test_camera_partial_results.py, test_camera_task_mock.py, test_camera_task_gui.py, camera_fakes.py, legacy_camera_result.py}`. Unit coverage is strong. It includes randomized chunk schedules with 1-sample and edge-aligned chunks, a no-rescan check, held-back frames, fixed-count, the camera-timestamp modes, a test that the lock-busy update is skipped but not lost, partial frame times equal to final times (PRECISE mode), and a frozen-oracle comparison against the original result over two accessor orders, with and without warm partial caches. The gaps below are about what those tests do not reach.

I could not run the tests here. pytest-qt fails at configure time in the acq4-torch env (`module 'PyQt5' has no attribute 'QtCore'`). Everything below comes from reading the code.

### F1. Exposure-gated settlement is never exercised end to end; the TriggerStart integration test passes even if no frame ever settles

- **Where:** acq4/devices/Camera/tests/test_camera_task_mock.py:66–90; acq4/devices/Camera/Camera.py:839–850
- **Scope:** in-diff
- **Problem:** All tests of the precise-timing path (`_settledFrameCount` / `_ExposureEdges`) use `SyntheticDaq`, which hard-codes a settlement key `'exposure'`, a float dtype and in-place filling. The only test that goes through a real `DAQGenericTask` result accumulator and the NiDAQ mock is `test_partials_are_settled_prefixes_of_the_final_result`. Its own comment says that in TriggerStart mode "partials see no pulses", and it asserts `prev > 0` only for `Normal`. So in the one mode this feature gates, the integration test is satisfied by settlement staying at 0 for the whole run. Three things could break unnoticed, and each would make the camera publish no frames until the final result, silently and with no error:
  - the accumulator's settlement key for the exposure channel stops matching `"exposure"` (`settlement().get("exposure", 0)` falls back to 0);
  - the DI exposure row's dtype or scaling changes, so the `astype(np.int32)` edge rule stops firing;
  - the accumulator stops filling the same array object.

  Unit tests would stay green, and the PR says camera behaviour on hardware is unverified.
- **Importance:** 3. This is the camera-specific feature of the PR, and its only real-path test cannot fail on the failure that matters.
- **Action:** fix
- **Solutions:**
  - **F1.1** In the TriggerStart case, drive the exposure DI line from a predetermined pulse schedule (`WaveDAQ` already accepts `waves={channel: fn}`, or give `MockCameraTask.makeExpWave` a fixed schedule) and assert that `prev > 0` mid-run and that settled counts match complete pulses in the published DAQ row.
  - **F1.2** At minimum, add a unit test that builds the camera's DAQ result through the real `ResultAccumulator` (not `SyntheticDaq`) with a DI exposure column, and checks `_settledFrameCount` > 0.

### F2. The camera's loud-failure behaviour contradicts the stated intent, and the test locks in the contradiction

- **Where:** acq4/devices/Camera/Camera.py:775–785; acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** The intent says that if settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object". The DAQ accumulator does this (resultAccumulator.py:163–175). The camera instead logs a warning and returns a new `CameraTaskResult` when the final frames do not extend the partial. `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` asserts that behaviour. Consumers holding the partial (the camera dock, analysis modules) keep a stale object with `isComplete()` False forever. A future change to make the camera consistent with the DAQ side would be flagged by this test as a regression, and nothing tests the documented contract.
- **Importance:** 3. Either the intent or the code/test is wrong, and the test currently pins the undocumented side.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** If raising is the contract, change the camera path to log and raise, and rewrite the test to expect `RuntimeError`.
  - **F2.2** If the warning is deliberate for cameras, say so in the PR and the `getResult` docstring, and keep the test.

### F3. No test covers `getResult()` while a consumer holds the camera result's lock; `_finish` waits on it with no timeout

- **Where:** acq4/devices/Camera/Camera.py:954–961, 776–786
- **Scope:** in-diff
- **Problem:** `_finish` takes `self.lock` (a blocking recursive Mutex) while `CameraTask._partialLock` is held. A GUI or analysis consumer that holds the result's lock across a slow operation, or never releases it, stalls `getResult()` indefinitely. The DAQ side bounds this with `_FINISH_LOCK_TIMEOUT` and raises, as the intent promises ("a chunk listener holds the result too long → getResult() logs and raises"). `test_reader_does_not_wait_for_a_busy_result` covers only the reader-side `tryLock` skip, not the finish side. A deadlock or indefinite stall at end of task would go unnoticed until it hangs on a rig.
- **Importance:** 3. A hang at task end is costly, and the intent claims behaviour the camera does not have and no test checks.
- **Action:** fix
- **Solutions:**
  - **F3.1** Add a test that holds `res.lock` on another thread and calls `task.getResult()`. Assert that it raises (or returns) within a bounded time, after giving `_finish` a timeout that matches the DAQ accumulator's.

### F4. Partial frame times are compared with final times only in PRECISE mode with every frame already arrived

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py:259–276; acq4/devices/Camera/Camera.py:1008–1091
- **Scope:** in-diff
- **Problem:** "A published settled value is the stored value" is checked for camera times by `test_partial_frame_times_are_final_times`, but only with a single trace in `PRECISE` mode, at fixed 111-sample steps, with all frames present from the start. The other tests compare frame identity and settled counts, not values. Nothing compares partial `frameTimes()` or the partial `asMetaArray()` Time axis with the final ones in three cases:
  - in `triggerProtocol` mode, where `onTimes` gets `timeVals[0]` prepended based on sample 0;
  - when frames arrive later than their pulses (the hold-back path);
  - when `_updatePartial` skips cache clearing because the DAQ result object is unchanged and the frame count did not grow.

  If the frameTimes rule changes so that a settled frame's time depends on later samples or later frames, partial times could differ from stored times in those modes and still pass.
- **Importance:** 2. The equivalence is likely to hold today, and widening the existing test is cheap.
- **Action:** fix
- **Solutions:**
  - **F4.1** Parametrize `test_partial_frame_times_are_final_times` over `precise`/`triggerProtocol` and the `chunkSchedule` seeds, use the staggered `arrivals` from `test_settled_frames_follow_complete_pulses_across_chunks`, and also compare `asMetaArray().xvals('Time')` against the final result's prefix.

### F5. The non-blocking `_partialLock` path in `partialResult()` is untested

- **Where:** acq4/devices/Camera/Camera.py:793–815
- **Scope:** in-diff
- **Problem:** When `getResult()` holds `_partialLock`, `partialResult()` returns `self.resultObj` immediately. That is either `None` (no earlier partial), which is a published `None` for a device that has a result, or the object mid-`_finish`. The DAQ reader thread and `getResult()` can overlap at end of task. No test exercises this, so a change that turns the non-blocking acquire into a blocking one (stalling the DAQ reader behind the camera's 1 s frame wait), or that publishes a half-finished object, would go unnoticed.
- **Importance:** 2. It is a narrow race, but it sits on the reader thread that the PR promises never to block.
- **Action:** fix
- **Solutions:**
  - **F5.1** Hold `task._partialLock` from another thread, call `partialResult()`, and assert that it returns promptly with the previous object (or `None` before any partial).

### F6. `_ExposureEdges`' docstring claims to use frameTimes' edge rule, but the off-edge rule differs; the test oracle copies the implementation, not frameTimes

- **Where:** acq4/devices/Camera/Camera.py:865–870, 1048–1049; acq4/devices/Camera/tests/test_camera_partial_results.py:31–43
- **Scope:** in-diff
- **Problem:** `frameTimes()` finds off-edges with `exd < 0.5`, which counts every flat sample. `_ExposureEdges` and the test oracle `completePulses` both use `exd < -0.5`. This does no harm today, because `offTimes` feeds only the unused `txLen`/`expLen`. But the docstring's claim of a shared rule is false, and the oracle checks the implementation against a copy of itself rather than against frameTimes. If frameTimes ever starts using off-edges for frame times, no test ties the two rules together. Only F4's value comparison would catch a divergence.
- **Importance:** 2. The docstring is misleading, but there is no live bug.
- **Action:** fix
- **Solutions:**
  - **F6.1** Reword the docstring to say the off-edge rule is a falling edge (more than 0.5 below the previous sample) and that a pulse counts as complete only once its falling edge is settled, without claiming parity with frameTimes' off-edge test.
