# Tests lens review: acq4/devices/Camera/Camera.py (base 175c16bf4..head 8fe76c610)

Scope: `acq4/devices/Camera/Camera.py`, judged by whether the tests would catch it breaking.

Read: `Camera/tests/test_camera_partial_results.py`, `camera_fakes.py`, `legacy_camera_result.py`, `test_camera_task_mock.py`, `test_camera_task_gui.py`, and the camera lines of the TaskRunner test. I could not run the suite: the environment's PyQt5/pytest-qt import fails (`module 'PyQt5' has no attribute 'QtCore'`). Everything below comes from reading the tests against the code.

Overall: the core behaviours are well covered. These have a test that would fail without them:
- chunked and straddling pulse settlement
- a frozen-oracle comparison of the final result against the legacy result, in four modes and two accessor orders, with and without warmed partial caches
- partial frame times being a prefix of the final times
- the no-DAQ and no-future cases
- fixed frame count
- the non-extending-frames fallback
- the busy-result skip

The gaps below are mostly paths that are meant to agree but that no test compares.

### F1. A settled-frames mismatch at getResult() is tested as warn-and-replace, but the stated intent is log-and-raise

- **Where:** acq4/devices/Camera/Camera.py:776-783; acq4/devices/Camera/tests/test_camera_partial_results.py `test_final_frames_that_do_not_extend_the_partial_give_a_new_object`
- **Scope:** in-diff
- **Problem:** The stated intent says that if settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object". The camera code logs a warning and returns a new object. The test then pins that behaviour (`final is not partial`, `'do not extend' in caplog.text`). Consumers who already received the partial object keep frames that the final result does not contain, and nothing fails. If the intent is right, the camera path contradicts it and the test locks the contradiction in. If the camera is meant to be an exception, no test or comment says why.
- **Importance:** 3 — the test enforces the opposite of the documented guarantee, so the divergence will survive review.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Raise after logging and change the test to expect the exception, matching the DAQ devices.
  - **F1.2** Keep the fallback, but document it as a deliberate exception and make the test name and assertion say so.

### F2. Nothing compares the two "does precise timing apply" predicates, or checks them through a real configured task

- **Where:** acq4/devices/Camera/Camera.py:833-837 (`_preciseTimingApplies`) against Camera.py `_computeFrameTimes` (the `triggerMode == "Normal" and not triggerProtocol` branch and `daqResult.hasColumn("Channel","exposure")`); acq4/devices/Camera/tests/camera_fakes.py `makeTask`; acq4/devices/Camera/tests/test_camera_task_mock.py
- **Scope:** in-diff
- **Problem:** The settle logic decides from `triggerMode`, `triggerProtocol` and `"exposure" in self.bufferedChannels`. `frameTimes()` decides from the same two camera settings plus whether the DAQ result has an exposure column. If the two ever disagree, partial frames are published as settled with camera timestamps while the final times come from the exposure trace. That violates "settled means final" with no failing test.
  - `makeTask` hand-sets `bufferedChannels` and `_resultAcc`. It never goes through `configure()`/`createChannels`, which is where `bufferedChannels` is really built.
  - The one real-DAQ test says "the mock's exposure trace is fixed at the first chunk, so TriggerStart partials see no pulses". It asserts nothing in precise mode beyond ordering, and the `prev > 0` check applies to Normal only. So precise-timing partials driven by real chunked DAQ output are covered only through `SyntheticDaq`, which is itself a hand-written stand-in.
- **Importance:** 3 — a plausible silent regression, and the intent's rig notes list camera on real hardware as unverified.
- **Action:** fix
- **Solutions:**
  - **F2.1** Add a parametrized test over (triggerMode, triggerProtocol, exposure recorded or not). It builds a final result with real pulses and asserts `task._preciseTimingApplies() == final.frameTimes()[1]`. Also assert `settleSpecs()['frames']` is the exposure delay exactly when `precise` is true.
  - **F2.2** Make the mock trace advance per chunk so a TriggerStart integration test can assert non-zero settled frames mid-run.

