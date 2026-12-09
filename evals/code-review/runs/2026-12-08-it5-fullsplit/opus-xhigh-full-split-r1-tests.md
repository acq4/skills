# Tests lens: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

I ran the camera test suite on an exported copy of head, never in the worktree: 45 passed, with clean output. I then ran mutation checks on that copy. Two mutations survive every camera test: removing the camera stop/restart block from `getResult()`, and making `partialResult()` block on `_partialLock`. Four are each caught: dropping the falling-edge rule, removing either cache clear, removing the prefix identity check, and removing `validFrames`.

### F1. The mock end-to-end test of triggered-camera partials settles no frames, so the precise-timing path never meets a real DAQ partial

- **Where:** acq4/devices/Camera/tests/test_camera_task_mock.py:65–90; acq4/drivers/nidaq/mock.py:259–271; acq4/devices/MockCamera/mock_camera.py:597–608; acq4/devices/Camera/Camera.py:839–850
- **Scope:** in-diff
- **Problem:**
  - **What happens:** With `updateInterval` set, the mock driver now builds each channel's record once, at the first chunk read (`_fullRecord`). `MockCameraTask.makeExpWave` draws pulses only for frames that have arrived by that moment, and none have.
  - **Probe with the test's own command:** TriggerStart produced 8 partials, all with 0 settled frames. The final had 11 frames, 0 rising edges in the exposure row, and `preciseTiming` False. The same command without `updateInterval` gives 6 rising edges and precise timing. The Normal run's exposure row has no pulses either.
  - **The test allows this:** it asserts `prev > 0` only for Normal, and its comment says TriggerStart partials see no pulses.
  - **What goes untested:**
    - `_settledFrameCount` and `_ExposureEdges` only ever run against `SyntheticDaq`, never against a real `ResultAccumulator` partial. The real one differs in the row lookup by column name, the `'exposure'` settlement key, DI `uint32` data passed through the channel mapping, and rows that settle separately on multi-board rigs.
    - The precise-timing final is never compared with the legacy oracle while partials are on.
  - **Cost:** The PR lists the camera as "mock + unit tests only", so this is the only end-to-end evidence for triggered mode. It would stay green if triggered-mode partials never settled a frame, which would leave the camera dock frozen until the run ends. It would also stay green if frames settled against the wrong samples.
- **Importance:** 4 — the only integration test of the camera's riskiest partial path passes without testing it, and the path is also unverified on hardware.
- **Action:** fix
- **Solutions:**
  - **F1.1** Make the mock exposure trace independent of when the first chunk is read. For example, in triggered modes have `makeExpWave` emit a regular pulse train at the camera's frame period from DAQ start, as its fixed-frame-count branch already does. Then assert that TriggerStart partials reach `settled > 0` and that the final has `preciseTiming` True.
  - **F1.2** In the same test, copy each partial's `frameTimes()` inside the handler. Assert each copy equals `final.frameTimes()[0][:settled]`, so "settled means final" is checked through the real DAQ pipeline.

### F2. No test checks the camera stop/restart in `getResult()`, with or without partials, and a failing DAQ result skips it

- **Where:** acq4/devices/Camera/Camera.py:764–791; acq4/devices/Camera/tests/camera_fakes.py:130–157
- **Scope:** in-diff
- **Problem:**
  - **No test covers the block:** `getResult()` was rebuilt around the partial object (prefix check, `_finish`, `_partialLock`), and the stop/restart now runs after all of it. `makeTask` pins `_dev_was_running = True`, so the unit tests never enter the block. `FakeCameraDev` records `stop`/`start` calls that no test reads, and no test outside this folder runs a `CameraTask`. Deleting the whole block leaves all 45 camera tests passing.
  - **New raise paths skip it:** The change also gives `DAQGenericTask.getResult()` deliberate raise paths through `ResultAccumulator._fail`, for when settled values or layout disagree, or a chunk listener holds the lock too long.
  - **Probe:** I set `_dev_needs_restart=True` and `_dev_was_running=True`, took one partial, and made the DAQ result raise. `getResult()` raised. The camera got no `stop`/`start`, the frame future was never stopped, and the published partial never completed.
  - **Cost:** `Manager.Task.stop()` logs the error and stores `None` for the camera. After one of the PR's "loud failures", a camera the task stopped stays stopped, and no test shows it.
