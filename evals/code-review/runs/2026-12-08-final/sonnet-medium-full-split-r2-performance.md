# Performance review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

Assumed rates: updateInterval 50 ms over a 10 s run gives about 200 partials. Camera frames at tens to a few hundred fps, so up to a few thousand frames per record. Exposure row sampled at DAQ rate (10 to 100 kHz), so up to about 1e6 samples.

### F1. Each partial copies the whole frame list twice, so per-partial cost grows with the run

- **Where:** acq4/devices/Camera/Camera.py:808-813 (partialResult), 1368-1369 (peekAtResult)
- **Scope:** in-diff
- **Problem:** `peekAtResult()` returns `self._frames[:]`, a full copy of every frame reference so far. `arrived[:n]` then makes a second copy of the settled prefix. Both run on the DAQ reader thread on every partial. At 1000 frames and 200 partials this is about 400k pointer copies in total, roughly a few ms over the whole run (about 10 to 50 us per partial). The copies hold references only, not frame data. It is negligible at realistic sizes. It would matter only for much longer runs, or at thousands of frames with a very short interval.
- **Importance:** 1 — real but negligible at expected sizes
- **Action:** ignore
- **Solutions:**
  - **F1.1** If it ever matters, have the future expose a count and slice, or track an index of frames already handed over.

### F2. Cache invalidation on every partial can turn consumer reads into O(total) recomputation

- **Where:** acq4/devices/Camera/Camera.py:930-945 (_updatePartial), 979-1000 (asArray/asMetaArray), 1008+ (_computeFrameTimes)
- **Scope:** in-diff
- **Problem:** `_clearCaches()` runs whenever frames grow or `daqResult` changes. After it, `asArray()` re-concatenates every settled frame (O(frames x pixels), which is hundreds of MB of copying at 1000 frames of 1 MP). `frameTimes()` re-scans the whole exposure row (an int32 astype plus argwhere over up to about 1e6 samples). The incremental `_ExposureEdges` work in the task does not carry over to `_computeFrameTimes`, so the same pulse detection is redone from scratch. This costs nothing unless a consumer calls `asArray()`, `asMetaArray()` or `frameTimes()` on each partial. The camera dock reportedly shows only the newest settled frame, so it is likely fine. A consumer that calls `asMetaArray()` per partial would copy the whole stack about 200 times, which is quadratic in the run length. Nothing in this file warns about it.
- **Importance:** 2 — latent quadratic cost if a consumer misuses the API; no cost on the stated path
- **Action:** log_friction
- **Solutions:**
  - **F2.1** Document that partial consumers should read `frames()[-1]` rather than `asArray()`/`asMetaArray()`.
  - **F2.2** Make `asArray()` incremental: keep the array and append only the newly settled frames.

### Checked and fine

- `_ExposureEdges.update` processes only the newly settled slice (`[scanned:nSettled]`). It carries `_last` across chunks and uses `bisect` for `completePulses`, so the per-partial cost is proportional to the new samples.
- `partialResult` takes the lock non-blocking and returns early, so it never stalls the reader. `_updatePartial` uses `tryLock`, so a held lock skips the update rather than waiting.
- `_isPrefixOf` is O(frames) but runs once in `getResult()`.
- `info()` now reads `_frameTimesPrecise` without computing frame times, so it adds no extra work.
