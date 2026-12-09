# Bugs review: acq4/devices/Camera/Camera.py (175c16bf..8fe76c61)

Lens: bugs.md. Scope: Camera.py only. Callers and callees read for context: `resultAccumulator.py`, `Manager.Task.emitPartialResults`, `FrameAcquisitionFuture`, `Camera/taskGUI.py`.

I traced the settle logic by hand, which covers the frame-to-pulse index mapping, the startsHigh rule, and the on/off edge rules. I also fuzzed `_ExposureEdges` (3000 random traces, random chunkings, fractional values, both startsHigh settings). It matched the whole-record rule in `CameraTaskResult.frameTimes()` every time, for both the on-edge list and the complete-pulse count. I did not run the repo's own tests, because the test environment fails at PyQt5 import. The settling design holds: a settled frame's time cannot change, because the final computation maps frame i to on-edge i regardless of later data. The lock order is consistent (`_partialLock` then `result.lock`, with `tryLock` on the reader side), so I found no deadlock.

What is left is a failure-path gap and a few minor points.

### F1. A raise from the DAQ's final `getResult()` leaves the camera un-restored and the frame future running

- **Where:** acq4/devices/Camera/Camera.py:764-791 (the `daqResult = DAQGenericTask.getResult(self)` call at 767, then `_future.stop()` at 773 and the restart block)
- **Scope:** in-diff
- **Problem:** This PR makes `DAQGenericTask.getResult()` raise `RuntimeError` on purpose when settled values or layout disagree with the final data, or when a chunk listener holds the result too long. `CameraTask.getResult()` calls it first, with no try/finally. If it raises, `self._future.stop()` never runs, so the `FrameAcquisitionFuture` monitor thread stays attached to `sigNewFrame` and keeps appending every frame while the camera runs. It only gives up after a 10 s gap with no frames. The restore step (`dev.stop(block=True)` / `dev.start(...)`, and `_dev_needs_restart = False`) is also skipped. A camera that was stopped or re-armed for a triggered run is left in that state. Before this change that call could rarely raise, so the gap is newly reachable. The loud failure the PR wants is delivered, but a camera acquisition leaks behind it.
- **Importance:** 3 — only on an already-flagged error path, but it leaks a running acquisition and leaves the camera in the wrong state.
- **Action:** fix
- **Solutions:**
  - **F1.1** Wrap the DAQ call and the final-frames steps in try/finally so `_future.stop()` and the camera restore always run, then re-raise.
  - **F1.2** Call `DAQGenericTask.getResult()` after the future stop and camera restore, so the camera is handled first and a DAQ failure cannot skip it.

### F2. A partial update is silently dropped when a consumer holds `result.lock`, and the stale object is still handed out

- **Where:** acq4/devices/Camera/Camera.py:810-816, 933-948
- **Scope:** in-diff
- **Problem:** `_updatePartial` returns without doing anything if `self.lock.tryLock()` fails. `partialResult()` has already advanced `_exposureEdges` and computed `n`, then returns `self.resultObj` anyway. The handlers and the camera dock key their repaint on `settlement()['frames']`, so they see the same count as last time. A GUI-thread consumer that calls `asMetaArray()` or `frameTimes()` on a partial holds that lock for the full computation, which includes an O(n) `np.concatenate`. It therefore suppresses the next updates. Nothing is lost for good: the next partial retries with a larger `n`, and `_finish()` takes the lock blocking. The cost is that delivery is bursty and the stated "every partial reaches every dock" is not strictly true for the camera component.
- **Importance:** 2 — self-healing and cosmetic, and the built-in dock does not hold the lock.
- **Action:** ignore
- **Solutions:**
  - **F2.1** Keep a pending `(frames, daqResult)` pair in the task and apply it on the next uncontended call or in `_finish`. The behaviour as written is acceptable, so no change is needed.

### F3. An incomplete final frame set returns a new object instead of failing loudly

- **Where:** acq4/devices/Camera/Camera.py:775-780
- **Scope:** in-diff
- **Problem:** If the final frames do not extend the published partial frames (`_isPrefixOf` is false), `getResult()` logs a warning and builds a fresh `CameraTaskResult`. Every other device in this PR raises on a mismatch, because "the partial result is the final result" is the invariant. Here a partial object that consumers already hold never completes, and `isComplete()` stays False on it. The branch cannot happen with the current future, which only appends. It is dead code until something changes that, and when it does fire it breaks the contract quietly.
- **Importance:** 2 — unreachable today; inconsistent with the stated loud-failure policy.
- **Action:** ignore
- **Solutions:**
  - **F3.1** Log at error level and raise `RuntimeError`, as `ResultAccumulator._fail` does, if the invariant is meant to be strict.

### F4. `info()` has no `validFrames` when there are no frames

- **Where:** acq4/devices/Camera/Camera.py:967-977
- **Scope:** in-diff
- **Problem:** The PR states that every result records `validFrames`. `info()` still returns `{}` when `_frames` is empty, so a consumer that reads `info()['validFrames']` on an empty or early partial result gets a `KeyError`. `storeResult` skips writing when there is no data, so nothing stored is affected. This only matters to programmatic consumers of partial results.
- **Importance:** 1 — an edge case in a rarely read field, and the `{}` return is the old behaviour.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Return `{"validFrames": 0}` for the no-frames case, if a consumer needs the key.
