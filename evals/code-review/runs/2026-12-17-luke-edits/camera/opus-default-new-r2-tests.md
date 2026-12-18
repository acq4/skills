# Tests review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: tests. Would the tests catch this change breaking?

I read the camera tests that cover the change: `test_camera_partial_results.py`, `test_camera_task_mock.py`, `camera_fakes.py` and `legacy_camera_result.py`. I ran them against an exported copy of head (not the worktree): 40 passed. Then I ran four mutations of `Camera.py` in that copy:

| Mutation | Caught? |
| --- | --- |
| Count every rising edge as a complete pulse (no falling-edge gate) | yes |
| `_ExposureEdges` off-edge rule changed to `exd < 0.5` (the rule `frameTimes()` uses) | yes |
| `getResult()` raises when the final frames do not extend the partial | yes, by `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` (see F1) |
| `_ExposureEdges` ignores `startsHigh` and counts sample 0 as an on-edge in every mode | **no**: all 40 pass, yet partials publish wrong frame times (see F2) |

Overall the coverage is strong. Settled counts are checked across random chunk boundaries, including 1-sample and edge-aligned ones. Other tests check that settled samples are never rescanned, that the fixed-frame-count, no-DAQ and camera-timestamp modes work, and that the reader does not block on a busy result. The final result is compared to a frozen legacy oracle in both accessor orders, with and without partial caches filled, and through a real Manager/NiDAQ mock run. The gaps are below.

### F1. A test pins the "new object" fallback, which contradicts the stated loud-failure contract

- **Where:** acq4/devices/Camera/Camera.py:776–783; acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** The stated intent says that when settled data disagrees with the final data, `getResult()` "logs and raises instead of returning a different object". `DAQGenericTask` does this (`resultAccumulator._fail`, which raises `RuntimeError`). When the final frames are not an extension of the published partial, `CameraTask.getResult()` instead logs a warning and returns a fresh `CameraTaskResult`.
  - The object already handed to docks, analysis modules and handlers then stays `isComplete() == False` forever.
  - Its settled frames are not the stored frames, which is exactly the silent wrong answer `AGENTS.md` forbids.
  - `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` asserts `final is not partial` and the warning text. So the test enforces the problem behaviour rather than the contract: if `getResult()` is made to raise (I ran this mutation), this test fails.
  - No test checks what consumers holding the partial see when this happens.
- **Importance:** 3 — the change's own written contract is broken, and a test locks the break in place.
- **Action:** fix
- **Solutions:**
  - **F1.1** Make `getResult()` log an error and raise `RuntimeError`, as the DAQ accumulator does. Rewrite the test to expect the raise and the error log, and to assert that the published partial is not marked complete.
  - **F1.2** Alternatively, narrow the stated contract to DAQ-backed results and document the camera exception. This is weaker: consumers keep a result that never completes and was never the stored one.

### F2. No test compares partial frame times to final frame times except in TriggerStart mode with a trace that starts low; the settled-count oracle is a copy of the implementation

- **Where:** acq4/devices/Camera/Camera.py:865–903 (`_ExposureEdges`, in particular line 887), 839–850; acq4/devices/Camera/tests/test_camera_partial_results.py:31–44, 259–277
- **Scope:** in-diff
- **Problem:** What matters is that a settled frame's time is its final time. Only `test_partial_frame_times_are_final_times` checks that against the computation `getResult()` uses, and it covers one case:
  - `PRECISE` (TriggerStart) mode,
  - an exposure trace that starts low,
  - one fixed chunk step (111 samples),
  - all frames already arrived.

  The other settled-count tests compare against `completePulses()`. Its docstring says "that frameTimes() would see as complete", but it re-implements `_ExposureEdges`' own rule, including the `exd < -0.5` off-edge. `frameTimes()` actually uses `exd < 0.5`, and the `_ExposureEdges` docstring (lines 868–870) wrongly claims the two rules are the same. A change made to both copies of that rule therefore goes unnoticed.

  The mutation that dropped the `startsHigh` guard (line 887) passed every test. Yet when I fed it an exposure trace that starts high in PRECISE mode, 9 of 18 partials published frame times that differ from the final ones (for example `[0.]` against final `[0.021]`). Two cases have no independent check: TriggerProtocol mode (whose start-high handling the edge counter mirrors), and frames that arrive after their pulses while data settles in random chunks.
