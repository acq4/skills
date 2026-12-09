# Performance review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Assumed rates, from the stated intent: partials every 50 ms (20 Hz) for up to 10 s, so about 200 partials; camera at 30-100 fps, so up to about 1000 frames per record. Exposure row: tens of kHz of DAQ samples.

Checked and found cheap enough to leave out:
- `partialResult()` copies the arrived-frame list twice per chunk (`peekAtResult()` slice, then `arrived[:n]`). That is O(frames) pointer copies per partial, about 100k pointers over a 10 s run. Negligible.
- `_ExposureEdges.update()` is incremental: it casts and diffs only the newly settled slice and carries the last sample across chunks. `completePulses()` is a bisect. This is O(new samples) per chunk, so no rescans of the whole exposure row.
- `_isPrefixOf()` is one O(frames) identity walk at `getResult()`.
- `daqResult.asarray()` is a view, not a copy. The non-blocking `_partialLock` means a slow camera or consumer drops partial updates instead of stalling the reader thread.
- Nothing in the camera path calls `frameTimes()` or `asMetaArray()` on a partial result. The camera dock's live view uses only `frames()[-1]`.

### F1. Each partial update discards the result's cached arrays, so any consumer that reads the whole settled stack re-concatenates all frames every partial

- **Where:** acq4/devices/Camera/Camera.py:927-946 (`_clearCaches`, `_updatePartial`), 979-996 (`asArray`/`asMetaArray`), `frameTimes()`
- **Scope:** in-diff
- **Problem:** `_updatePartial` clears `_arr`, `_marr` and `_frameTimes` whenever a new frame settles. `asArray()` builds its cache with `np.concatenate` over every settled frame. A consumer that calls `asArray()`, `asMetaArray()` or `frameTimes()` on the live result at 20 Hz therefore copies the whole settled stack each time: 1000 frames of 1-2 MB is 1-2 GB copied per partial, growing linearly over the run. `frameTimes()` in precise mode also re-casts and re-scans the entire exposure row. No current caller does this. The cost is latent, because `AnalysisModule.newPartialFrame` hands analysis modules the live `CameraTaskResult` and the docstring only says to read the settled part, and `Imaging.update()` already uses `frameTimes()` and the array methods. A module written against the new hook could easily hit it.
- **Importance:** 2 — real but only reachable by a future caller, and the final result is unaffected.
- **Action:** log_friction
- **Solutions:**
  - **F1.1** Note on `newPartialFrame` / `CameraTaskResult` that on a partial result only `frames()` and `settlement()` are cheap, and that `asArray()`, `asMetaArray()` and `frameTimes()` cost O(settled frames) per call.
  - **F1.2** If a consumer appears, append new frames to the cached array (a preallocated buffer, or chunked append) instead of invalidating it.