### F3. Partial frame times are checked against the final times only for the clean, non-triggerProtocol case

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py `test_partial_frame_times_are_final_times` and `test_final_matches_legacy`
- **Scope:** in-diff
- **Problem:** `test_partial_frame_times_are_final_times` uses PRECISE only, with exactly `len(PULSES)` frames that all arrive up front. The triggerProtocol path synthesizes an on-edge at sample 0 (`timeVals[0]`), and `_ExposureEdges(startsHigh=True)` mirrors it. That path is checked against the "complete pulses" reference count, but a partial `frameTimes()` is never compared with the final prefix. The same holds for frames arriving gradually, and for extra frames beyond the pulse count, whose times come from the average frame rate and so depend on the last on-time. `test_final_matches_legacy` with `usePartialCaches=True` fills the caches on partials but only compares the final result. A change to how the edge count maps to settled frames could pass every test while publishing times that later change.
- **Importance:** 3 — this is the central "settled means final" claim, tested on one input family.
- **Action:** fix
- **Solutions:**
  - **F3.1** Parametrize the prefix test over `mode` (precise, triggerProtocol), over frame counts below, equal to, and above the pulse count, and over gradual arrival, asserting `partial_times == final_times[:settled]` for every partial.

### F4. The `_exposureEdges` docstring misstates frameTimes()' off-edge rule, and the oracle copies the new rule instead of checking against frameTimes

- **Where:** acq4/devices/Camera/Camera.py:866-871 (docstring), the `_computeFrameTimes` off-edge line `np.argwhere(exd < 0.5)`, and the helper `completePulses` in the test file
- **Scope:** in-diff
- **Problem:** The docstring says frameTimes() treats an off-edge as a drop of more than 0.5. The real code selects `exd < 0.5`, which is almost every sample that is not a rising edge. Today that cannot matter, because `offTimes` only feeds the unused `txLen`/`expLen` means. The test's `completePulses` helper reimplements the new `-0.5` rule from scratch, so it agrees with the implementation by construction. If `frameTimes()` ever uses `offTimes` for times, no test ties "frame settles at its falling edge" to what `frameTimes()` actually reads.
- **Importance:** 2 — harmless now, but the stated rule and the tested rule are both unverified against the code they claim to mirror.
- **Action:** fix
- **Solutions:**
  - **F4.1** Correct the docstring to say only the on-edge rule is shared, and why the off-edge rule differs.
  - **F4.2** Make the pulse-count oracle independent of the implementation by deriving it from `frameTimes()` output on a partial. For example, find the largest k whose times equal the final times at the current settlement.

### F5. getResult() racing a reader-thread partialResult() is not tested

- **Where:** acq4/devices/Camera/Camera.py:765-790 (`getResult`), 793-815 (`partialResult`: `_partialLock` non-blocking acquire, `_resultComplete` double-checked)
- **Scope:** in-diff
- **Problem:** The locking exists for concurrency, but every camera test is single-threaded. The only threaded test, `test_reader_does_not_wait_for_a_busy_result`, holds `res.lock`, not `_partialLock`. Nothing exercises:
  - a partial arriving while `getResult()` holds `_partialLock`
  - a partial arriving just after `_resultComplete` is set
  - a partial started before `getResult()` finishes
  A regression there (blocking acquire, or the complete check dropped) would deadlock or hand back a half-updated object, and only under load.
- **Importance:** 2 — a rare timing window, but the lock design is the risky part of this change and the thread-safety claim is untested.
- **Action:** fix
- **Solutions:**
  - **F5.1** Add a test that holds `_partialLock` from a second thread and asserts `partialResult()` returns promptly without mutating the result. Add one that calls `getResult()` while a thread loops `partialResult()` and asserts the final object is complete and equal to the oracle.

### F6. `_updatePartial` identity-change and failed-exposure paths are untested