- **Importance:** 3 — "settled means final" is the camera's core promise, and a plausible regression in edge handling publishes wrong times without any test failing.
- **Action:** fix
- **Solutions:**
  - **F2.1** Parametrize `test_partial_frame_times_are_final_times` over:
    - modes: precise, triggerProtocol, and precise with a trace that starts high (`pulseTrace(..., startHigh=True)` already exists and is unused);
    - `chunkSchedule(seed)`;
    - staggered frame arrivals.

    For every partial, assert that `frameTimes()` equals the final `frameTimes()[:settled]` and that `asMetaArray()` equals the final `asMetaArray()[:settled]`.
  - **F2.2** Rewrite `completePulses()` to count pulses as `frameTimes()` does, not by copying `_ExposureEdges`, or drop it in favour of F2.1. Also correct the `_ExposureEdges` docstring's claim that the two rules match.

### F3. The real-DAQ integration test never settles a precise-timed frame

- **Where:** acq4/devices/Camera/tests/test_camera_task_mock.py:66–90; acq4/devices/MockCamera/mock_camera.py:592–616; acq4/devices/Camera/Camera.py:839–850
- **Scope:** in-diff
- **Problem:** In `test_partials_are_settled_prefixes_of_the_final_result[TriggerStart]` the mock exposure wave is fixed when the first chunk is read, so it has no pulses. Settled frames stay at 0 for the whole run, and the test only asserts `prev > 0` for `Normal`. So `_settledFrameCount()` and `_ExposureEdges` have never seen a pulse in a result built by the real `DAQGenericTask`/NiDAQ chunked reader:
  - a real DI dtype,
  - the real row order,
  - the real `'exposure'` settlement key,
  - partial-result identity across chunks.

  The unit tests use `SyntheticDaq`, which has the shape the implementation expects. A mismatch between that fake and the real DAQ result would go unnoticed. The intent already lists camera hardware as unverified, which makes the mock the only end-to-end check.
- **Importance:** 2 — the unit tests cover the logic; this gap concerns only wiring to the real DAQ result.
- **Action:** fix
- **Solutions:**
  - **F3.1** In the TriggerStart mock test, replace the exposure `mockFunc` with a fixed pulse trace that has one pulse per expected frame, independent of frame arrival. Assert that settled frames rise above 0 during the run and that partial `frameTimes()` equal the final prefix.

### F4. Camera `getResult()` waits indefinitely on a busy result lock, and no test covers the "held too long" contract for cameras

- **Where:** acq4/devices/Camera/Camera.py:954–961 (`_finish`: `with self.lock`), 774–784
- **Scope:** in-diff
- **Problem:** The intent says that if a chunk listener holds the result too long, `getResult()` logs and raises. The DAQ side implements this with a 2 s timeout and tests it (`test_daqgeneric_result.py:291–300`). `CameraTaskResult._finish` instead takes `self.lock` with no timeout. It is called while `_partialLock` is held, so a consumer that holds the camera result's lock (for example a slow `asMetaArray()` in a GUI thread) stalls `getResult()` for as long as it keeps the lock. No test holds `res.lock` across `getResult()`; the only lock test, `test_reader_does_not_wait_for_a_busy_result`, covers the reader side. A change in this behaviour, such as a deadlock, would not be caught.
- **Importance:** 2 — locks are normally held only briefly, but the stated contract is untested for cameras and is not what the code does.
- **Action:** fix
- **Solutions:**
  - **F4.1** Acquire the result lock in `_finish` with the same timeout as the DAQ accumulator and raise on expiry. Add a test that holds `res.lock` in another thread and expects `RuntimeError` plus an error log.
  - **F4.2** Alternatively, state that camera completion waits for consumers, and add a test showing that `getResult()` completes after the lock is released. This is weaker because it leaves the two device types with different contracts.
