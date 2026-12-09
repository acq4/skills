# Tests-lens review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Scope: Camera.py only. I read the Camera tests (`camera_fakes.py`, `test_camera_partial_results.py`, `test_camera_task_mock.py`, `test_camera_task_gui.py`, `legacy_camera_result.py`) and the real `FrameAcquisitionFuture`. I could not run the tests: the sandbox env fails at pytest-qt import (`PyQt5 has no attribute QtCore`). Findings come from reading.

What is well covered (so not raised):
- Settled-frame counts across random chunk boundaries, 1-sample chunks, pulses straddling a boundary, and `startsHigh`, checked against a from-scratch recomputation (`test_settled_frames_follow_complete_pulses_across_chunks`, `test_pulse_straddling...`).
- No rescanning of examined samples (`test_edge_detection_never_rescans_settled_samples`).
- Final result against a frozen legacy oracle, in 4 modes x 2 accessor orders x with/without partial caches.
- Partial `frameTimes()` against final times (PRECISE mode only; see F3).
- Busy-result lock skip, held-back frames, fixed frame count, no-DAQ, no-future, `settleSpecs`.
- Frame identity between the real future's `peekAtResult()` and `wait()` is exercised in Normal mode with MockCamera.

### F1. The precise-timing partial path is never tested against a real DAQ result, and the one integration test for it passes vacuously

- **Where:** acq4/devices/Camera/Camera.py:835-850 (`_settledFrameCount`), acq4/devices/Camera/tests/test_camera_task_mock.py (`test_partials_are_settled_prefixes_of_the_final_result[TriggerStart]`), acq4/devices/Camera/tests/camera_fakes.py (`SyntheticDaq`)
- **Scope:** in-diff
- **Problem:** `_settledFrameCount` depends on three facts about the real DAQ result: `hasColumn("Channel","exposure")`, the exposure row index, and `settlement().get("exposure", 0)`. Every precise-mode partial test uses `SyntheticDaq`, a hand-built stand-in whose settlement keys, row order and zero-filled unsettled samples are set by the test author. The only test that runs a real `Manager.Task` + NiDAQ accumulator in TriggerStart mode has a comment saying "partials see no pulses", so `settled` stays 0 in every snapshot. Its assertions (`len(frames)==settled>=prev`, `prev <= len(finalFrames)`) hold trivially, and the `prev > 0` check is only made for Normal. If the real accumulator keyed a DI channel's settlement differently, or only settled it at the end, triggered-camera frames would silently be held until the final result. Every test would still pass, and the feature would be dead for exactly the mode that needs the exposure gating. The PR notes camera on real hardware is unverified, so this is the only automated link between the camera and the real accumulator.
- **Importance:** 4 — the core new behaviour for triggered cameras has no test that touches the real settlement bookkeeping
- **Action:** fix
- **Solutions:**
  - **F1.1** Make the mock exposure wave produce pulses that exist in the first chunk (or drive the real `ResultAccumulator`/`TaskResultArray` from a canned exposure trace), and assert `prev > 0` and settled <= complete pulses for TriggerStart.
  - **F1.2** Add a contract test that builds the actual DAQGeneric result for an `exposure` DI channel and asserts `settlement()` contains `'exposure'` and `listColumns('Channel')` contains it. `SyntheticDaq` can then be trusted to mirror it.

### F2. Reader-thread versus consumer concurrency is only tested for one interleaving

- **Where:** acq4/devices/Camera/Camera.py:797-818 (`partialResult`), :780-785 (`getResult` swap under `_partialLock`), :930-942 (`_updatePartial`)
- **Scope:** in-diff
- **Problem:** The design promises that the reader thread never waits and that partials race safely with docks and with `getResult()`. The tests cover one case: the result lock held by a second thread (`test_reader_does_not_wait_for_a_busy_result`). Nothing exercises:
  - `partialResult()` returning while `getResult()` holds `_partialLock` (the `acquire(blocking=False)` miss returns `self.resultObj`, which may still be the old object or `None`);
  - a reader thread hammering `partialResult()` while another thread calls `frames()`, `frameTimes()` or `asMetaArray()` on the live object, where `_clearCaches` could race a half-built cache;
  - `getResult()` starting while a late partial is in flight.
  A regression here (for example dropping the `tryLock`, or clearing caches outside the lock) would pass all current tests.
- **Importance:** 3 — plausible deadlock or torn-cache regressions go unnoticed
- **Action:** fix
- **Solutions:**
  - **F2.1** Add one threaded stress test: a reader loop calling `partialResult()` with advancing `SyntheticDaq` and arriving frames, a consumer loop calling `frameTimes()`/`asMetaArray()` and checking `len(times)==arr.shape[0]`, then `getResult()` and a final-vs-legacy check.
  - **F2.2** Add a test that holds `_partialLock` and asserts `partialResult()` returns promptly without raising.

