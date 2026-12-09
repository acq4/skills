# Performance review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Rates assumed from the stated intent and code: `Task._emitPartialResults` (acq4/Manager.py:1405) calls `CameraTask.partialResult()` once per DAQ chunk, i.e. every 50 ms typically and down to 10 ms; a task-based camera record is bounded by memory to roughly hundreds to a few thousand frames (1000 frames of 512x512 uint16 is already 512 MB); the exposure row is up to ~10^5 to 10^6 samples per run.

What is cheap and needs no change: `_ExposureEdges.update` is incremental (it scans only newly settled samples, and `MetaArray.asarray()` returns the backing ndarray with no copy), `listColumns` runs once, `DAQGenericTask.partialResult()` returns the existing object, the non-blocking `_partialLock` means the reader thread never waits, and the final path (`_isPrefixOf` once, `_finish` then one `asMetaArray` in `storeResult`) costs the same as before the change. The in-tree live consumer (`CameraTaskGui._showLiveImage`, throttled to ~20 Hz) only reads `frames()[-1]`.

### F1. Partial results discard the frame array and frame-time caches every time a frame settles, so a consumer that calls asArray()/asMetaArray()/frameTimes() on a partial rebuilds everything per partial

- **Where:** acq4/devices/Camera/Camera.py:933–946 (`_updatePartial` → `_clearCaches`), 979–1006 (`asArray`, `asMetaArray`), 1008–1012 (`frameTimes`)
- **Scope:** in-diff
- **Problem:** Each partial that adds a frame calls `_clearCaches()`. The next `asArray()` re-concatenates every settled frame, and `frameTimes()` rescans the whole exposure trace, so a consumer doing either per partial pays O(frames x frame size) each time, O(N^2) over the run. At 1000 frames of 512x512 uint16 and 50 ms updates, that is up to 512 MB copied per partial, which cannot keep up. Because `_updatePartial` uses `tryLock` and `frameTimes()`/`asArray()` now hold `self.lock` for the whole computation, a slow rebuild also makes the reader thread skip updates, so the result goes stale silently. No in-tree consumer does this today: the camera dock reads only the newest frame and the base `AnalysisModule.newPartialFrame` does nothing. But the PR says partials are meant for analysis modules and programmatic consumers, and `asArray()` is the obvious call for one of those to make.
- **Importance:** 2 — a hazard for future consumers, not a cost anything in the tree pays now
- **Action:** ignore
- **Solutions:**
  - **F1.1** Say in the `CameraTaskResult` docstring that while the task runs, `asArray()`/`asMetaArray()`/`frameTimes()` are rebuilt from scratch, and live consumers should use `frames()` instead.
  - **F1.2** If a consumer needs it later, grow `_arr` by appending only the newly settled frames rather than clearing it.

### F2. Each partial copies the full frame list twice

- **Where:** acq4/devices/Camera/Camera.py:811–813; acq4/devices/Camera/Camera.py:1369 (`peekAtResult`)
- **Scope:** in-diff
- **Problem:** `peekAtResult()` returns `self._frames[:]`, and `arrived[:n]` copies that list again, on every chunk. That is O(N) pointer copies per partial and O(N^2) over a run. At realistic sizes it is a few to tens of microseconds per call against a 10–50 ms interval, so it is noted only because it grows with run length. When `n == len(arrived)` (the common case: camera timestamps, or all exposure pulses settled), the second copy can be skipped.
- **Importance:** 1 — negligible at realistic frame counts
- **Action:** ignore
- **Solutions:**
  - **F2.1** Pass `arrived` unchanged when `n == len(arrived)` and slice only when frames are held back.
