# Tests lens: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Tests I read: `acq4/devices/Camera/tests/test_camera_partial_results.py`, `test_camera_task_mock.py`, `camera_fakes.py`, `legacy_camera_result.py`. Coverage is strong overall. `_ExposureEdges` is checked against a from-scratch oracle over random chunk schedules, including 1-sample and edge-aligned chunks, the startsHigh case, a check that settled samples are never rescanned, and a pulse straddling a chunk boundary. The final result is compared to a frozen legacy oracle in two accessor orders, with and without partial caches filled. Also covered: the fixed-count, no-DAQ and no-future paths, the busy-lock skip, the non-prefix fallback, and `settleSpecs`. The gaps below are what remains.

### F1. Nothing checks that a partial's frame times, array and MetaArray equal the matching prefix of the final result, except in one mode

- **Where:** acq4/devices/Camera/Camera.py:933–948 (`_updatePartial`), 1008–1090 (`frameTimes`/`_computeFrameTimes`), 984–1001 (`asMetaArray`); tests: test_camera_partial_results.py `test_partial_frame_times_are_final_times`, `test_final_matches_legacy`
- **Scope:** in-diff
- **Problem:** The PR's main claim is that "a published settled value is the stored value." For cameras, only `test_partial_frame_times_are_final_times` compares a published partial value with the final one. It covers frame times only, in PRECISE mode only, with every frame present from the start. `test_final_matches_legacy(usePartialCaches=True)` fills the caches on each partial but checks only their shapes, then compares just the *final* result with the oracle. Several cases are never compared with the final result:
  - triggerProtocol mode, where sample 0 is prepended as an on-edge
  - frames that arrive after their pulses
  - Normal mode with exposure recorded
  - `asArray()` / `asMetaArray()` values and the MetaArray Time axis
  
  A change that made partial times differ from final times in those modes would pass. Two examples: an off-by-one in how `_settledFrameCount` lines frames up with pulses in startsHigh mode, or `_computeFrameTimes` reading unsettled zero samples. Every final-vs-legacy test would still be green. Cache invalidation also rests on an untested assumption: `_updatePartial` clears caches only when frames grow or the DAQ object changes, and the DAQ result is filled in place. That is correct only while settled-frame times never depend on later samples, and no test would notice if that stopped being true.
- **Importance:** 3 — this is the invariant the feature promises, and it is checked in one of four timing modes.
- **Action:** fix
- **Solutions:**
  - **F1.1** Extend `test_settled_frames_follow_complete_pulses_across_chunks`, or `test_final_matches_legacy` with `usePartialCaches=True`, to keep each snapshot's `frameTimes()`, `asArray()` and `asMetaArray()` and assert they equal `final[:settled]` bit for bit, for every mode.

### F2. Precise-timing settlement is never shown to happen through a real DAQ task

- **Where:** acq4/devices/Camera/Camera.py:841–850 (`_settledFrameCount`), 829–835 (`_preciseTimingApplies`); test: test_camera_task_mock.py `test_partials_are_settled_prefixes_of_the_final_result`
- **Scope:** in-diff
- **Problem:** The precise path depends on facts about the real DAQ result: an `exposure` column, a settlement key named `'exposure'`, and the DI channel's values going through `astype(np.int32)`. It is only exercised against `SyntheticDaq`, which sets all of these by hand. The integration test with MockCamera and the mock NiDAQ asserts `prev > 0` only for `'Normal'`. For `'TriggerStart'` its comment admits the partials see no pulses, so frames could stay at 0 settled for the whole run and the test still passes. If the real DAQGeneric settlement were keyed differently, or the exposure row arrived in a different form, precise-mode frames would never settle before the run ends. The PR also says camera hardware was not tested, so nothing would catch that.
- **Importance:** 3 — precise timing is the main reason the camera path is complex, and no test proves it ever settles a frame from real DAQ data.
- **Action:** fix
- **Solutions:**
  - **F2.1** In the MockCamera integration test, use (or make the mock produce) an exposure trace that streams with the acquisition, and assert that some TriggerStart partial has `settlement()['frames'] > 0`.
  - **F2.2** At minimum, add a unit test that feeds `_settledFrameCount` a `TaskResultArray` built the way `DAQGenericTask.partialResult()` builds one (real column names and settlement keys), not via `SyntheticDaq`.

### F3. A test locks in camera mismatch handling that contradicts the stated "loud failure" rule

- **Where:** acq4/devices/Camera/Camera.py:774–785; test: test_camera_partial_results.py `test_final_frames_that_do_not_extend_the_partial_give_a_new_object`
- **Scope:** in-diff
- **Problem:** The stated intent says that when settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object". `CameraTask.getResult()` instead logs a warning and returns a *new* object, and the test asserts exactly that. A consumer holding the partial object (the camera dock, `AnalysisModule.newPartialFrame`) keeps a stale object without being told. A later change that brought the camera in line with the documented behaviour would fail this test, which is backwards. Also, the prefix check compares frame identity only. No test (and no runtime check) covers settled frame *times* disagreeing with the final times, which is the case the rule exists for.
- **Importance:** 3 — the test pins behaviour the PR description says is not supposed to happen.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** If the camera should follow the general rule, change `getResult()` to raise, and change the test to `pytest.raises` plus a check of the log.
  - **F3.2** If returning a new object is intended for cameras, say so in the PR and in `getResult`'s docstring, and keep the test.

### F4. The lock-contention paths between the reader thread and getResult() are untested

- **Where:** acq4/devices/Camera/Camera.py:800–805 (non-blocking `_partialLock` acquire returning `self.resultObj`), 774 (`getResult` taking `_partialLock`)
- **Scope:** in-diff
- **Problem:** `partialResult()` returns `self.resultObj` without updating it when `getResult()` holds `_partialLock`. That value is `None` if no partial has been built yet, or an object that `_finish()` is completing at that moment. No test runs `partialResult()` while `getResult()` holds the lock. If a later edit made the acquire blocking, the reader thread could stall behind `getResult()`'s up-to-1 s frame wait, and nothing would catch it. If the `None` return reaches partial-result handlers as a device payload, that is not covered either. `test_reader_does_not_wait_for_a_busy_result` covers only the result's own `lock`, not `_partialLock`.
- **Importance:** 2 — a narrow window, but it is the threading behaviour that the docstring ("Never waits on the camera") promises.
- **Action:** fix
- **Solutions:**
  - **F4.1** Add a test that holds `task._partialLock` from another thread, then asserts `partialResult()` returns right away with the previous object (or `None` before the first partial) and leaves the settlement unchanged.
