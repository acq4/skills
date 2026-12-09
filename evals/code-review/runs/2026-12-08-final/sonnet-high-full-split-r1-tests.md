# Tests lens review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Read: Camera.py diff, test_camera_partial_results.py, camera_fakes.py, legacy_camera_result.py, test_camera_task_mock.py, test_camera_task_gui.py (names), partial_results.py. Tests were not run; this is a read-only review.

Overall: the camera tests are strong on the main contract (final equals frozen legacy for four modes and two accessor orders, with and without partial caches; settled frames follow complete pulses across random chunkings; no rescans; busy-result skip). The gaps are in what the synthetic harness cannot reach and in two places where a test pins behaviour that disagrees with the stated intent.

### F1. A test pins "return a different object" when the final frames do not extend the partial, contradicting the stated "raise" contract

- **Where:** acq4/devices/Camera/Camera.py:773–781; acq4/devices/Camera/tests/test_camera_partial_results.py `test_final_frames_that_do_not_extend_the_partial_give_a_new_object`
- **Scope:** in-diff
- **Problem:** The stated intent is that if settled values, layout or dtype disagree with the final data, `getResult()` "logs and raises instead of returning a different object". For cameras, `getResult()` logs a warning and returns a brand-new `CameraTaskResult`, and the test asserts exactly that (`final is not partial`, `'do not extend' in caplog.text`). If the raise behaviour is what is wanted, no test would catch the camera path silently handing consumers (docks, analysis modules holding the published partial) an object whose frames differ from what they displayed. If the new-object behaviour is deliberate, the test encodes an undocumented exception to the contract. The test also covers only one non-prefix shape (same length+1, different frame objects). It does not cover final frames that are shorter than the settled count, and does not check what a handler holding the old partial sees afterwards.
- **Importance:** 4 — a stated safety property (loud failure) is untested for cameras and the one test asserts the opposite.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Decide the camera contract. If "raise", change the code to raise and flip the test. Also add a shorter-final case.
  - **F1.2** If "new object", state it in the intent and docstring, and add a test for the shorter-final case and for the old partial object staying unchanged.

### F2. The precise-timing (exposure-gated) path is only tested against `SyntheticDaq`, never against the real DAQ accumulator