- **Where:** acq4/devices/Camera/Camera.py:938-950 (`_updatePartial`: `changed = daqResult is not self._daqResult`), 842-857 (`_settledFrameCount` caching `_exposureEdges` and the row index)
- **Scope:** in-diff
- **Problem:**
  - `SyntheticDaq` always returns the same result object, so the "DAQ result object changed, so clear caches" branch never runs.
  - `_exposureEdges` caches the exposure row index and scan position for the life of the task. No test makes `partialResult()` return a different array mid-run, or makes the exposure channel's settlement stall (a failed DAQ channel) while frames arrive, and then checks that `getResult()` still completes correctly.
  - The spec says a failed channel is finished by the final computation, so that interaction is the realistic one.
- **Importance:** 2 — a plausible failure mode with a simple test.
- **Action:** fix
- **Solutions:**
  - **F6.1** Add a test where the DAQ stand-in returns a fresh result object part-way through, and one where exposure settlement stays at 0 while frames arrive. Assert settled frames stay at 0, then equal the arrived frames and match the legacy result after `getResult()`.

### F7. getResult() idempotence and the camera restart or stop side effects are never asserted

- **Where:** acq4/devices/Camera/Camera.py:786-790 (the `_dev_needs_restart or not _dev_was_running` block now sits after the `_resultComplete` guard); acq4/devices/Camera/tests/camera_fakes.py `FakeCameraDev.calls`
- **Scope:** in-diff
- **Problem:** `FakeCameraDev` records `stop`/`start` calls, but no test reads `calls`, and `makeTask` sets `_dev_was_running = True` and `_dev_needs_restart = False` so the block is skipped. The guard changed from `resultObj is None` to `_resultComplete`. A second `getResult()` (as `storeResult` makes) would restart the camera twice if that guard were wrong. Only the MockCamera test reaches the stop branch, and it does not count calls.
- **Importance:** 2 — a one-line fix to the fake's usage covers it.
- **Action:** fix
- **Solutions:**
  - **F7.1** Parametrize over `(needs_restart, was_running)` with `partialResult()` first and `getResult()` called twice, and assert `dev.calls` has exactly one `stop` (and one `start` when `was_running`).

### F8. Hidden RuntimeWarnings in partial frameTimes()

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py and test_camera_task_mock.py, the autouse `_quietMeans` fixture
- **Scope:** in-diff
- **Problem:** `frameTimes()` takes means of empty slices (`expLen`) whenever a partial has only one on-edge. Previously this ran once at the end. It can now run on every partial, in the reader path or the dock, so a RuntimeWarning could repeat during a real run. Both test files blanket-ignore RuntimeWarning, so test output stays clean while the warning is unobserved.
- **Importance:** 1 — a pre-existing quirk, now hit more often.
- **Action:** log_friction
- **Solutions:**
  - **F8.1** Use the same unused-value cleanup as the legacy code, or assert the warning count once in a dedicated test instead of silencing it everywhere.

### F9. Camera dock live-image details and the validFrames stored in info are untested

- **Where:** acq4/devices/Camera/taskGUI.py:117-137 (`_liveImageKey` de-duplication, `autoRange=not self._liveImageShown`, reset in `handleResult`); Camera.py `info()` / `storeResult`
- **Scope:** in-diff
- **Problem:**
  - The GUI tests check which frame is shown and that a final result cancels the pending live image. They do not check that an unchanged `(id, settled)` key skips resubmission, that only the first live image autoranges, or that `_liveImageShown` resets so the next run autoranges again. The only `setImage` capture is on the final path, where `kw == {}` is asserted.
  - `validFrames` is added to `info()` and so to the stored frame file's info. The legacy-oracle test strips it before comparing, and no test checks it in what `storeResult` writes.
- **Importance:** 1 — cosmetic or metadata behaviour with a low chance of unnoticed breakage.
- **Action:** ignore
- **Solutions:**
  - **F9.1** If desired, record the `setImage` kwargs across two partials and one final in the GUI test, and give `storeResult` a fake directory handle like the DAQGeneric tests do.
