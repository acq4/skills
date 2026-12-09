# Performance review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Rates assumed from the stated intent and code: partials every 10–50 ms for runs of up to ~10 s (200–1000 partials), cameras at up to ~100–1000 frames per run, DAQ records of ~10^5 samples per channel.

Per-partial costs on the reader thread are small at these rates:
- `peekAtResult()` copies the frame list and `arrived[:n]` copies it again: O(frames) pointer copies per partial, about 10^5–10^6 reference copies over a whole run. Negligible.
- `_ExposureEdges.update` scans only newly settled samples. `MetaArray.asarray()` returns the backing ndarray, so there is no copy, and `completePulses()` is a bisect. This is linear over the run.
- `DAQGenericTask.partialResult()` returns the same in-place object every time, so `_updatePartial` clears caches only when the settled frame count grows.
- `partialResult()` takes its lock with a non-blocking acquire and never waits on the camera.
- The camera dock reads only `frames()[-1]`, behind a repaint throttle.

### F1. Each settled-frame growth throws away the `asArray()`/`frameTimes()` caches, so any consumer that reads them on every partial redoes all the work each time

- **Where:** acq4/devices/Camera/Camera.py:927–948 (`_clearCaches`, `_updatePartial`), 979–984 (`asArray`), 1008–1035 (`frameTimes`/`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_updatePartial` calls `_clearCaches()` whenever frames are added. After that, `asArray()` concatenates every settled frame again: an O(frames × frame size) copy, which adds up to quadratic cost over a run. `_computeFrameTimes()` re-diffs the whole exposure row, not just the settled prefix. Take a 512×512 uint16 camera at 100 fps over 10 s with 50 ms partials: an `AnalysisModule.newPartialFrame` that calls `asArray()`/`asMetaArray()` on each partial copies about 0.5 GB per run instead of 0.5 MB per partial. Nothing in the repo does this today: the camera dock uses `frames()[-1]` and the default `newPartialFrame` does nothing. So this is a trap for future consumers, not a cost the change pays now.
- **Importance:** 2 — no current caller pays it, but the docstring invites analysis modules to read the live result.
- **Action:** ignore
- **Solutions:**
  - **F1.1** Say in `CameraTaskResult`'s docstring that `asArray()`/`asMetaArray()` rebuild from scratch while the task runs, and that live consumers should read `frames()`.
  - **F1.2** If a consumer needs it, extend `_arr` incrementally (preallocate or concatenate only the new frames) rather than clearing it.
