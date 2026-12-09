# Tests lens review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Method: read the diff and the camera tests (test_camera_partial_results.py, test_camera_task_mock.py, test_camera_task_gui.py, camera_fakes.py, legacy_camera_result.py). Ran them in a scratch copy of the worktree (the original was not touched) with the acq4-gl env: 45 passed. Then mutated Camera.py 25 ways, one change at a time, and re-ran. 17 mutants were killed (one more was a no-op), including the edge rule, trigger-protocol start-high, held-back frames, prefix check, fixed-count spec, `validFrames`, cache clearing in `_finish` and the busy-result lock skip. These are the survivors, plus gaps found by reading.

The tests are strong on the core claim: settled count equals complete pulses across random chunking, and the final result matches the frozen legacy oracle in several call orders. The gaps are in the surrounding lifecycle and in integration.

### F1. `getResult()` idempotence and `CameraTask.storeResult` are untested

- **Where:** acq4/devices/Camera/Camera.py:765–791 (`_resultComplete` guard), :852–862 (`storeResult`); tests: test_camera_partial_results.py:290–296
- **Scope:** in-diff
- **Problem:** The guard changed from `resultObj is None` to the new `_resultComplete` flag. Nothing checks that a second `getResult()` is a no-op. Mutant "never set `_resultComplete`" passes all 45 tests. The only call to `getResult()` after completion is `assert task.partialResult() is final and task.getResult() is final`, which is also true when the guard is gone, because `_finish` just refills the same object. In production `Manager` calls `getResult()` and `storeResult()` calls it again. Without the guard, every second call would wait on the future, call `future.stop()` again, restart or stop the camera device again, and rewrite a result that consumers already hold. `CameraTask.storeResult` has no test at all, although the diff adds `validFrames` to the frame metadata written to disk. The DAQGeneric and laser tests do cover `storeResult` for their own classes.
- **Importance:** 3 — the one-shot guarantee is the heart of "the partial result is the final result", and nothing would fail if it broke.
- **Action:** fix
- **Solutions:**
  - **F1.1** Assert `FakeCameraDev.calls` (recorded but never read) and a future-call counter are unchanged after a second `getResult()`, and that `settlement()` and `frames()` are unchanged.
  - **F1.2** Add a `storeResult` test with a fake dirHandle, as in test_daqgeneric_result.py:254. It should check the written frames metadata, including the key set, and that it matches the legacy info plus `validFrames`.

### F2. Precise-timing partials never run end to end through the real DAQ result

- **Where:** test_camera_task_mock.py:61–90 (its own comment says "TriggerStart partials see no pulses"); camera_fakes.py:SyntheticDaq; Camera.py:834–850
- **Scope:** in-diff
- **Problem:** The pulse-gated settling is tested only against `SyntheticDaq`, a hand-built `TaskResultArray`. The one real-pipeline test in TriggerStart mode always sees an all-zero exposure trace, so no frame ever settles through `_ExposureEdges`. These are never checked against real output:
  - the `(channel, time)` layout assumed by `data[row, scanned:nSettled]`;
  - the real exposure channel's `settlement()` advancing in step with partial delivery;
  - the real `DAQGenericTask.settleSpecs()` feeding `settleSpecs()['frames']`.

  If the real layout or settlement bookkeeping differs from the fake, the unit tests stay green while precise-mode cameras either never settle frames or settle them wrongly. The PR text admits the camera is untested on hardware. The mock path could still cover this if the mock's exposure wave were built per chunk.
- **Importance:** 3 — the highest-risk new logic is validated only against a fake of its own input.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Make the mock exposure wave available per chunk so the TriggerStart integration test sees pulses. Then assert `settlement()['frames'] > 0` mid-run and that the partial frame times are a prefix of the final times.
  - **F2.2** Add a test that builds the DAQ side with the real `DAQGenericTask` accumulator (not `SyntheticDaq`) and feeds it a pulse trace chunk by chunk.

### F3. `partialResult()` racing or following `getResult()` is untested

