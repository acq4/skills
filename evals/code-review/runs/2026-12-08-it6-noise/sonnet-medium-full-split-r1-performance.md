# Performance review: acq4/devices/Camera/Camera.py (base 175c16bf..head 8fe76c61)

Assumed rates: partials every 50 ms (20 Hz) for up to ~10 s, so about 200 partials per run. Cameras deliver tens to a few thousand frames per run. Frame lists hold references only, so copying a list copies pointers, not image data.

Checked and found fine:

- `_ExposureEdges.update` is incremental. It examines only the newly settled samples and bisects the edge list, so total work over a run is O(samples), not O(samples x partials).
- `partialResult` takes a non-blocking lock and never waits on the camera.
- `_updatePartial` clears the caches only when the DAQ result object or the frame count changed.
- `taskGUI` copies frames and repaints at most once per throttled repaint, and only for the newest frame.
- `_isPrefixOf` runs once, at the final `getResult()`.

### F1. Each partial copies the whole arrived-frame list twice, even when nothing is new

- **Where:** acq4/devices/Camera/Camera.py:810-813, acq4/devices/Camera/Camera.py:1368-1369
- **Scope:** in-diff
- **Problem:** `peekAtResult()` returns `self._frames[:]`, and `arrived[:n]` copies the list again. The cost is O(frames so far) per partial, so O(N x partials) over a run. At 1000 fps for 10 s that is about 10k pointers x 200 partials x 2 = ~4M pointer copies, a few ms in total. Measured against the 50 ms interval this is small, and it matters only for very high frame rates or very long runs.
- **Importance:** 2 — negligible at realistic rates; only worth changing if the fix is trivial.
- **Action:** ignore
- **Solutions:**
  - **F1.1** Skip the copy when `len(arrived)` equals the current frame count and the DAQ result is unchanged. A cheaper `peekCount()` on the future would allow this.
