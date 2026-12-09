# Performance review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf4..claude/partial-task-results 8fe76c610)

Sizes and rates assumed. Partials arrive once per DAQ chunk, for example every 50 ms, so about 200 over a 10 s run. Camera tasks typically run at tens to a few hundred fps, giving hundreds to a few thousand frames. Frames are around 512x512 to 2048x2048 uint16, so 0.5 to 8 MB each. Every partial calls `CameraTask.partialResult()` on the DAQ reader thread. The in-tree camera dock reads only `frames()[-1]`. `AnalysisModule.newPartialFrame` is a no-op by default, and its docstring invites subclasses to read the settled part of each device result.

Checked and left out as negligible:
- Each partial makes two O(nFrames) pointer-list copies (`peekAtResult()` and `arrived[:n]`), and the dock makes a third with `frames()`. Even 60k frames costs well under a millisecond per partial.
- `_ExposureEdges.update` is incremental. It converts only the newly settled slice of the exposure row, and `completePulses()` is a bisect.
- `DAQGenericTask.partialResult()` returns the same `TaskResultArray` on every call, so `_updatePartial` clears its caches only when frames are added.
- The final `_isPrefixOf` check is one O(nFrames) identity scan.

### F1. Reading a partial result as a stack rebuilds the whole stack on every partial, holding the result lock

- **Where:** acq4/devices/Camera/Camera.py:933–948 (`_updatePartial` -> `_clearCaches`), 980–985 (`asArray`), 987–1003 (`asMetaArray`), 1008–1010 (`frameTimes`)
- **Scope:** in-diff
- **Problem:** Each time frames are added, `_updatePartial` drops `_arr`, `_marr` and `_frameTimes`. A partial consumer that calls `asArray()` or `asMetaArray()` then runs `np.concatenate` over every settled frame again, so the total bytes copied grow with the square of the run length. Example: 300 frames of 512x512 uint16 (150 MB in all), read at the ~20 Hz throttle, comes to about 200 rebuilds averaging 75 MB each, roughly 15 GB of memcpy and allocation churn in 10 s. All of it happens while holding `self.lock`. `_updatePartial` only uses `tryLock`, so while a rebuild runs the reader thread skips that chunk's update and settlement lags. No in-tree consumer does this today: the dock uses `frames()[-1]`, and the tests call `asArray()` on partials only at small sizes. But the partial API (the `CameraTaskResult` docstring and the `newPartialFrame` docstring) presents the object as readable mid-run with no warning about cost.
- **Importance:** 2 — a latent quadratic cost for a plausible future consumer; nothing in-tree hits it.
- **Action:** fix
- **Solutions:**
  - **F1.1** Add a line to the `CameraTaskResult` docstring: on a running result, `asArray()`/`asMetaArray()` rebuild the full stack whenever frames are added, so per-partial consumers should read `frames()[k:]` incrementally.
  - **F1.2** Make `asArray()` extend the cached array with only the newly settled frames (for example a preallocated or doubling buffer, returning a view). This needs care, because the final `_finish` must still produce the same object/values the old code did.