- **Where:** acq4/devices/Camera/Camera.py:839–862 (`_settledFrameCount`, `settlement().get("exposure", 0)`); acq4/devices/Camera/tests/camera_fakes.py `SyntheticDaq`; acq4/devices/Camera/tests/test_camera_task_mock.py `test_partials_are_settled_prefixes_of_the_final_result` (comment: the mock's TriggerStart partials see no pulses)
- **Scope:** in-diff
- **Problem:** The only integration test with a real `Manager.Task` + real result accumulator in TriggerStart mode sees no pulses, so it only proves that nothing settles. Everything about gating on real DAQ output is trusted to the fake: that the key `'exposure'` is what the accumulator's `settlement()` reports, that the row of `listColumns("Channel")` matches the data row, that settled prefixes read via `asarray()` are the values the final frameTimes() sees (including downsampled/fractional DI values), and that exposure settles at the cadence the fake assumes. `settlement().get("exposure", 0)` returns 0 for any missing key, so a mismatch would show up as "frames never settle until the end", with no failure and every unit test green. The fake also sets 'trigger' and 'exposure' settled together and leaves unsettled samples 0, which may not match the real accumulator.
- **Importance:** 3 — the headline camera behaviour has no test that would fail if the fake and the real accumulator disagree.
- **Action:** fix
- **Solutions:**
  - **F2.1** Give the mock rig (or `WaveDAQ`) a time-progressive exposure trace so TriggerStart partials see pulses, and assert settled frames are a non-empty prefix whose frameTimes equal the final times.
  - **F2.2** Add a contract test that feeds a real `ResultAccumulator` partial through `_settledFrameCount` with a known pulse train, including a downsampled exposure channel.

### F3. Partial frame times are compared with final times only in one narrow configuration

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py `test_partial_frame_times_are_final_times`
- **Scope:** in-diff
- **Problem:** The core invariant "a settled frame's published time is its final time" is checked only for PRECISE mode, with exactly as many frames as pulses, all frames arrived up front, and a fixed stride. It is not checked for triggerProtocol (sample 0 high, the synthesized first on-edge), for the final result having extra frames beyond the pulses (their times are extrapolated by frame period), for fewer frames than pulses, or for frames arriving late. `test_final_matches_legacy` covers the final result against legacy and the settle count in the chunk-schedule test covers counts, but nothing compares the intermediate times of those variants with the final times. Adjacent weakness: an autouse fixture suppresses every RuntimeWarning in the module, so a new empty-slice or 0/0 warning arising from `frameTimes()` on tiny settled sets (one frame, one pulse) would not surface.
- **Importance:** 3 — the invariant the feature is built on is checked in one corner.
- **Action:** fix
- **Solutions:**
  - **F3.1** Parametrize `test_partial_frame_times_are_final_times` over mode (precise, triggerProtocol), extra frames, fewer frames than pulses and late frame arrival, and check `res.frameTimes()` at every step against the final times.
  - **F3.2** Narrow the warning filter to the specific known warning and assert no others.

### F4. The edge-rule oracle in the test mirrors the implementation; nothing compares the incremental detector with `frameTimes()` itself

- **Where:** Camera.py:865–905 (`_ExposureEdges`, docstring says it uses frameTimes()' rule); `_computeFrameTimes` still takes off times with `exd < 0.5`; tests `completePulses` helper
- **Scope:** in-diff
- **Problem:** `completePulses` in the test is a from-scratch copy of the same on/off rule the code uses, so it checks incremental versus batch within one rule, not that the rule agrees with `frameTimes()`. The rules actually differ: `frameTimes()` uses `exd < 0.5` for off-edges and `_ExposureEdges` uses `exd < -0.5`. This is harmless today only because `txLen`/`expLen` are computed from off times and never used, so the disagreement is not observable. If that code is later used, nothing tests that the settle decision and the time computation see the same pulses. Traces in tests are strictly binary 0/1; analog or fractional exposure values (AI channel, mean-downsampled DI, ramps producing several on-edges after int32 truncation) are never tried.
- **Importance:** 2 — latent coupling; add a direct agreement test.
- **Action:** fix
- **Solutions:**
  - **F4.1** Add a test asserting the on-edge indices from `_ExposureEdges` equal those `frameTimes()` derives (via `precise` onTimes) for binary and analog/fractional traces.
  - **F4.2** Correct the `_ExposureEdges` docstring or align the off-edge rule with `frameTimes()`.

### F5. No test exercises `partialResult()` racing `getResult()`, or contention on `_partialLock`

- **Where:** Camera.py:764–791 (`getResult` under `_partialLock`), 793–815 (`partialResult` with non-blocking acquire)
- **Scope:** in-diff
- **Problem:** The only concurrency test holds `res.lock`. The `_partialLock` path (`acquire(blocking=False)` failing and returning `self.resultObj`, which may be `None` before the first partial) has no test, nor does the `_resultComplete` flip between the check and the lock. The tests call `partialResult()` and `getResult()` strictly sequentially. A regression that held `_partialLock` across the camera wait (the comment promises it never is), or that let a late partial mutate the result after `_finish()`, would pass the suite. The "returns None while contended before any result exists" case is also untested, along with whether consumers cope with a None.
- **Importance:** 3 — the thread-safety guarantees are comments, not tests.
- **Action:** fix
- **Solutions:**
  - **F5.1** Add a test that holds `_partialLock` from another thread and asserts `partialResult()` returns promptly (`None` or the existing object), and one that runs `partialResult()` in a loop on a thread while `getResult()` completes, asserting the final object is complete and unmodified afterwards.

### F6. Partial results before the first DAQ chunk (`daqResult` None) and camera-only tasks are untested at the task level

- **Where:** Camera.py:793–815, 839–842 (`daqResult is None` branches)
- **Scope:** in-diff
- **Problem:** `SyntheticDaq.partialResult()` always returns a result, and `NoDaq` is used only with `bufferedChannels = []`. The case "DAQ channels exist but `DAQGenericTask.partialResult()` returns None for now" (precise mode returns 0 settled, normal mode settles arrived frames; then the DAQ result arrives and `_updatePartial` swaps it in) is not covered. Neither is a camera-only task (no buffered channels) run through `Manager.Task` to show it yields no partials and an unchanged final result; the mock rig always records an exposure channel.
- **Importance:** 2 — small, easily reached branches.
- **Action:** fix
- **Solutions:**
  - **F6.1** Add a fake whose `partialResult()` returns None for the first N calls, then a result; assert frames settle correctly in both modes and `daqResult()` appears later. Add a camera-only mock-rig case.

### F7. Empty final results lack `validFrames`, and the test pins that

- **Where:** Camera.py:967–978 (`info()` returns `{}` for zero frames); test `_checkSameAsLegacy` (`a.pop('validFrames', None) == (len(old.frames()) if b else None)`)
- **Scope:** in-diff
- **Problem:** The stated intent says every result records `validFrames`. A zero-frame result (including a partial before any frame settles) returns `{}` with no `validFrames`, and the comparison helper explicitly accepts its absence. A consumer cannot tell "0 valid frames" from "no metadata". The test treats the legacy `{}` as the oracle, which preserves the old behaviour but not the new metadata promise.
- **Importance:** 2 — minor inconsistency; at most worth a decision.
- **Action:** ask_human
- **Solutions:**
  - **F7.1** Return `{'validFrames': 0, ...}` for empty results and update the helper to require it.
  - **F7.2** Document that `validFrames` is absent when there are no frames and keep the test.
