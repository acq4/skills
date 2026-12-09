# Tests review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: tests. Scope: `acq4/devices/Camera/Camera.py`. Tests read: `acq4/devices/Camera/tests/test_camera_partial_results.py`, `test_camera_task_mock.py`, `camera_fakes.py`, `legacy_camera_result.py`.

How I checked:
- I ran `test_camera_partial_results.py` and `test_camera_task_mock.py` with the acq4-gl env, the only env that has `gentletask`. Result: 40 passed. The first run wrote gitignored `__pycache__` directories into the worktree. Nothing tracked changed.
- I applied 17 single-line mutations to `Camera.py`, in a `git archive` copy under the scratchpad. The tests caught most of them, including:
  - the off-edge rule
  - dropping the wait for an off-edge
  - dropping the `arrived[:n]` cap
  - dropping the prefix check
  - dropping startsHigh
  - not clearing caches in `_updatePartial` or `_finish`
  - a blocking `result.lock`
  - triggerProtocol not counting as precise timing
  - removing `validFrames`
  - dropping the carried sample
  - the timestamp SettleSpec
- These survived:
  - blocking `_partialLock.acquire()`
  - removing the inner `_resultComplete` recheck
  - `_settledFrameCount` returning `nArrived` when the DAQ result or exposure column is missing
  - two more that are equivalent or near-equivalent: the `base` off-by-one, and `changed` ignoring a change of DAQ object
- I also ran ad hoc probes against the mock rig and the fakes. The findings below cite them.

### F1. The only end-to-end precise-timing test never settles a frame and never computes precise times

- **Where:** acq4/devices/Camera/tests/test_camera_task_mock.py:222–247; code under test acq4/devices/Camera/Camera.py:790–850
- **Scope:** in-diff
- **Problem:** `test_partials_are_settled_prefixes_of_the_final_result[TriggerStart]` is the only test that runs `CameraTask.partialResult()` through a real `DAQGenericTask` / `ResultAccumulator` / mock NiDAQ in precise-timing mode. In chunked mode the mock exposure waveform has no pulses. My probe of that run showed:
  - `_exposureEdges` scanned all 4000 samples and found 0 on-edges.
  - `settlement()['frames']` stayed 0 in every partial, against 11 final frames.
  - The final result has 0 exposure pulses and `preciseTiming` False. The same command without `updateInterval` gives 6 pulses and `preciseTiming` True.

  For TriggerStart the test only asserts `prev <= len(finalFrames)` and a match against a legacy result built from the same pulse-less DAQ data. It therefore passes when precise frames never settle, and when precise frame times are never computed.

  The precise path is covered only against `SyntheticDaq`, a hand-built `TaskResultArray` with the exposure row fixed at index 1, a float trace, and settlement keyed `'exposure'`. These would all pass unnoticed:
  - The real accumulator keys settlement differently from `'exposure'`. `settlement().get("exposure", 0)` would then always return 0 and frames would never settle.
  - The row order differs once more channels are recorded.
  - DI data arrives in a form `astype(np.int32)` mishandles.

  The PR says camera behaviour on real hardware is unverified, so this test is the only stand-in for it.
- **Importance:** 3 — the headline camera behaviour has no end-to-end test that can fail, while its only integration test looks as if it covers it.
- **Action:** fix
- **Solutions:**
  - **F1.1** In the TriggerStart case, give the exposure channel a `mockFunc` that writes pulses at known sample offsets independent of the frames that have already arrived. Then assert `prev > 0` and `final.frameTimes()[1] is True`.
  - **F1.2** At minimum, assert in the TriggerStart case that the camera task's `_exposureEdges` saw at least one complete pulse. Without that, the test should say outright that it does not cover precise settling.

### F2. The non-blocking locking between the reader thread and getResult() has no test

- **Where:** acq4/devices/Camera/Camera.py:793–816 (`partialResult`), 774–785 (`getResult` holding `_partialLock` while `_finish` takes `result.lock`)
- **Scope:** in-diff
- **Problem:** `partialResult()` takes `_partialLock` with `blocking=False` and rechecks `_resultComplete` inside it. Two mutations survive the whole suite:
  - replacing the non-blocking acquire with a blocking `acquire()`
  - deleting the inner `_resultComplete` recheck

  Two things could therefore break unnoticed:
  1. **The DAQ reader thread could block.** `getResult()` holds `_partialLock` while `_finish()` waits on `result.lock`, and a dock or analysis module can hold `result.lock` while building `asMetaArray()` on the partial. With a blocking acquire, the DAQ reader thread would stall behind that chain. That is exactly what the PR promises cannot happen.
  2. **A completed result could be modified after completion.** This happens when `getResult()` completes between the outer check and the lock. Without the inner recheck, `_updatePartial` would then run on the completed result with partial data.

  `test_reader_does_not_wait_for_a_busy_result` covers only `result.lock`, not `_partialLock`.
