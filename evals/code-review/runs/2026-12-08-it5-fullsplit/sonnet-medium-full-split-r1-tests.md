# Tests lens review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

Read: test_camera_partial_results.py, camera_fakes.py, legacy_camera_result.py, test_camera_task_mock.py, test_camera_task_gui.py (names), taskGUI.py diff. Coverage is strong overall: frozen-oracle comparison (`_checkSameAsLegacy`) over modes x accessor orders x partial-cache use, chunk-straddling pulses, no-rescan, late-arriving frames, fixed-count, lock-busy skip, non-prefix fallback, validFrames, settleSpecs. Gaps below.

### F1. Nothing checks that `_preciseTimingApplies()` agrees with the condition `frameTimes()` actually uses

- **Where:** acq4/devices/Camera/Camera.py:~825-835 (`_preciseTimingApplies`, `settleSpecs`, `_settledFrameCount`) vs `_computeFrameTimes` (~1030-1075); tests test_camera_partial_results.py `test_camera_timestamp_mode_settles_every_arrived_frame`, `test_settle_specs`
- **Scope:** in-diff
- **Problem:** The partial logic re-derives, from `camCmd` and `bufferedChannels`, whether frame times come from the exposure channel. `frameTimes()` decides from `camCmd` (trigger mode / triggerProtocol) and whether the DAQ result has an `exposure` column. Tests pin only four hand-picked combinations (PRECISE, TRIGGER_PROTOCOL, NORMAL, PRECISE without exposure buffered). No test compares the predicate to the `precise` flag `frameTimes()` returns across the combinations. If they diverge (for example a triggered camera whose exposure channel is buffered but recorded without a column, or a new trigger mode), frames settle on camera timestamps and are later re-timed from the exposure trace at the end. That changes settled values, and the fake-only suite would not notice.
- **Importance:** 3 — the central "settled means final" claim for cameras rests on a duplicated predicate that is only spot-checked.
- **Action:** fix
- **Solutions:**
  - **F1.1** Add a parametrized test over triggerMode x triggerProtocol x exposure buffered/recorded that asserts `_preciseTimingApplies()` equals the `precise` flag from the final `frameTimes()` when pulses exist.
  - **F1.2** Have both sites call one shared predicate, so the test becomes unnecessary.

### F2. The oracle for settled frame count mirrors the implementation's edge rule rather than `frameTimes()`; the "partial times equal final times" test is narrow

- **Where:** test_camera_partial_results.py `completePulses`, `test_partial_frame_times_are_final_times`; Camera.py `_ExposureEdges`
- **Scope:** in-diff
- **Problem:** `completePulses` re-implements the `_ExposureEdges` rule (off-edge = diff < -0.5). The legacy `frameTimes()` finds off times with `exd < 0.5`, a different rule, which the docstring calls "frameTimes()' edge rule". The count tests therefore cannot fail if the shared rule is wrong. The test that does compare against `frameTimes()` (`test_partial_frame_times_are_final_times`) runs only in PRECISE mode with all frames already arrived. It never runs in triggerProtocol mode, where sample 0 is prepended as an on-edge, and never with frames that arrive late. A settled frame whose time changes at the end (for example the startsHigh case with a partially seen first pulse) would pass every other test.
- **Importance:** 3 — the key invariant is checked by a mirror oracle except in one narrow case.
- **Action:** fix
- **Solutions:**
  - **F2.1** Parametrize `test_partial_frame_times_are_final_times` over triggerProtocol (startsHigh trace) and staggered frame arrival, and also compare `res.frameTimes()` of every partial against the final prefix there.

### F3. Real-pipeline precise-timing partials are not exercised

- **Where:** test_camera_task_mock.py `test_partials_are_settled_prefixes_of_the_final_result` (TriggerStart case)
- **Scope:** in-diff
- **Problem:** The test's own comment says the mock's exposure trace is fixed at the first chunk, so TriggerStart partials see no pulses. The assertions there only check prefix-ness of frames and no stronger property. The precise path (`_ExposureEdges` fed by real chunked DAQ results, in-place buffers, settlement counts from a real accumulator) is covered only by the synthetic DAQ fake. The PR admits no hardware run for cameras. A mismatch between real `TaskResultArray` semantics (settlement counts, `hasColumn`, `asarray` layout) and `SyntheticDaq` would go unnoticed.
- **Importance:** 2 — the fakes imitate the interface closely; the residual risk is real but acknowledged.
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Drive the mock's exposure channel with a real pulse train in the mock rig test, or feed `_ExposureEdges` from a real DAQ accumulator result.

### F4. getResult() racing with partialResult() on another thread is untested

- **Where:** Camera.py `getResult`/`partialResult` (`_partialLock`, `_resultComplete`); tests
- **Scope:** in-diff
- **Problem:** The only concurrency test holds the result's own lock (`test_reader_does_not_wait_for_a_busy_result`). Nothing exercises a partialResult() call overlapping getResult() (non-blocking acquire of `_partialLock`, the `_resultComplete` re-check, a partial returning the object while `_finish` runs). Also untested: getResult() when `_future.wait` fails or times out after partials were published, and abort mid-run followed by getResult().
- **Importance:** 2 — logic is small and the reasoning is simple, but this is the new thread-sensitive part.
- **Action:** log_friction
- **Solutions:**
  - **F4.1** Add a test with a thread calling `partialResult()` in a loop while `getResult()` runs, asserting every returned object is the final object and no frame count shrinks.
  - **F4.2** Add a test for `getResult()` after a failing/short `wait()` following published partials.