- **Importance:** 3 — putting the camera back in its prior state is visible to the user, and it is now untested on both the success path and the new failure path.
- **Action:** fix
- **Solutions:**
  - **F2.1** Add a fake test parametrized over `_dev_needs_restart` × `_dev_was_running` × whether partials were taken, asserting `task.dev.calls`.
  - **F2.2** Add a test where the DAQ part of `getResult()` raises. Decide what camera state is wanted afterwards (probably: stop the future and restart the camera in a `finally`), and assert it.

### F3. No test compares a partial's image data or MetaArray with the final result, and frame times are compared in only one setup

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py:225–277
- **Scope:** in-diff
- **Problem:**
  - **Only one direct check:** For the camera, settled-equals-final is checked directly only by `test_partial_frame_times_are_final_times`. That test runs PRECISE mode only, with every frame present before any DAQ data and exactly one frame per pulse.
  - **The count oracle doesn't bridge the gap:** Settled counts are checked widely against the `completePulses` oracle, but that oracle copies `_ExposureEdges`' rule, not `_computeFrameTimes`. Nothing ties partial times to final times in triggerProtocol mode (where sample 0 can count as a pulse start), when frames arrive after their pulses, or when there are more frames than pulses (the final extrapolates times for those).
  - **Image data isn't compared at all:** The camera dock and `AnalysisModule.newPartialFrame` consume a partial's `asArray()` and `asMetaArray()`. The `usePartialCaches` branch of `test_final_matches_legacy` checks only their shapes, never their values against the final result.
  - **Cost:** Today partial and final agree by construction. But an edit to the settle rule or the time computation that broke the agreement in those cases would fail no test.
- **Importance:** 2 — a cheap guard for the PR's headline invariant.
- **Action:** fix
- **Solutions:**
  - **F3.1** Parametrize the frame-times test over precise and triggerProtocol modes, using `chunkSchedule`, staggered frame arrivals, and two frames with no pulse. At each step, assert that the partial's `frameTimes()`, `asArray()` and `asMetaArray()` (ignoring `validFrames`) equal the final's first `settled` entries.

### F4. A test locks in the camera's warn-and-replace fallback, which contradicts the stated loud-failure contract

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py:310–318; acq4/devices/Camera/Camera.py:775–783
- **Scope:** in-diff
- **Problem:**
  - **The conflict:** The stated intent is that when final data disagrees with what was published, `getResult()` "logs and raises instead of returning a different object". DAQGeneric does that. The camera instead logs a warning and returns a new `CameraTaskResult`, and `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` asserts exactly that. Bringing the camera in line with the contract would therefore fail this test.
  - **Untested consequence:** No test covers what holders of the abandoned partial see: an object whose `isComplete()` never becomes True.
  - **Reachability:** `FrameAcquisitionFuture` only appends to `_frames` and resolves with that same list, so the branch can't be reached in practice.
- **Importance:** 2 — the test locks in a departure from the contract, on a case that can't currently happen.
- **Action:** ask_human
- **Solutions:**
  - **F4.1** Decide between two options. Either make the camera raise like DAQGeneric and change the test to `pytest.raises`, or drop the fallback and rely on the future's list only ever growing.

### F5. No test covers `partialResult()` returning without waiting when `_partialLock` is held

- **Where:** acq4/devices/Camera/Camera.py:801
- **Scope:** in-diff
- **Problem:** The docstring promises the DAQ reader thread never waits. Changing `acquire(blocking=False)` to a blocking acquire still passes every test, because `test_reader_does_not_wait_for_a_busy_result` only covers `result.lock`. `Manager.Task.stop()` stops every device task, which joins the readers, before calling any `getResult()`, so this lock is unlikely to be contended today.
- **Importance:** 1 — documented behaviour with no test, but low risk with the current call order.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Hold `task._partialLock` in another thread and assert that `partialResult()` returns promptly with the existing object.
