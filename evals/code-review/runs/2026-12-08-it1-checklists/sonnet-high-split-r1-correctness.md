# Correctness review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: correctness. I read the diff, the surrounding code, `ResultAccumulator`, `DAQGenericTask`, `FrameAcquisitionFuture`, `Manager.emitPartialResults`, `taskGUI.py` and `tests/test_camera_partial_results.py`.

I traced these and found them sound, so they are not reported as findings:

- The settled-frame logic. `_ExposureEdges` finds on-edges and off-edges the same way `frameTimes()` finds on-edges. The settled count `min(nArrived, completePulses())` never decreases. Frame k's time is `onTimes[k]` in both the partial and final computations.
- The `getResult()` and `partialResult()` locking. `_partialLock` is only ever taken by `partialResult()` with a non-blocking acquire and by `getResult()` with a blocking acquire. `res.lock` is never held while waiting on `_partialLock`, so there is no cycle.
- `Mutex.tryLock` returns the lock result, because `Mutex` is the pyqtgraph `Mutex`.
- The `asArray` indentation fix.
- Unsettled DAQ samples are zeros, so the partial `astype(np.int32)` casts raise no NaN warnings.

### F1. `getResult()` can silently return a different object from the partial, breaking "the partial result is the final result"

- **Where:** acq4/devices/Camera/Camera.py:775-785 (the `_isPrefixOf` branch in `CameraTask.getResult`)
- **Scope:** in-diff
- **Problem:** If the final frames do not extend the published frames, `getResult()` logs a warning and returns a new `CameraTaskResult`. The DAQ side (`ResultAccumulator._fail`) logs an error and raises in the same situation, and the stated design is "logs and raises instead of returning a different object". Here a consumer holding the partial object keeps a result that never completes (`isComplete()` is False forever). Its frames are not the stored data, and nothing but a warning line says so. The branch looks unreachable today. The future's frame list is append-only, and the fixed-count future has no `peekAtResult`. It is a guard whose failure mode differs from the rest of the PR. The only test (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`) pins the soft behaviour.
- **Importance:** 2 — unreachable on current code paths, but inconsistent with the PR's own loud-failure contract.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Log an error and raise `RuntimeError`, as `ResultAccumulator` does, and change the test to expect that.
  - **F1.2** Keep the soft fallback, but mark the abandoned partial object so consumers can tell it is stale. For example, record a failure flag in its `info` or the task's `partialResultErrors`, so the "!" indicator reports it.

### F2. A loud `DAQGenericTask.getResult()` failure now leaves the camera unrestored

- **Where:** acq4/devices/Camera/Camera.py:765-791 (`getResult`: the `DAQGenericTask.getResult(self)` call precedes the `_dev_needs_restart` block)
- **Scope:** in-diff
- **Problem:** `DAQGenericTask.getResult()` can now raise `RuntimeError` ("Final DAQ data does not match...", "Partial results did not finish updating..."). It is called first, outside any `try`. If it raises, `self._future.stop()` and the restart block are skipped. The restart block is `self.dev.stop(block=True)` followed by a restart if the camera was running before. `_resultComplete` stays False, so a retry re-runs the DAQ finish. The camera is left running with the task's parameters instead of being restored. Before this change that call only raised on genuine hardware or readout errors. The new integrity checks add a failure path that is more likely, though still rare.
- **Importance:** 2 — rare, and only reached when the integrity check has already failed, but it leaves device state behind.
- **Action:** fix
- **Solutions:**
  - **F2.1** Wrap the DAQ result fetch in `try`/`finally` so the future is stopped and the restart block always runs. Re-raise afterwards.

### F3. A zero-frame camera result has no `validFrames`, contradicting "every result records `validFrames`"

- **Where:** acq4/devices/Camera/Camera.py:966-977 (`CameraTaskResult.info`)
- **Scope:** in-diff
- **Problem:** `info()` returns `{}` when there are no frames, so no `validFrames` key is present. The intent says every result records `validFrames`. A consumer cannot tell "0 valid frames" from "no info". The partial before the first settled frame hits this too (the test asserts `res.info() == {}`). A final result with no frames would also not say how many frames were valid.
- **Importance:** 2 — small. `settlement()['frames']` gives the same number, and the empty case is rare.
- **Action:** ignore
- **Solutions:**
  - **F3.1** Return `{"validFrames": 0}` for the empty case, and update the test that expects `{}`. Check that callers such as `storeResult` and `taskGUI` do not rely on a falsy `info()`.

### F4. Each new settled frame discards the array and metaarray caches, so `asArray`/`asMetaArray` on a partial cost O(all settled frames) per partial

- **Where:** acq4/devices/Camera/Camera.py:926-948 (`_clearCaches`, `_updatePartial`), Camera.py:979-1003 (`asArray`, `asMetaArray`)
- **Scope:** in-diff
- **Problem:** `_updatePartial` clears `_arr` and `_marr` whenever frames grow, and every partial adds frames. A consumer that calls `asMetaArray()` on each partial re-concatenates every settled frame each time. Example: 1000 frames of 2048x2048 uint16 (8 MB each) at one update per 50 ms copies about 8 GB per update, which is quadratic in run length. The shipped camera dock avoids this by using only `frames()[-1]`. Analysis modules or programmatic handlers built on the documented API will not. The frame-time recomputation is also O(frames) per call, but that is cheap. The cost is not documented in the class docstring.
- **Importance:** 2 — current consumers are fine; the cost is a trap for later ones.
- **Action:** log_friction
- **Solutions:**
  - **F4.1** Document in the `CameraTaskResult` docstring that `asArray`/`asMetaArray` on a running result rebuild from scratch, and that handlers should use `frames()[-1]`.
  - **F4.2** Build the array incrementally for partials, appending only the new frames.

### F5. `_ExposureEdges` docstring misstates `frameTimes()`' edge rule; the test oracle copies the same assumption

- **Where:** acq4/devices/Camera/Camera.py:865-873 (`_ExposureEdges` docstring), tests/test_camera_partial_results.py:`completePulses`
- **Scope:** in-diff (the underlying `exd < 0.5` line is outside the diff)
- **Problem:** The docstring says frameTimes() treats an off-edge as a drop of more than 0.5. The real code computes `inds = np.argwhere(exd < 0.5)`. That matches nearly every sample, not just falling edges. It is harmless today because `offTimes` only feeds the unused `txLen`/`expLen`, and frame times come from `onTimes` alone. Requiring a true falling edge before a frame settles is therefore stricter than needed, which is conservative but costs up to one exposure of lag. The oracle in the tests uses the same `< -0.5` rule, so the tests would not notice if `frameTimes()` started using `offTimes`. The comment is an unverified claim about distant code.
- **Importance:** 1 — only a misleading comment, with no behaviour effect today.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Reword the docstring: on-edges follow `frameTimes()`' rule; completeness is a deliberately stricter "off-edge seen" condition.

### Residual risk and not-covered items

- **Pre-existing and untouched:** `frameTimes()` divides by `len(times) - 1` for a single frame with a single pulse. It also takes means of empty slices. The test suite silences these warnings.
- **Untested:** `getResult()`'s restart branch, an exception inside it, and the real `FrameAcquisitionFuture.peekAtResult()` under concurrent appends. The latter is fine under the GIL because it is a list slice.
- **Settle spec versus behaviour:** if the DAQ partial allocation fails (`_unavailable`), precise-mode frames never settle during the run, but `settleSpecs()` still reports a finite delay for 'frames', so the "!" report would promise live updates that never come. The code paths match the stated intent otherwise.
