# Performance review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: performance. Sizes and rates assumed from the code and the stated intent: partials every 50 ms (10 ms at the fastest tested), a 10 s run giving about 200 partials, a camera at 20–100 fps (200–1000 frames per run), frames of 0.5–2 MB (512²–1024² uint16), and an exposure channel sampled at 10–100 kHz (100 k–1 M samples per record).

The hot path that ships is cheap. `CameraTask.partialResult()` runs only when a partial-result handler is registered (`Task.emitPartialResults` returns early otherwise), so a task without `updateInterval` costs nothing extra. On each partial it does the following, none of which costs more than microseconds at these sizes:

- two list copies of up to about 1000 references (`peekAtResult()`, then `arrived[:n]`);
- one incremental scan of only the newly settled exposure samples (`_ExposureEdges.update`);
- a `bisect` over the on-edge list;
- a few dict lookups.

`MetaArray.asarray()` returns the backing ndarray without copying, and the DAQ result is the same object on every call, so `_updatePartial` clears caches only when the number of frames grows. The camera dock reads only `frames()[-1]`, throttled to about 20 Hz. `getResult()` adds only an O(N) identity check (`_isPrefixOf`). The one finding below is about a cost the design leaves to consumers.

### F1. A live result recomputes its whole array and frame times from scratch after every partial that adds frames

- **Where:** acq4/devices/Camera/Camera.py:927–945 (`_clearCaches`, `_updatePartial`), 979–1002 (`asArray`, `asMetaArray`), 1012–1041 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_updatePartial` calls `_clearCaches()` whenever new frames settle, which during acquisition is nearly every partial. Afterwards, `asArray()` concatenates every settled frame again, `asMetaArray()` rebuilds the array and the times, and `_computeFrameTimes()` scans the whole exposure row again.
  - That scan covers the full preallocated record, not just the settled prefix: it converts to int32, takes `diff`, and runs two `argwhere`. The `exd < 0.5` one is pre-existing and collects an index for nearly every sample.
  - The intent offers this object to analysis modules (`AnalysisModule.newPartialFrame`) and to programmatic handlers, and says they get "the object `getResult()` will return". Handlers registered with `Task.addPartialResultHandler` run on the DAQ reader thread.
  - So a consumer that calls `asMetaArray()` or `frameTimes()` on each partial does O(N) work per partial and O(N²) work over the run.
  - Example: 200 partials over 10 s at 20 fps with 2 MB frames gives a 400 MB final array. The copies add up to about 200 × 200 MB ≈ 40 GB of memcpy, roughly 4–8 s of CPU on the reader or GUI thread. Each partial also makes a transient allocation of up to 400 MB, and the GIL is held through `np.concatenate`, which starves frame collection.
  - It also does not match the change's own principle for DAQ results, "only compute what is not yet settled". Settled frames and their times are final by design; `test_partial_frame_times_are_final_times` checks exactly that.
  - Nothing in the tree hits this today: the dock uses `frames()[-1]`, and the default `newPartialFrame` does nothing. That is why the importance is low.
- **Importance:** 2 — real quadratic cost, but only for a consumer pattern that nothing in the tree uses yet.
- **Action:** fix
- **Solutions:**
  - **F1.1** Say in the `CameraTaskResult` docstring (and the `newPartialFrame` docstring) that on a live result `asArray()`, `asMetaArray()` and `frameTimes()` rebuild everything on each call, and that consumers should use `frames()` and `settlement()['frames']` while the task runs. This weakens the contract to match the code.
  - **F1.2** Extend the caches instead of clearing them:
    - Keep `_arr` in a buffer whose capacity doubles, and copy only the new frames into it. `asArray()` returns a view of the filled part.
    - Extend `_frameTimes` from the settled exposure edges that `_ExposureEdges` already tracks.
    - Rebuild in full only in `_finish`, which is where frames without pulses can get extrapolated times.
