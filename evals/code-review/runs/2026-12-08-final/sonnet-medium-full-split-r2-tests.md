# Tests-lens review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

Read: test_camera_partial_results.py, camera_fakes.py, test_camera_task_mock.py, legacy_camera_result.py (by reference). Coverage of the camera changes is broad: settle-count oracle across random chunkings (precise and triggerProtocol), straddling pulses, no rescan of settled samples, late-arriving frames, camera-timestamp mode, no-DAQ, no acquisition, fixed frame count, settleSpecs, final-vs-legacy over two accessor orders with and without warmed partial caches, partial frame times equal to final times, busy-result skip, non-prefix fallback, and a Manager-level mock-camera run. The gaps below are what remains.

### F1. Real precise-timing (triggered, exposure-gated) settling is only tested against a hand-copied oracle, never against a real trigger-mode acquisition

- **Where:** acq4/devices/Camera/Camera.py:834-849 (`_preciseTimingApplies`, `_settledFrameCount`), 866-905 (`_ExposureEdges`); tests: test_camera_task_mock.py `test_partials_are_settled_prefixes_of_the_final_result`, test_camera_partial_results.py `completePulses`
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements the edge rule of `frameTimes()` incrementally. `test_settled_frames_follow_complete_pulses_across_chunks` compares it with `completePulses()`, a test-local copy of the same rule, so a shared misreading of `frameTimes()` passes both. The only test tying the settle count to `frameTimes()` itself is `test_partial_frame_times_are_final_times`, and that runs only PRECISE (not triggerProtocol, so not the startsHigh sample-0 rule) with all frames present from the start. The mock integration test admits that TriggerStart partials "see no pulses" (the mock's exposure trace is built once), so the combination real task + real DAQ chunks + precise timing is never exercised. If `frameTimes()`' edge rule is later changed, the settle logic can silently drift: frames are published as settled and then get different times in the final result.
- **Importance:** 3 — the core "settled means final" promise for cameras rests on two copies of one rule, and the one test that checks it end to end skips the startsHigh branch.
- **Action:** fix
- **Solutions:**
  - **F1.1** Extend `test_partial_frame_times_are_final_times` to parametrize over TRIGGER_PROTOCOL with `startsHigh` traces, and over random chunk schedules (reuse `chunkSchedule`), asserting every published partial's `frameTimes()` equal the final times prefix.
  - **F1.2** Have a test call `frameTimes()` on a complete result built from the first `n` settled samples and assert it uses exactly `completePulses` frames, instead of the local oracle.

### F2. Reader/`getResult` concurrency on `_partialLock` and `_resultComplete` is untested

- **Where:** acq4/devices/Camera/Camera.py:765-790 (`getResult`), 793-815 (`partialResult`); test: `test_reader_does_not_wait_for_a_busy_result`
- **Scope:** in-diff
- **Problem:** The busy-result test only holds `res.lock`. Nothing holds `_partialLock` (the lock `getResult` takes while finishing) while the reader calls `partialResult()`, nor races the two on threads. A change that makes `partialResult` block on `_partialLock` (stalling the DAQ reader behind a slow final computation, the hazard the comment says is avoided) or that lets a partial overwrite a completed result (the `_resultComplete` re-check after acquiring) would pass every test.
- **Importance:** 3 — the "never waits on the camera / never rewrites a completed result" properties are claimed in docstrings and unprotected.
- **Action:** fix
- **Solutions:**
  - **F2.1** Add a test that holds `task._partialLock` from another thread and asserts `partialResult()` returns promptly with the unchanged object.
  - **F2.2** Add a test that sets `_resultComplete` between the first check and lock acquisition (e.g. a lock subclass that completes the result on acquire) and asserts the returned object is unmodified.

### F3. Fixed-frame-count and camera-failure paths have no Manager-level coverage

- **Where:** acq4/devices/Camera/Camera.py:799-812, 822-826; tests: `test_fixed_frame_count_has_no_partial_frames` (fakes only), test_camera_task_mock.py
- **Scope:** in-diff
- **Problem:** The fixed-count case uses `FakeFixedFuture`, which models the real future's lack of partials by hand, while the real `FrameAcquisitionFuture` has `peekAtResult` (Camera.py:1368) even for fixed counts. The code relies on `fixedFrameCount is not None` in `settleSpecs` but in `partialResult` on `peekAtResult` being absent, so the two checks disagree for the real future: a real fixed-count task would publish arrived frames as settled, contradicting the `inf` SettleSpec reported to the user. No test runs a fixed-count task with the real future. Likewise no test makes `_settledFrameCount` or `DAQGenericTask.partialResult` raise on the camera task to check isolation and that `getResult()` still returns the full result.
- **Importance:** 3 — likely real mismatch the fake hides; fake encodes the assumption the code needs rather than the real class.
- **Action:** fix
- **Solutions:**
  - **F3.1** Add a mock-camera Manager test with `minFrames`/fixed count and `updateInterval`, asserting partials never settle frames while the SettleSpec says they arrive only at the end (and fix the code to key off `fixedFrameCount` if it fails).
  - **F3.2** Make `FakeFixedFuture` mirror the real class (has `peekAtResult`) so the fake cannot mask this.

### F4. Non-extending partial frames (`_updatePartial` with a non-prefix list) are not tested

- **Where:** acq4/devices/Camera/Camera.py:928-941 (`_updatePartial`); test: `test_final_frames_that_do_not_extend_the_partial_give_a_new_object`
- **Scope:** in-diff
- **Problem:** `_updatePartial` replaces `_frames` whenever the new list is longer, without checking it extends the current one; only the final-result path checks `_isPrefixOf`. No test feeds a longer but different frame list mid-run, or a shorter one (held-back frames shrinking), to see that settled frames are never rewritten.
- **Importance:** 2 — the real future only appends, so it is hard to trigger.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Add a small test asserting a shorter list leaves frames and settlement unchanged.