### F3. Partial frame times equal final times is verified for PRECISE only, and the expected counts come from a reimplementation of the production rule

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py (`test_partial_frame_times_are_final_times`, `completePulses`); Camera.py:865-905 (`_ExposureEdges`)
- **Scope:** in-diff
- **Problem:**
  - The load-bearing claim "settled means final" for frame times is checked only for `PRECISE`. The `triggerProtocol` / `startsHigh` branch has special handling both in `_ExposureEdges` (sample 0 as an on-edge) and in `_computeFrameTimes` (prepending `timeVals[0]`). Under `usePartialCaches` the partial `frameTimes()` is computed but never compared with the final times there. A mismatch in how the two code paths treat sample 0 would leave settled-count tests and the legacy final comparison green while published frame times changed.
  - `completePulses()` in the test file is a second hand-written copy of the same edge rule, so shared misreadings of the rule would not be caught. Its off-edge rule (`< -0.5`) also differs from the `exd < 0.5` that `_computeFrameTimes` uses for `offTimes`, although the `_ExposureEdges` docstring says it follows "frameTimes()' edge rule". This is harmless today because `offTimes` only feeds unused `txLen`/`expLen`, but no test pins that equivalence.
- **Importance:** 3 — the incremental edge scan and the one-shot `frameTimes()` are meant to agree and are only compared in one of two modes
- **Action:** fix
- **Solutions:**
  - **F3.1** Parametrize `test_partial_frame_times_are_final_times` over `PRECISE` and `TRIGGER_PROTOCOL` (with `startsHigh` trace), and also assert `res.info()['preciseTiming']` matches.
  - **F3.2** Add a property test comparing `_ExposureEdges.completePulses()` after arbitrary chunking with the number of complete pulses found by running the legacy `frameTimes()` code on the same settled prefix.

### F4. The camera fallback that returns a different object than the partial is tested as intended behaviour, contradicting the PR's stated loud-failure contract

- **Where:** Camera.py:773-785 (`getResult`, "do not extend" branch); acq4/devices/Camera/tests/test_camera_partial_results.py (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`)
- **Scope:** in-diff
- **Problem:** The stated intent is "`getResult()` logs and raises instead of returning a different object". The camera path logs a warning and returns a new object, and the test asserts exactly that. Consumers (TaskRunner docks, analysis modules) that received the earlier partial object keep a stale result with different frames. The test cements a silent divergence between the camera and the DAQ contract. Either the contract text or the behaviour is wrong, and nothing in the tests flags the inconsistency.
- **Importance:** 3 — a documented invariant ("the partial is the final object") has a tested silent exception
- **Action:** ask_human
- **Solutions:**
  - **F4.1** Decide the intended behaviour. If it should raise like the DAQ path, change the code and the test; if the new-object fallback is deliberate, say so in the PR text and have the TaskRunner handle the replaced object.

### F5. Test modules silence all RuntimeWarnings, masking warnings the new live path makes routine

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py (`_quietMeans`), test_camera_task_mock.py (`_quietMeans`), test_camera_task_gui.py (inline `simplefilter`)
- **Scope:** in-diff
- **Problem:** The autouse fixtures ignore every RuntimeWarning "because frameTimes() always did". With partials, the empty-slice and divide-by-zero cases are now reachable on every early update. For example, one settled frame with one on-edge gives `(times[-1]-times[0])/(len(times)-1)` = 0/0, so a nan `framePeriod` and a warning per live update. The blanket filter hides this, and would equally hide any new numpy warning from the partial code. The project rule is that test output must be pristine rather than silenced.
- **Importance:** 2 — hides real noise from the new code path
- **Action:** log_friction
- **Solutions:**
  - **F5.1** Narrow the filter to the specific legacy messages (`Mean of empty slice`, `invalid value encountered in scalar divide`), or guard the single-frame case in `_computeFrameTimes` and drop the filter.

### F6. `storeResult` and the zero-frame `validFrames` case are untested

- **Where:** Camera.py:852-862 (`storeResult`), :970-980 (`info`)
- **Scope:** in-diff
- **Problem:**
  - `info()` now adds `validFrames`, and `storeResult` writes `result.info()` to disk with the frames file, so every stored camera recording gains a new key. No test calls `CameraTask.storeResult`, so the on-disk format change and that `getResult()` is idempotent before storing are unchecked.
  - The PR says every result records `validFrames`, but `info()` returns `{}` for a zero-frame result, and `test_final_matches_legacy` asserts `info() == {}` there. That is consistent with legacy, but it means "always records validFrames" is false for the empty case, and a consumer reading `validFrames` must special-case it. No test states this either way as a deliberate decision.
- **Importance:** 2 — small format change on disk and an unpinned edge case
- **Action:** fix
- **Solutions:**
  - **F6.1** Add a `storeResult` test against a temp dir handle that checks the stored frames info (including `validFrames`) and the final array equal the legacy ones.
  - **F6.2** Pin the zero-frame behaviour in a test (or add `validFrames: 0`) and update the PR text to match.

### F7. Live-image autoRange behaviour is untested

- **Where:** acq4/devices/Camera/taskGUI.py (`_showLiveImage`, `_liveImageShown`, `handleResult` reset)
- **Scope:** in-diff
- **Problem:** GUI tests assert which frame is shown, but not that autoRange is applied only on the first live image of a run and re-armed after the final result. `_recordSetImage` captures kwargs but only the final-display test checks them (`kw == {}`). A regression that autoranges (view jumps) on every partial, or never, would pass.
- **Importance:** 1 — cosmetic
- **Action:** ignore
- **Solutions:**
  - **F7.1** Use `_recordSetImage` to assert `autoRange` is True, then False, across two partials, and True again for the next run's first partial.
