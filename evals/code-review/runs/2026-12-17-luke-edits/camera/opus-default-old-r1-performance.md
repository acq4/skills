# Performance review: acq4/devices/Camera/Camera.py (175c16bf..8fe76c61)

Sizes and rates assumed from the code and the stated intent: partials every 10–50 ms (200 per 10 s run at 50 ms), camera at 10–100+ fps, so up to about 1000 frames per run. Frames of 512²–2048² uint16 are 0.5–8 MB each. The exposure channel runs at 10–100 kHz.

### F1. Every partial clears the cached array, so a live consumer pays quadratic copies

- **Where:** acq4/devices/Camera/Camera.py:927–948 (`_clearCaches`, `_updatePartial`), 979–1003 (`asArray`, `asMetaArray`), 1008–1012 (`frameTimes`)
- **Scope:** in-diff
- **Problem:** `_updatePartial` calls `_clearCaches()` whenever the settled frame list grows, which on a running camera task is nearly every partial. That drops `_arr`, `_marr` and `_frameTimes`. A consumer that calls `asArray()` or `asMetaArray()` on the live result (`AnalysisModule.newPartialFrame` says to read "the live object the final frame will carry") then re-concatenates every settled frame on every partial. Over a run that copies about P·N/2 frames in total. Example: 100 fps, 1 MB frames, 10 s, 50 ms partials gives 200 × 500 × 1 MB ≈ 100 GB copied, and each call also allocates a new array of up to 1 GB. `frameTimes()` likewise re-reads all N frame infos and re-scans the whole exposure trace on each call, but that part is small (under about 1 ms per call at 100 kHz). The array copies hold `self.lock`, so `_updatePartial`'s `tryLock` skips updates while they run, and settlement then lags. No in-tree consumer does this today: the camera dock only reads `frames()[-1]` (taskGUI.py `_showLiveImage`). So this is a latent cost, invited by the API, not a current regression.
- **Importance:** 2 — no current caller pays it, but the documented partial-result API makes it easy to hit, and the cost grows quadratically in frame count.
- **Action:** fix
- **Solutions:**
  - **F1.1** Document on `asArray()`/`asMetaArray()` (and in `newPartialFrame`'s docstring) that they rebuild from scratch while the result is incomplete. Live consumers should use `frames()` and `settlement()['frames']`.
  - **F1.2** Make `asArray()` incremental while running: keep a buffer with capacity growing by doubling, copy only frames `[len(cached):len(self._frames))` into it, and return a view of the settled prefix. Settled frames never change, so the cached part stays valid. Clear only `_marr` on each partial; the frame-times prefix of settled frames can be kept the same way.

## Checked and negligible

- `partialResult()` copies the frame list twice per partial (`peekAtResult()` returns `self._frames[:]`, then `arrived[:n]`), and the dock copies it a third time with `frames()`. That is about 3·N pointer copies per partial: microseconds at N ≤ a few thousand.
- `_ExposureEdges.update` scans only newly settled exposure samples (`astype(np.int32)` on the new slice, plus `flatnonzero`), so its total cost over a run is linear in the record length. `completePulses()` is a bisect.
- `daqResult.asarray()` returns the backing array (a view), and `settlement()` is a small dict copy. Both are cheap per partial.
- `getResult()`'s `_isPrefixOf` identity check is O(N) and runs once per task.
- For fixed-frame-count tasks with precise timing, `_settledFrameCount` still scans exposure edges each partial even though no frames can arrive. The scan is incremental, so the waste is linear and tiny.
