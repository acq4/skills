# Performance review: acq4/devices/Camera/Camera.py (175c16bf..8fe76c61)

Lens: performance. Scope: `acq4/devices/Camera/Camera.py` only.

## Sizes and rates assumed

- `CameraTask.partialResult()` runs once per DAQ chunk, on the reader thread: every 50 ms in the stated rig tests, and at 10 ms in the fastest case. That is 20 to 100 calls a second, or 200 to 1000 calls in a 10 s run.
- Frame counts: from tens of frames to a few thousand (for example 100 fps over 10 s gives 1000 frames; a fast camera over a long recording gives more). Exposure row: 10 s at 10 to 100 kHz gives 1e5 to 1e6 samples.
- Consumers on this path: the camera dock (`taskGUI.handlePartialResult`) deduplicates on `(id(result), settlement()['frames'])` and repaints at about 20 Hz. Its repaint calls `result.frames()` and draws only the last frame. No in-tree consumer calls `asArray()`, `asMetaArray()` or `frameTimes()` on a partial.

## What checks out

- `_ExposureEdges.update` is incremental. Each call converts only the newly settled samples `[_scanned, nSettled)` with `astype(np.int32)` and diffs them against one carried-over sample, so the full run costs O(total samples), not O(samples x chunks). `daqResult.asarray()` returns the MetaArray's underlying array without copying. `completePulses()` is a bisect over the edge list. At 1e6 samples this is well below a millisecond per chunk.
- The column lookup (`listColumns("Channel").index("exposure")`) runs once, because `_ExposureEdges` is cached on the task.
- `_updatePartial` clears the derived caches (`_arr`, `_marr`, `_frameTimes`) only when the frame list grows or the DAQ object changes. The DAQ result is filled in place and keeps its identity, so in practice the caches are cleared only when frames grow. Because nothing calls the expensive accessors (`asArray`'s `np.concatenate`, `frameTimes`) on a partial, the per-partial cost does not grow quadratically. The accessors are still computed once, at the end.
- `partialResult()` takes `_partialLock` non-blocking and `_updatePartial` uses `tryLock`, so a slow consumer holding the result lock makes partials skip rather than stall the DAQ reader thread.
- `getResult()` makes one O(n) identity scan in `_isPrefixOf`, once per task. This is negligible.

## Findings

### F1. Each partial copies the whole frame list twice

- **Where:** acq4/devices/Camera/Camera.py:810–813 (`peek()` returns `self._frames[:]` at Camera.py:1368–1369; then `arrived[:n]`)
- **Scope:** in-diff
- **Problem:** Every chunk, `partialResult()` copies the acquisition's full frame list (`peekAtResult` returns a copy), slices it again to the settled count, and keeps the second copy as `_frames`. It does this even when no new frame has settled. Over a run this is O(frames x partials) pointer copies: 1000 frames x 1000 partials x 2 is about 2e6 pointer copies, a few ms of CPU in total, spread over 10 s. This is negligible at the stated rates. It would only matter for runs with tens of thousands of frames at 10 ms updates, and even then it costs tens of microseconds per chunk on the reader thread.
- **Importance:** 1 — real, but negligible at any realistic frame count and update rate.
- **Action:** ignore
- **Solutions:**
  - **F1.1** If it ever shows up in profiles: before copying, compare the settled count with `len(self.resultObj._frames)` and skip the copy when it has not grown, or read `len(future._frames)` first and slice only once.

No other performance issues in scope rise above negligible.
