# Tests-lens review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Tests read: Camera/tests/test_camera_partial_results.py, test_camera_task_mock.py, test_camera_task_gui.py, camera_fakes.py, legacy_camera_result.py (names), and the camera mentions in the TaskRunner partial-results tests. Coverage is strong overall: chunk-schedule property test, legacy-oracle comparison for final data in 4 modes x 2 accessor orders x cached/uncached partials, busy-lock skip, non-extending final frames, fixed frame count, settle specs. The gaps below are what remains.

### F1. The settled-frame oracle repeats the implementation's edge rule, and the one test of "settled time == final time" is narrow

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py:34-45 (`completePulses`), :219-238 (`test_partial_frame_times_are_final_times`); code at Camera.py `_ExposureEdges` / `_computeFrameTimes`
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` defines a pulse as complete when an on-edge precedes an off-edge using `exd < -0.5`, and the test's `completePulses` re-implements the same rule. So the property test shows incremental equals from-scratch, not that the frames it calls settled have the times `frameTimes()` finally assigns. The shipped `_computeFrameTimes` finds off times with `exd < 0.5`, a different rule, and uses all on-edges, extrapolation for extra frames, and the startsHigh special case. The only test that checks partial times against final times uses a clean trace with exactly as many frames as pulses, all arrived, in TriggerStart mode only. Not covered: trigger-protocol (startsHigh) mode, frames outnumbering pulses at the end, pulses outnumbering frames (dropped frames), glitch edges, a frame arriving mid-pulse. If any of these made a settled frame's time change later, the "settled means final" guarantee would break silently. Only `getResult()` would raise, and only on a prefix mismatch, not on a time change.
- **Importance:** 3 — the central invariant for cameras is checked on one clean case.
- **Action:** fix
- **Solutions:**
  - **F1.1** Extend `test_partial_frame_times_are_final_times` to run over the chunk schedules and modes (precise and triggerProtocol), with extra no-pulse frames and a trace that has more pulses than frames. At each partial, assert `frameTimes()[0]` equals the final times prefix, using the real `frameTimes` and not `completePulses`.

### F2. No test races `partialResult()` on a reader thread against `getResult()` on the main thread

- **Where:** Camera.py `partialResult` / `getResult` (`_partialLock`, `_resultComplete`); tests: test_camera_partial_results.py (single-threaded except `test_reader_does_not_wait_for_a_busy_result`)
- **Scope:** in-diff
- **Problem:** The new locking handles the reader thread calling `partialResult` while `getResult` completes the result. It relies on a non-blocking acquire, a re-check of `_resultComplete`, and `_finish` under the result lock. The unit tests only call these in sequence, and the mock Manager test only has the real thread pair incidentally. Nothing checks that a late partial cannot mutate or replace a result after it is complete, or that a partial in flight during `getResult` cannot hand out an object different from the final one. A regression that dropped the re-check or the lock would pass every current test.
- **Importance:** 3 — thread-safety logic with no thread-level test.
- **Action:** fix
- **Solutions:**
  - **F2.1** Add a test that hammers `partialResult()` from a thread while the main thread calls `getResult()`. Then assert every returned object is the final one, `frames()` and `settlement()` are unchanged after completion, and no exception occurs.
  - **F2.2** Also assert `partialResult()` called after completion does not change the final's frames or settled counts.

### F3. Real-hardware-shaped paths are only exercised through fakes: precise-timing end to end and the real frame future

- **Where:** test_camera_task_mock.py:63-90 (comment "mock's exposure trace is fixed at the first chunk, so TriggerStart partials see no pulses"); camera_fakes.py `FakeFuture`; Camera.py `peekAtResult` use (~line 810) and real `FrameAcquisitionFuture.peekAtResult` (~line 1368)
- **Scope:** in-diff
- **Problem:** The integrated test with the real Manager.Task and a real DAQ result never gets a settled frame in a triggered mode, so the hold-back from DAQ settlement to frame settlement is only covered with the synthetic DAQ. `FakeFuture.peekAtResult` stands in for the real future, and nothing checks that the real one returns a prefix of what `wait()` later returns, which `_isPrefixOf` depends on. The fixed-count case uses a fake that has no `peekAtResult`, so whether the real `asynch` future behaves that way is assumed. The PR notes already say this is untested on hardware.
- **Importance:** 2 — acknowledged limit; gaps are cheap to narrow.
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Add a test against the real `FrameAcquisitionFuture` with a stub frame queue, checking that `peekAtResult()` snapshots are prefixes of `wait()`.
  - **F3.2** Make the mock camera produce a growing exposure trace, so a TriggerStart integrated test can assert `settlement()['frames'] > 0` before the end.

### F4. Not compared anywhere: partial accessors against final accessors for the same frames

- **Where:** test_camera_partial_results.py:166-199 (`usePartialCaches`)
- **Scope:** in-diff
- **Problem:** Partial-time `asArray` / `asMetaArray` / `frameTimes` are only shape-checked (`arr.shape[0] == settled`, and so on). Nothing asserts that the partial `asMetaArray` values or its Time axis equal the corresponding rows and times of the final one. The final-vs-legacy check covers the end state only. A bug where the partial MetaArray had wrong values or times for settled frames, for example from a stale cache after `_clearCaches` was skipped on a lock-contended update, would pass.
- **Importance:** 2 — the visible path is the camera dock, which shows only the newest frame.
- **Action:** fix
- **Solutions:**
  - **F4.1** In `usePartialCaches`, keep the partial `asArray` values and `frameTimes` and compare them to the final prefix after `getResult()`.
