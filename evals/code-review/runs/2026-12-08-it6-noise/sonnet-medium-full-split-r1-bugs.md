# Bugs review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

I traced `partialResult`, `getResult`, `_ExposureEdges`, `_updatePartial`, `_finish` and `frameTimes` against the final-result path. I found no defect rated above 2.

Things I checked and found sound:
- `_ExposureEdges` matches the on-edge rule in `_computeFrameTimes` (int32 diff above 0.5, sample 0 counted only when the trigger protocol is on and the value is above 0.5). It also handles edges that straddle chunk boundaries and a first chunk of one sample.
- Lock order is `_partialLock` then `result.lock` in both `getResult` and `partialResult`. `partialResult` only try-acquires both, so there is no deadlock with GUI readers holding `result.lock` in `frameTimes()`, `asArray()` or `asMetaArray()`.
- `Mutex.tryLock` (pyqtgraph Mutex) is non-blocking when the timeout is None.
- A skipped `_updatePartial` just defers frames and settlement to the next chunk.
- `_isPrefixOf` plus the fallback to a new object covers a final frame list that differs from the peeked one.
- `_preciseTimingApplies` mirrors the branch in `_computeFrameTimes` that sets precise times. Settled frames' times are `onTimes[i]`, so they don't change when later pulses settle.
- Fixed-count futures (the `asynch` driver path) have no `peekAtResult`, so they correctly yield no early frames.

### F1. `info()` omits `validFrames` when a result has zero frames

- **Where:** acq4/devices/Camera/Camera.py:966-977 (`CameraTaskResult.info`)
- **Scope:** in-diff
- **Problem:** `info()` returns `{}` when there are no frames, so the new `validFrames` key is absent. The intent says every camera result records `validFrames`. This covers the early partials, the held-back-frames case and a task that gets no frames. A consumer doing `info()['validFrames']` raises KeyError on exactly the results where the count matters (zero valid frames).
- **Importance:** 2 — a narrow edge case, easily avoided with `.get('validFrames', 0)`, and the old behaviour for the empty case was already `{}`.
- **Action:** fix
- **Solutions:**
  - **F1.1** Return `{"validFrames": 0}` (and `"preciseTiming": False`) for the empty case, or document that consumers must use `.get`.

### F2. Cached frame times are not invalidated when the DAQ data grows but the frame count does not

- **Where:** acq4/devices/Camera/Camera.py:932-945 (`_updatePartial`)
- **Scope:** in-diff
- **Problem:** `_clearCaches` runs only if the frame count grew or the `daqResult` object changed. In precise mode the settled frames' times depend only on settled on-edges, which are stable, so today this is correct. The correctness rests on that implicit invariant. If a frame is ever settled without its pulse (a looser `_settledFrameCount`), the cached `_frameTimes` goes stale silently.
- **Importance:** 1 — latent only, no current failure.
- **Action:** ignore
- **Solutions:**
  - **F2.1** Optionally add a comment recording the invariant.
