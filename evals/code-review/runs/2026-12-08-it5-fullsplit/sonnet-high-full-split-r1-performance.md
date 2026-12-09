# Performance review: acq4/devices/Camera/Camera.py (175c16bf..8fe76c61)

Lens: performance. Sizes assumed from the stated intent: partials every ~50 ms (20 Hz) for a 10 s run, so about 200 partials per run. Frame counts are in the hundreds to low thousands (10 s at 50-100 fps). Frames are roughly 0.5 MB each (512x512 uint16). The exposure record is up to about 1e5-1e6 samples.

Overall the incremental design holds up. The hot path, `partialResult()` on the DAQ reader thread, does O(new samples) work for exposure-edge detection (`_ExposureEdges.update` scans only `[scanned, nSettled)`, and `completePulses` is a bisect). It does O(frames) list copies only. It never concatenates frame data. The final `getResult()` does one `_isPrefixOf` pass with identity compares, then the same array and frame-time builds as before. Two things are worth noting.

### F1. Any consumer that reads the live camera result as an array pays O(all frames) on every partial

- **Where:** acq4/devices/Camera/Camera.py:~924-948 (`_clearCaches`, `_updatePartial`), ~975-1000 (`asArray`, `asMetaArray`), ~1008-1070 (`frameTimes` / `_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** Each partial that adds a settled frame drops the cached `_arr`, `_marr` and `_frameTimes`. So `asArray()` / `asMetaArray()` / `frameTimes()` on the live result rebuild from scratch each time. `asArray` is an `np.concatenate` of every settled frame, so repeated calls are quadratic over the run. With 512x512 uint16 frames and 1000 settled frames, one call copies about 0.5 GB. At 20 Hz that is far more than a core can sustain, and it would stall whichever thread calls it, probably the GUI thread.

  `_computeFrameTimes` also uses `daqResult["Channel":"exposure"]` over the whole record, including the unsettled tail. It does a full-record pass (`astype`, `argwhere`) per call, which is about a millisecond or more at 1e6 samples.

  Nothing in the tree does this today. The camera dock only reads `frames()[-1]`, once per repaint-throttled tick (about 20 Hz, one list copy). `frames()` itself copies the settled list per call, which is negligible. But `AnalysisModule.newPartialFrame` hands analysis modules the live object, and `asMetaArray()` is the obvious call for them to make.
- **Importance:** 2 — a latent cost on the public partial API, with no current caller. It matters only when someone calls the array accessors per partial.
- **Action:** ignore
- **Solutions:**
  - **F1.1** Add one line to the `newPartialFrame` / `CameraTaskResult` docstrings: during a run, read `frames()[-1]` or `frames()` and avoid `asArray()` / `asMetaArray()` / `frameTimes()` per partial.
  - **F1.2** If a consumer needs arrays mid-run, extend a preallocated array incrementally instead of invalidating it.

### F2. `partialResult()` copies the whole arrived-frame list twice per chunk, even when no new frame settles

- **Where:** acq4/devices/Camera/Camera.py:~810-813 (`peek()`, then `arrived[:n]`), with `peekAtResult` at ~1368 returning `self._frames[:]`
- **Scope:** in-diff
- **Problem:** `peekAtResult()` copies the full list of arrived frames. Then `arrived[:n]` copies up to n of them again. This runs on every DAQ chunk, even when `n` is 0 or unchanged, for example while waiting on the exposure channel. At 200 partials and 1e3-1e4 frames, that is about 8-80 KB of pointer copies per chunk, which is microseconds to tens of microseconds on the reader thread. It is negligible at realistic sizes.
- **Importance:** 1 — noticeable only on very long, high-rate runs, and even then the cost is tiny.
- **Action:** ignore
- **Solutions:**
  - **F2.1** Slice only when `n > len(self._frames)`, or have `peekAtResult` accept a count. Only worth doing if `peekAtResult` is already being touched.
