# Tests lens: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Overall the camera change has thorough tests. `acq4/devices/Camera/tests/test_camera_partial_results.py` covers:
- settled-frame counts across random chunk schedules, including 1-sample chunks and boundaries on pulse edges
- a pulse that straddles a chunk boundary
- never rescanning samples already examined
- late-arriving frames
- camera-timestamp mode
- no DAQ, and no future yet
- fixed frame count
- settleSpecs
- the final result compared with a frozen legacy oracle, in both call orders, with and without partial caches filled
- the tryLock skip path
- the non-prefix fallback
- a directly constructed result

`test_camera_task_mock.py` runs the path end to end on the mock driver. The gaps below are what remains.

### F1. Precise-timing frame settlement is never exercised against a real DAQ partial result

- **Where:** acq4/devices/Camera/Camera.py:840–850 (`_settledFrameCount`); acq4/devices/Camera/tests/test_camera_task_mock.py:63–90; acq4/devices/Camera/tests/camera_fakes.py:71–110
- **Scope:** in-diff
- **Problem:** In precise mode, frames settle only when `_settledFrameCount` finds three things in the DAQ partial result:
  - an `'exposure'` row, located through `listColumns("Channel")`
  - a settlement entry keyed `'exposure'`, read with `.get("exposure", 0)`
  - recorded data that `astype(np.int32)` turns into edges

  Every test of this path runs against `SyntheticDaq`, a fake built to match these assumptions. The one integration test that uses the real DAQGeneric/NiDAQ accumulator, `test_partials_are_settled_prefixes_of_the_final_result[TriggerStart]`, asserts `prev > 0` only for `Normal`. Its comment says the mock's exposure trace shows no pulses in partials. So nothing ties the real accumulator's settlement keys (today `col.name` in `resultAccumulator.py:144`), its row layout or its DI dtype to the camera's lookup.

  If any of these drifts, for example settlement keyed by DAQ channel path, or the exposure row renamed or dropped from partials, the `.get(..., 0)` default quietly returns 0. Precise-mode cameras would then publish zero settled frames for the whole run, and every test still passes. The PR says the camera is untested on hardware, so this is the only safety net.
- **Importance:** 3 — the live-update feature fails silently for triggered cameras, with no test that would notice.
- **Action:** fix
- **Solutions:**
  - **F1.1** Make the mock exposure line pulse in step with the frames during the run, so the integration test can assert `prev > 0` for `TriggerStart` too.
  - **F1.2** At least, assert in the mock test that the camera task's DAQ partial result has an `'exposure'` column and a `settlement()['exposure']` that grows across partials.

### F2. Only one test checks the real invariant (settled frame times equal final times), and it covers only one mode

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py:257–274 (`test_partial_frame_times_are_final_times`), 30–43 (`completePulses`); acq4/devices/Camera/Camera.py:866–871, 1044–1046
- **Scope:** in-diff
- **Problem:** The PR's promise is "settled means final": a frame counts as settled only once its `frameTimes()` value can no longer change. The count tests check `_ExposureEdges` against `completePulses`, a helper that copies the implementation's own edge rule (on-edge `> 0.5`, off-edge `< -0.5`). That rule does not come from `frameTimes()`, which computes `offTimes` with `exd < 0.5`. The `_ExposureEdges` docstring wrongly claims to use `frameTimes()`' rule. Those tests therefore check the code against a copy of itself.

  Only `test_partial_frame_times_are_final_times` compares partial times with final times. It runs only in `PRECISE` mode, with every frame present from the start and a fixed step of 111 samples. Three cases never get a partial-to-final comparison:
  - `triggerProtocol`, where sample 0 counts as an on-edge, read from the partial array's `ex[0]`
  - `Normal` with exposure recorded, where times are relative to frame 0
  - frames arriving out of step with pulses

  A change to `frameTimes()` or to the edge rule could let a partial publish times that the final result later rewrites, and no test would catch it.
- **Importance:** 3 — the core correctness claim for cameras rests on one narrow test.
- **Action:** fix
- **Solutions:**
  - **F2.1** Parametrize `test_partial_frame_times_are_final_times` over precise, triggerProtocol and normal. Drive it with `chunkSchedule(seed)` and staggered frame arrivals, as `test_settled_frames_follow_complete_pulses_across_chunks` does. Assert that each partial's `frameTimes()` is a prefix of the final times.
  - **F2.2** Fix the `_ExposureEdges` docstring so it no longer claims to mirror `frameTimes()`' off-edge rule.

### F3. A precise-mode partial built before the DAQ partial exists is untested

- **Where:** acq4/devices/Camera/Camera.py:810–814, 843–844
- **Scope:** in-diff
- **Problem:** `partialResult()` can create the `CameraTaskResult` with `daqResult=None` and later replace it through `_updatePartial`. In that state `_settledFrameCount` returns 0, and `_ExposureEdges` is built lazily from whichever DAQ result comes first. Tests cover a missing DAQ only with `NoDaq` in `NORMAL` mode. No test covers the precise path going from None to a real DAQ result: the row index cached on first sight, the cache clearing on the change to `daqResult`, and the count then advancing.
- **Importance:** 2 — a narrow startup window, but a cheap test.
- **Action:** fix
- **Solutions:**
  - **F3.1** Add a test where the fake DAQ returns None for the first `partialResult()` call and then a `SyntheticDaq` result. Assert 0 settled frames, then counts that match `completePulses`.

### F4. Concurrent getResult() and partialResult() are untested

- **Where:** acq4/devices/Camera/Camera.py:774–785, 800–818
- **Scope:** in-diff
- **Problem:** `partialResult()` uses a non-blocking `_partialLock.acquire` plus re-checks of `_resultComplete`, so it does not wait while `getResult()` finishes the result. The tests call the two only one after the other. Two regressions would go unnoticed:
  - a blocking acquire, which would make the DAQ reader wait on `getResult()`
  - a partial update landing after `_finish`, for example if the `_resultComplete` re-check inside the lock were dropped

  Either could stall the reader or move a completed result back to partial counts.
- **Importance:** 2 — the threading contract is documented but not enforced by any test.
- **Action:** fix
- **Solutions:**
  - **F4.1** Hold `task._partialLock` from another thread and assert that `partialResult()` returns at once with the current object. Then, after `getResult()`, assert that further `partialResult()` calls leave `settlement()` and `isComplete()` unchanged.
