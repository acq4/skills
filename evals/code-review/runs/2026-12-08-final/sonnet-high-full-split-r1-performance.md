# Performance review: acq4/devices/Camera/Camera.py (mini-rig@175c16b..claude/partial-task-results@8fe76c6)

Lens: performance. Scope: `acq4/devices/Camera/Camera.py` only. I read the head version with `git show`; I did not change anything in the worktree.

Rates assumed from the stated intent: a partial every 50 ms (up to 100 Hz at 10 ms). Cameras of tens to a few hundred frames per second, so up to about 60k frames in a long run. DAQ records of 10 s to minutes at kHz rates.

## Findings

### F1. Per-partial full copies of the arrived-frame list

- **Where:** acq4/devices/Camera/Camera.py:810-813 (`partialResult`: `peek()` then `arrived[:n]`); the copy comes from `peekAtResult()` at Camera.py:1368
- **Scope:** in-diff
- **Problem:** each partial copies the whole list of arrived frames twice (`peekAtResult()` returns `self._frames[:]`, then `arrived[:n]` slices it again). `_updatePartial` then keeps the second copy only if it is longer than the current one. The cost is O(frames so far) pointer copies and refcount updates per partial, on the DAQ reader thread, under `_partialLock`. At 60k frames and 20 Hz, that is roughly 0.5 ms per partial, about 1% of the reader's 50 ms budget. At typical 10 s acquisitions (hundreds to thousands of frames) it is microseconds. This is bounded and does not scale with frame pixel size, because only references are copied. It is below the point where I would want a change.
- **Importance:** 1 — real but negligible at realistic sizes.
- **Action:** ignore
- **Solutions:**
  - **F1.1** If ever needed, have the future hand back only the frames after a given index, instead of the full list.

## Checked and found fine

- `_ExposureEdges` is incremental. Each partial examines only samples `[scanned, nSettled)`. Edge indices go into an ascending list and `completePulses()` is a `bisect`, so the cost is O(new samples) plus O(log pulses). It does not rescan the record on every partial.
- `_settledFrameCount` does a few dictionary and column lookups per call. `daqResult.asarray()` should be a view of the in-place result array, but pyqtgraph's MetaArray source was not available here to confirm.
- `_updatePartial` clears the frame-time and array caches only when the settled frame list actually grows or the DAQ result object changes. The DAQ result is published in place, so it normally changes once. A cache rebuild per partial is therefore not forced by this code.
- The camera dock (`taskGUI.py`) shows `frames()[-1].data()` during partials and calls `asMetaArray()` / `frameTimes()` only on the final result. It avoids the per-partial `np.concatenate` of all frames (O(frames x pixels), potentially hundreds of MB per call). Any new consumer that calls `asArray()` / `asMetaArray()` on a partial would rebuild it each time. I found none in the repo, and `asArray()` and `frameTimes()` are not called on partials.
- `getResult()`: `_isPrefixOf` is one O(N) identity scan at task end, and `frameTimes()` / `_computeFrameTimes()` is computed once after completion. The Python loop over frames lacking exposure pulses is old code, not new.
- `partialResult` uses a non-blocking `_partialLock.acquire`, so it never stalls the reader behind `getResult()`. Skipped partials cost nothing, and the next one catches up because frames are cumulative.
- Moving `with self.lock` out of `_computeFrameTimes` makes `frameTimes()` hold the lock for the whole computation. That is a lock-scope change and does not add work. The previous code also held the lock for the early part.

## Summary

No performance problem worth changing in this file. The only item is F1, importance 1.
