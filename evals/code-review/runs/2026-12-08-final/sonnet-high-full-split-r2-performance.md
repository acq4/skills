# Performance review: acq4/devices/Camera/Camera.py (175c16b..8fe76c6)

Lens: performance. Rates assumed from the intent: a partial every 50 ms (possibly 10 ms) for ~10 s, so 200 to 1000 partials per task. Camera frame counts are a few hundred to about 10k per record. Partials run on the DAQ reader thread, so work in `partialResult()` delays the next chunk read.

Checked and found fine:
- `_ExposureEdges` scans only the newly settled samples each partial, which is O(new samples). It keeps `_onEdges` and `_lastOff` incrementally, so `completePulses()` is a bisect. It does not rescan the exposure row, which is the main way this could have gone quadratic.
- `daqResult.asarray()` returns the underlying ndarray without a copy (checked in MetaArray), and only the new slice is cast to int32.
- `partialResult()` takes the lock non-blocking and never waits on the camera, so the reader thread is not stalled.
- `_isPrefixOf` is an O(N) identity scan that runs once, at `getResult()`.
- `getResult()` still builds the big arrays once. `asArray`, `asMetaArray` and `frameTimes` are computed lazily and only after the result is complete.
- The camera dock's live path only uses `frames()[-1]`. Its repaint is throttled and its image-key check skips repeats.

### F1. Cache invalidation on every frame growth makes a per-partial `frameTimes()`/`asMetaArray()` consumer quadratic

- **Where:** acq4/devices/Camera/Camera.py:926-947 (`_clearCaches`, `_updatePartial`), 981-1030 (`asArray`, `asMetaArray`, `frameTimes`)
- **Scope:** in-diff
- **Problem:** Each partial that adds frames drops `_arr`, `_marr` and `_frameTimes`. A partial consumer that calls `asArray()`, `asMetaArray()` or `frameTimes()` on every partial pays for a full `np.concatenate` of all frames, a full exposure scan and a Python loop over the frames each time. The cost is O(N) per partial and O(N²) per run, plus the result lock is held for the whole computation. No in-tree consumer does this today: the camera dock reads `frames()[-1]` and Imaging's `frameTimes()` call is on the scanner result. It only matters for a future analysis module that uses `AnalysisModule.newPartialFrame` on the full arrays.
- **Importance:** 2 — a latent cost with no current caller; the final result still computes once.
- **Action:** ignore
- **Solutions:**
  - **F1.1** Note in the `CameraTaskResult` docstring that `asArray()`/`asMetaArray()`/`frameTimes()` are meant for the complete result, and that partial consumers should use `frames()`.

### F2. Two whole-list copies of the arrived frames on every chunk, including chunks that add no frames

- **Where:** acq4/devices/Camera/Camera.py:810-814 (`peek()`, `arrived[:n]`), plus `peekAtResult` at 1368
- **Scope:** in-diff
- **Problem:** `peekAtResult()` copies the whole frame list, then `arrived[:n]` copies again, on the reader thread each chunk. Both are pointer copies. At 10k frames and 1000 partials that is about 20M pointer copies, tens of milliseconds over a 10 s run, which is a small cost against the read cadence.
- **Importance:** 1 — negligible at realistic sizes.
- **Action:** ignore
- **Solutions:**
  - **F2.1** Skip the slice and the `_updatePartial` call when `n` and the DAQ result are unchanged.