- **Importance:** 3 — the PR's claim about reader-thread latency and completion rests on these lines, and nothing pins them.
- **Action:** fix
- **Solutions:**
  - **F2.1** Hold `task._partialLock` from another thread and assert that `partialResult()` returns the previous object within a short deadline.
  - **F2.2** Use a lock stand-in whose `acquire` sets `task._resultComplete = True` before succeeding. Then assert that the result's frames, settlement and `daqResult()` are unchanged.

### F3. Precise mode with no DAQ exposure data yet is untested, and a regression would publish wrong "settled" times without any error

- **Where:** acq4/devices/Camera/Camera.py:842–843 (`_settledFrameCount`: `daqResult is None or not hasColumn('exposure')` returns 0)
- **Scope:** in-diff
- **Problem:** The DAQ accumulator returns `None` from `partialResult()` until it can allocate, and logs an allocation failure until `getResult()`. In that state, frames must not count as settled. Their camera-timestamp times (`preciseTiming` False) would later be replaced by exposure times. Changing this branch to `return nArrived` survives every test.

  `getResult()` checks only that the final frames extend the partial frames by identity (`_isPrefixOf`), not that settled frame times stayed the same. So a regression here would break "settled means final" with no runtime error at all, unlike the DAQ path. No test covers precise timing with `daq=None` or with an exposure-less DAQ result.
- **Importance:** 3 — the regression this misses gets past the PR's "loud failures" guarantee.
- **Action:** fix
- **Solutions:**
  - **F3.1** Add a test with the PRECISE command, `bufferedChannels` containing `'exposure'`, and a DAQ stand-in whose `partialResult()` returns `None`, then a result without the column. Assert that `settlement()['frames'] == 0` while frames arrive, and that the final frames still extend the partial.

### F4. Partial frame times are compared with final frame times only in TriggerStart mode

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py:259–277, 31–43; code acq4/devices/Camera/Camera.py:865–904, 1028–1076
- **Scope:** in-diff
- **Problem:** "A published settled value is the stored value" for camera frames means partial `frameTimes()` must equal the final times for every settled frame.
  - **Only PRECISE has a direct times check.** `test_partial_frame_times_are_final_times` checks this only for PRECISE (TriggerStart).
  - **triggerProtocol is checked only against a re-implementation.** In triggerProtocol mode, `frameTimes()` prepends `timeVals[0]` when `ex[0] > 0.5`, and `_ExposureEdges` mirrors that through `startsHigh`. That mode is checked only through settled counts against the test helper `completePulses()`. The helper re-implements the same rule as `_ExposureEdges` (`exd < -0.5`), not what `frameTimes()` computes. So the count test cannot catch the two rules drifting apart: for example, a change to how `frameTimes()` handles sample 0 or rising edges would not be noticed.
  - **No camera-timestamp mode.** The comparison also does not cover the camera-timestamp mode, which is free-running with exposure recorded.

  My probe parametrized the existing comparison over precise, triggerProtocol and normal, with and without extra frames that have no pulse. It passes today (6/6), so this is coverage, not a bug.
- **Importance:** 2 — the property holds now, and the gap only makes future drift unnoticed. The fix is a small parametrize.
- **Action:** fix
- **Solutions:**
  - **F4.1** Parametrize `test_partial_frame_times_are_final_times` over `PRECISE`, `TRIGGER_PROTOCOL` (pulses starting at sample 0) and `NORMAL`, and over the extra frames without pulses.

### F5. Suppressing partial frames for fixed-count acquisitions relies on the real future lacking `peekAtResult`, and that is only shown with a fake

- **Where:** acq4/devices/Camera/Camera.py:809–811 (`getattr(self._future, "peekAtResult", None)`), 821–822 (`settleSpecs` keyed on `fixedFrameCount`); acq4/devices/Camera/tests/camera_fakes.py:53–64
- **Scope:** in-diff
- **Problem:** `settleSpecs()` reports `frames` as never updating by checking `fixedFrameCount`. `partialResult()` withholds frames for the same reason, but by checking duck-typed for a missing `peekAtResult` attribute on the future. `test_fixed_frame_count_has_no_partial_frames` uses `FakeFixedFuture`, which lacks the method by construction. I checked that `gentletask.asynch(...)` returns a `ThreadTask` without `peekAtResult` today, but no test runs a real fixed-count camera task (for example a MockCamera with `minFrames`). If the two checks disagreed, partials would publish frames that `settleSpecs` and the TaskRunner report say will not update, and no test would notice.
- **Importance:** 2 — unlikely today, but the guard and the spec use different conditions and only a fake ties them together.
- **Action:** fix
- **Solutions:**
  - **F5.1** Add a mock-rig case with `'minFrames'` and an `updateInterval`, and assert that every partial has `settlement()['frames'] == 0`.
  - **F5.2** Alternatively, have `partialResult()` test `self.fixedFrameCount is not None`, the same condition as `settleSpecs()`, so the existing fake test covers the real condition.
