# Performance review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Sizes and rates assumed: `CameraTask.partialResult()` runs once per DAQ chunk through `Task.emitPartialResults` (every `updateInterval`, 10–50 ms, so 20–100 Hz). A 10 s record at 100 fps gives about 1000 frames. A 512×512 uint16 frame is 0.5 MB, so the record holds about 500 MB of frame data.

The per-chunk path itself costs little. `peekAtResult()` plus `arrived[:n]` copies two lists of up to about 1000 pointers each, which takes microseconds. `_ExposureEdges.update` is incremental: it converts and diffs only the newly settled exposure samples, and `completePulses()` is a bisect. The DAQ result is the same object filled in place, so `_updatePartial` clears its caches only when the frame count grows. `_isPrefixOf` and `_finish` run once per task. The camera dock's live path calls `result.frames()[-1]` under a 20 Hz throttle, which is cheap. Only one finding is left.

### F1. Calling `asArray()`/`asMetaArray()` on a partial result rebuilds the whole frame stack after every update

- **Where:** acq4/devices/Camera/Camera.py:933–946, 979–1004 (also 1008–1012 for `frameTimes()`)
- **Scope:** in-diff
- **Problem:** `_updatePartial` clears `_arr`/`_marr`/`_frameTimes` whenever more frames settle. The next `asArray()` then calls `np.concatenate` over every settled frame again. The intent invites programmatic consumers and `AnalysisModule.newPartialFrame` to read the live result, and `asMetaArray()` is the usual way to read a `CameraTaskResult`. A consumer that calls it on each partial does O(N) copying per partial, which is O(N²) over the run. At the sizes above, with 200 partials at 50 ms, that is about 50 GB of memcpy and a new allocation of up to 500 MB each time. The copies run on the DAQ reader thread, or the GUI thread for a dock, while acquisition is in progress. That delays every later partial and adds memory pressure next to the 500 MB the camera already holds. `frameTimes()` is rebuilt the same way, but its cost is small (a Python list over the frames plus one pass over the exposure trace). No in-repo consumer does this today: the camera dock uses `frames()[-1]` and the default `newPartialFrame` is a no-op. So the cost is latent, and nothing documents it.
- **Importance:** 2 — No caller pays this today. It is a trap only for future partial consumers, and documenting it is easy.
- **Action:** ignore
- **Solutions:**
  - **F1.1** Say in the `asArray()`/`asMetaArray()` docstrings (or the class docstring) that on a partial result they copy every settled frame, and that live consumers should read `frames()` or the newest frame instead.
  - **F1.2** Grow `_arr` in place instead of clearing it: keep a preallocated or doubling buffer and copy only frames that are new since the last call. Do this only if a live consumer that needs the stack appears.