- **Where:** Camera.py:773–787 (`_partialLock` in `getResult`), :798–811 (completion re-checks in `partialResult`)
- **Scope:** in-diff
- **Problem:** These mutants all pass: remove `_partialLock` from `getResult()`; make the non-blocking acquire blocking; drop the `_resultComplete` re-check inside the lock; drop the early return after completion. No test runs `partialResult()` from another thread while `getResult()` runs, or calls it after completion. `test_reader_does_not_wait_for_a_busy_result` covers only the result's own lock. A late reader-thread call would then run `_clearCaches` and `_setSettled` on an already-final result. The design says the reader is joined first, so this is defensive. It is still the only protection if that join ever slips, and nothing would show it.
- **Importance:** 2 — defensive paths, mostly guarded by the reader join.
- **Action:** fix
- **Solutions:**
  - **F3.1** One test that calls `partialResult()` after `getResult()` and asserts that the result object, its caches and its settlement are unchanged. A second test holds `_partialLock` from another thread and asserts that `partialResult()` returns without waiting.

### F4. Camera restart or stop after the final result is never asserted

- **Where:** Camera.py:788–791; camera_fakes.py:FakeCameraDev.calls
- **Scope:** outside-diff (the logic is old, but the diff reshaped the method around it)
- **Problem:** Mutant "always stop and restart the device" passes. Tests set `_dev_was_running = True` so the branch is never taken, and `FakeCameraDev.calls` is never read. The `_dev_needs_restart` or `not _dev_was_running` condition therefore has no coverage on either side.
- **Importance:** 2 — pre-existing behaviour, but the new early-return structure makes it easier to break.
- **Action:** log_friction
- **Solutions:**
  - **F4.1** Parametrize over the `_dev_was_running` and `_dev_needs_restart` combinations and assert `calls` (and that they happen once).

### F5. Partial frame times equal final times: checked once, in one mode, at one stride

- **Where:** test_camera_partial_results.py:259–278 (`test_partial_frame_times_are_final_times`), :69–94 (randomized chunk test)
- **Scope:** in-diff
- **Problem:** The property that justifies "settled means final" is that a partial's frame times are a prefix of the final times. It is asserted in a single test: precise mode only, a fixed stride of 111 samples, and every frame present from the start. The randomized chunk-schedule test, which also covers trigger-protocol start-high, checks the settled counts against `completePulses()`. That oracle restates the implementation's own rule (an off-edge is a drop of more than 0.5, `exd < -0.5`), while `frameTimes()` itself uses `exd < 0.5` for off times, so the oracle cannot show the rule is right. If the settling rule were too eager, a count match against the oracle would pass while the times changed after publication. No test checks times under random chunks, with late-arriving frames, or in trigger-protocol mode.
- **Importance:** 2 — the one property test exists and passes, and the rule is conservative, but coverage of the key invariant is thin.
- **Action:** fix
- **Solutions:**
  - **F5.1** Inside `test_settled_frames_follow_complete_pulses_across_chunks`, call `res.frameTimes()` on each snapshot and assert it equals the prefix of the final `frameTimes()`.

### F6. Replacing the DAQ result object during a partial is untested

- **Where:** Camera.py:942–954 (`_updatePartial`, `changed = daqResult is not self._daqResult`)
- **Scope:** in-diff
- **Problem:** Mutant `changed = False` passes. The branch that clears caches when the DAQ result object changes (for example from None to an array on a later partial) has no test. Every test passes the same object each time. Today the accumulators return one stable object, so the cost is low; if they ever do not, cached frame times, `asMetaArray()` and `info()` would stay stale.
- **Importance:** 1 — latent, and the current producers never trigger it.
- **Action:** ignore
- **Solutions:**
  - **F6.1** If wanted, a three-line test that swaps `daq.result` between two partial calls and checks `frameTimes()` is recomputed.

## Checked and fine

- Pulse straddling a chunk boundary, 1-sample chunks, never rescanning settled samples, start-high first sample, frames arriving after their pulses, camera-timestamp mode, no-DAQ mode, fixed frame count, no future yet: each has a test and a killed mutant.
- Final result compared to the frozen legacy result under two accessor orders, with and without caches filled during partials.
- Final frames that do not extend the partial give a new object and a logged warning.

Environment note: the documented default interpreter (acq4-torch) cannot import PyQt5.QtCore, so these tests do not run there. They pass in the acq4-gl env.
