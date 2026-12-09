# Correctness review: acq4/devices/Camera/Camera.py (175c16bf..8fe76c61)

Lens: correctness. I read the diff, the full head version of CameraTask / _ExposureEdges / CameraTaskResult, the DAQ ResultAccumulator and Manager.Task partial-result plumbing they call into, camera_fakes.py and test_camera_partial_results.py, and the camera dock's partial handler.

Not done: I could not run the tests. pytest-qt fails at startup in this environment ("module 'PyQt5' has no attribute 'QtCore'"). The notes below come from reading and tracing only.

Housekeeping: while reading, I ran a stray `git checkout -q --detach` in the read-only worktree. HEAD is still 8fe76c61 and the tree is clean (`git status` reports "Not currently on any branch"). If the worktree was on a branch before, it is now detached at the same commit. Nothing else was touched.

What I checked and found sound:
- `_ExposureEdges` matches the edge rule in `_computeFrameTimes`. I traced the index arithmetic for the first call, for calls that continue across a chunk boundary, for a 1-sample first chunk, and for `startsHigh`. `completePulses()` is the count of on-edges before the latest off-edge.
- In the precise path, the final times of frames `k < len(onTimes)` are `onTimes[k]`. Settled frames are capped at `completePulses`, so none of them reaches the extrapolation branch. Their partial and final times agree. The `<0.5` off-edge rule in the old code only feeds txLen/expLen, which do not affect `times`.
- Lock order is `_partialLock`, then the result lock. `_updatePartial` only try-locks, so there is no deadlock. `getResult` takes `_partialLock` only after the DAQ result and the future have been collected.
- `_finish` cannot trip `_setSettled`'s "cannot decrease" check, because `_isPrefixOf` guarantees `len(final) >= len(partial)`.
- The `asArray` change (the `return` moved inside the lock) is correct.
- Unit coverage of the edge detection, chunk boundaries, legacy equivalence, busy-lock skip and fixed-count paths is good.

### F1. A raise from the DAQ result completion leaves the camera stopped and the frame future running

- **Where:** acq4/devices/Camera/Camera.py:764-791 (`CameraTask.getResult`; the call is `DAQGenericTask.getResult(self)` at 767)
- **Scope:** in-diff
- **Problem:** `getResult()` first calls `DAQGenericTask.getResult(self)`. After this change that call can raise on purpose: the loud-failure paths in `ResultAccumulator._fail` (settled values differ from final, layout mismatch, chunk-listener lock timeout). The camera cleanup comes after it:
  - `self._future.stop()`;
  - the `dev.stop(block=True)` / `dev.start(block=False)` restore;
  - `_dev_needs_restart = False`.

  If the DAQ call raises, none of that runs. In the restart case, `stop()` has already called `dev.stopCamera()`, so a camera that was running before the task is left stopped. The frame future keeps its `sigNewFrame` connection until its timeout. Manager.Task catches the exception and records `result[devName] = None`, so nothing else restores the camera. Before this change the DAQ `getResult` rarely raised. The new fail-loudly design makes this reachable, and the camera is the one device whose `getResult` also restores hardware state.
- **Importance:** 3 — the failure is rare, but when it fires it leaves a live camera stopped, and it comes from the new design.
- **Action:** fix
- **Solutions:**
  - **F1.1** Wrap the DAQ call in `getResult` in try/finally (or catch, run the future-stop and camera-restore block, then re-raise), so the restore always runs.
  - **F1.2** Move the future-stop and camera-restore block into a helper that runs on both paths.
  - **F1.3** Add a test where `DAQGenericTask.getResult` raises, asserting `_future.stop()` is called and the camera restore runs.

### F2. Camera completion neither raises nor verifies settled frame times, unlike the loud-failure contract in the intent

- **Where:** acq4/devices/Camera/Camera.py:775-783 (`getResult`), 947-949 (`_isPrefixOf`)
- **Scope:** in-diff
- **Problem:** The stated intent says that if settled values disagree with the final data, `getResult()` logs and raises instead of returning a different object. The DAQ side does this. The camera side does two weaker things.
  - If the final frames do not extend the partial's frames, it logs a warning and returns a new `CameraTaskResult`. A consumer still holding the old partial object is left with one that is never complete.
  - It checks only that the frame objects are identical. It never compares the frame times published while partial with the final `frameTimes()`. That equality rests on the `_ExposureEdges` analysis matching `_computeFrameTimes`. I found no mismatch, but any later edit to either side would make it silently wrong.

  The prefix-mismatch branch is effectively unreachable today. `peekAtResult()` and `wait()` read the same list. So this is a gap against the stated guarantee, not a live bug.
- **Importance:** 2 — a contract inconsistency on a currently unreachable branch, with a missing runtime check on the one invariant that could drift.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Make the mismatch path raise, as the DAQ side does, and document it.
  - **F2.2** In `_finish`, compare `frameTimes()[0]` for the first `settled` frames against the times computed before completion, and raise on a difference.
  - **F2.3** Keep the warning, and state in the docstring and intent that camera completion is best-effort.

### F3. Every new frame invalidates all result caches, so a consumer using the full-array accessors pays O(frames) per partial

- **Where:** acq4/devices/Camera/Camera.py:925-930 (`_clearCaches`), 931-946 (`_updatePartial`), 977-1000 (`asArray`/`asMetaArray`), 1008-1030 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** Each partial that settles a new frame clears `_arr`, `_marr` and `_frameTimes`. A consumer that calls `asMetaArray()` or `asArray()` on each partial re-concatenates every settled frame each time. Over a run that is quadratic in the number of frames. For example, 300 frames of 2 MB at a 20 Hz update rate means copying about 600 MB per late partial, and the copy runs under the result lock. That lock is also what makes `_updatePartial` skip updates and what `_finish` waits on. `frameTimes()` also redoes full-length trace operations (argwhere and fancy indexing over the whole exposure row) per call. At typical trace sizes that is a few milliseconds. The only in-tree consumer, the camera dock, uses `frames()[-1]`, which is cheap and lock-free. So this affects only external analysis modules that reach for the array accessors in `newPartialFrame`. The docstrings do not steer them away from that.
- **Importance:** 2 — real cost only for consumers that rebuild the full arrays on every partial; the in-tree consumer is unaffected.
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Document that `frames()` is the cheap partial accessor and that `asArray()`/`asMetaArray()` are meant for the complete result.
  - **F3.2** Make `asArray` incremental: append only the new frames to a preallocated or chunked buffer instead of clearing and rebuilding.

### F4. `info()['validFrames']` is absent when a result has no frames

- **Where:** acq4/devices/Camera/Camera.py:970-978 (`CameraTaskResult.info`)
- **Scope:** in-diff
- **Problem:** The intent says every result records `validFrames` (cameras). `info()` still returns `{}` when there are no frames, so an empty partial or an empty final result carries no `validFrames`. A consumer reading `info()['validFrames']` hits a KeyError on the first partials. Final results are unaffected in practice, because `storeResult` skips empty data.
- **Importance:** 1 — minor inconsistency with the documented metadata, and easy to guard against by using `.get`.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Return `{'validFrames': 0}` for the empty case, or note in the docstring that it is absent when empty.
