# Performance review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Rates assumed, taken from the code and the stated intent: `partialResult()` runs once per DAQ chunk while any partial handler is registered (`Manager.Task` only calls it with handlers). That is every 50 ms, or 10 ms as tested on the rig, for runs of about 10 s. Docks repaint at up to ~20 Hz. Camera frames: tens to hundreds per second, 0.5–2 MB each (512²–1024² uint16), so a 10 s run collects roughly 500–2000 frames, 0.25–4 GB.

Checked and fine at these rates:
- `_ExposureEdges` is incremental. Each partial converts and diffs only the newly settled exposure samples, and `completePulses()` is a bisect.
- `daqResult.asarray()` returns the backing array, not a copy.
- `_updatePartial` clears caches only when new frames settled, because the DAQ result is the same object every time.
- The camera dock uses only `frames()[-1]`.
- The per-partial list copies (`peekAtResult()` copies the list, then `arrived[:n]` copies it again) cost microseconds per chunk even with thousands of frames.
- The final `getResult()` path does the same work as before, plus an O(N) identity check in `_isPrefixOf`.

### F1. Partial results rebuild every derived view from scratch after each update, so a consumer that uses `asArray()`/`asMetaArray()`/`frameTimes()` while the task runs pays a quadratic cost

- **Where:** acq4/devices/Camera/Camera.py:927–947 (`_clearCaches`, `_updatePartial`), 979–984 (`asArray`), 986–1002 (`asMetaArray`), 1012–1092 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** The partial result is the object `getResult()` returns, so it exposes the whole `CameraTaskResult` API to the consumers the intent names: analysis modules through `AnalysisModule.newPartialFrame`, and programmatic handlers. Every time new frames settle, `_updatePartial` calls `_clearCaches()`, which throws away `_arr`, `_marr` and `_frameTimes`. The next `asArray()` or `asMetaArray()` then calls `np.concatenate` over all settled frames again. The next `frameTimes()` rebuilds the time array over every frame and converts, diffs and scans the whole exposure row, which is full record length and mostly unsettled zeros mid-run. A consumer that calls `asMetaArray()` on each partial (the call `handleResult` makes on the final result) copies k frames at partial k, which is O(N²) bytes over the run. With 1000 frames of 1 MB at a 50 ms update interval, each call late in the run copies about 1 GB and takes hundreds of ms, 20 times a second. That is far beyond the interval: the handler blocks the DAQ reader thread, which delays every later partial for every device. While it runs, a concurrent `_updatePartial` hits `tryLock` and skips the update. No consumer in the tree does this today; the dock reads only the newest frame. But the API invites it, and nothing warns that it costs the whole record per call.
- **Importance:** 3 — the intent advertises partial results to analysis modules and programmatic consumers, and the obvious way to use a camera result costs O(whole record) per partial.
- **Action:** fix
- **Solutions:**
  - **F1.1** Extend the caches instead of discarding them, so each partial costs only its new frames. Keep `_arr` as a capacity-doubling buffer and copy only frames `[len(old):len(new)]` into it; `asArray()` returns a view of the filled prefix. Build frame times for settled frames from `CameraTask._exposureEdges`, which already holds the on-edge indices incrementally, and append to them. `_finish` can then do the final rebuild once, as now. This removes the repeated work instead of warning about it.
  - **F1.2** Narrow the contract: say that while `isComplete()` is False only `frames()` and `settlement()` are cheap, and make `asArray()`/`asMetaArray()`/`frameTimes()` refuse to run, or warn, on an incomplete result. This is worse than F1.1: it removes the trap but takes away the array view that analysis consumers of a partial camera result most likely want.
