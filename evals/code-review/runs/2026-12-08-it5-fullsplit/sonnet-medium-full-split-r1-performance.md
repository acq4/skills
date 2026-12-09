# Performance review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

Assumed rates: updateInterval 50 ms (20 partials/s), 10 s runs, camera 10-100 fps, so up to ~1000 frames and ~200 partials per run. Exposure row is DAQ-rate (kHz) but only the newly settled slice is scanned per partial.

### F1. Each partial copies the whole frame list twice, so per-run cost grows quadratically with frame count

- **Where:** acq4/devices/Camera/Camera.py:806-810 (partialResult: `peek()` returns `self._frames[:]` at Camera.py:1368, then `arrived[:n]` copies again), :939-941 (`_updatePartial`), `frames()` (copy per call)
- **Scope:** in-diff
- **Problem:** per partial, an O(nFrames) list copy of frame references is made twice (peekAtResult, then the slice), and each consumer `frames()` call (e.g. the camera dock's `frames()[-1]`) copies again. At 20 partials/s and ~1000 frames this is roughly 3 x 1000 pointer copies x 200 partials, about 600k pointer copies per run. That is single-digit milliseconds in total (no frame data is copied), so it is negligible at realistic sizes, but it scales as O(frames x partials) if a long, fast acquisition is run.
- **Importance:** 1 — real but sub-millisecond per partial at realistic sizes
- **Action:** ignore
- **Solutions:**
  - **F1.1** Have the future expose frames beyond a given index (or append-only length plus slice), and slice only the new tail.

### F2. Caches cleared on every settled change, so any consumer of whole-record views recomputes everything per partial

- **Where:** acq4/devices/Camera/Camera.py:928-950 (`_clearCaches`, `_updatePartial`), asArray / asMetaArray / frameTimes
- **Scope:** in-diff
- **Problem:** whenever the DAQ result object or the frame count changes (the DAQ result changes nearly every partial), `_arr`, `_marr` and `_frameTimes` are dropped. A consumer that calls `asArray()`/`asMetaArray()` on each partial (an analysis module via `newPartialFrame`, or the image view with `asMetaArray` plus `frameTimes`) re-concatenates all frames (O(nFrames x frame size), megabytes per call for 512x512 frames) and recomputes frame times 20 times a second. The camera dock itself only shows the newest frame, so the in-tree path is fine; the risk is for consumers added later. Frame times also depend on the whole exposure row, so they cannot be cached incrementally without more work.
- **Importance:** 2 — only bites consumers that use whole-record accessors per partial
- **Action:** log_friction
- **Solutions:**
  - **F2.1** Keep the frame-array cache across partials when the frame list only grew (invalidate only on `_finish`), and document that partial consumers should read the newest frames.
  - **F2.2** Only clear the frame-times cache when the exposure settlement count actually changed, not on every new DAQ result object.

### F3. Exposure-edge scan is incremental (checked, no issue)

- **Where:** acq4/devices/Camera/Camera.py:_ExposureEdges.update / completePulses
- **Scope:** in-diff
- **Problem:** none. It examines only the newly settled slice (`astype` on the slice only), keeps `_onEdges` ascending and uses `bisect`, so per-partial cost is O(new samples + log pulses). `daqResult.asarray()` is a view, not a copy. Noted only to record that this path was checked.
- **Importance:** 1 — nothing to change
- **Action:** ignore
- **Solutions:**
  - **F3.1** None.
