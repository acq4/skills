# Performance review: acq4/devices/Camera/Camera.py (175c16bf..8fe76c61)

Assumed rates: partials every 50 ms (about 20 Hz) over a 10 s task, so about 200 partials; cameras at tens to a few hundred frames per second, so up to a few thousand frames per task.

### F1. Each partial copies the whole frame list twice and clears all result caches

- **Where:** acq4/devices/Camera/Camera.py:810-815 (partialResult), Camera.py:1368 (peekAtResult), Camera.py:944-952 (_updatePartial/_clearCaches)
- **Scope:** in-diff
- **Problem:** `peekAtResult()` returns `self._frames[:]` and the result then slices it again (`arrived[:n]`), so every partial does two O(frames) list-of-reference copies. `_clearCaches()` also discards the cached `asArray`/`asMetaArray`/`frameTimes` whenever a frame arrives. At the assumed rates this is about 200 partials x a few thousand references, which is microseconds to low milliseconds in total. The camera dock only reads `frames()[-1]` during the run and builds the full array once at the end, so the cache clearing never forces a quadratic rebuild. The cost would only matter if a consumer called `asMetaArray()` or `frameTimes()` on every partial, which would then rebuild an O(frames x image size) array each time.
- **Importance:** 1 — negligible at realistic sizes.
- **Action:** ignore
- **Solutions:**
  - **F1.1** Leave as is. If a later consumer needs the full array per partial, extend the cached array incrementally instead of clearing it.

No other performance problems found. `_ExposureEdges` scans only the newly settled samples and keeps running state (`bisect` on the sorted on-edge list), so the exposure analysis is incremental and linear overall. `getResult()` runs `_isPrefixOf` once, O(frames), and only at completion.
