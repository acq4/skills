# Performance review: acq4/devices/Camera/Camera.py (175c16bf..8fe76c61)

Rates assumed, from the code and stated intent: `CameraTask.partialResult()` runs once per DAQ chunk per DAQ reader thread (via `Task.emitPartialResults`, acq4/Manager.py:1382–1430), so 20 Hz at the 50 ms updates the PR tested and 100 Hz at 10 ms. Camera tasks run roughly 30–100 fps (up to ~1000 fps when cropped) for seconds to tens of seconds, so 300–10,000+ frames, each typically 0.25–2 MB (512²–1024² uint16). The DAQ exposure row is ~10⁵–10⁶ samples.

The per-chunk work in the diff mostly scales with the new data. `_ExposureEdges.update` looks only at newly settled exposure samples, `daqResult` is the same `TaskResultArray` each time (so `changed` is false unless frames grew), and the dock shows only `frames()[-1]` at ~20 Hz. The one cost that grows quickly is in the result accessors after each partial update.

### F1. Each partial update clears the cached stack, so reading it during a run copies every frame again

- **Where:** acq4/devices/Camera/Camera.py:927–946 (`_clearCaches` called from `_updatePartial` whenever frames grow), 979–984 (`asArray` concatenates all frames), 986–1003 (`asMetaArray`), 1008–1031 (`frameTimes` scans the whole exposure row again)
- **Scope:** in-diff
- **Problem:** The intent advertises the partial `CameraTaskResult` as the live object for analysis modules and programmatic consumers (`AnalysisModule.newPartialFrame`). Every partial that adds frames sets `_arr`, `_marr` and `_frameTimes` back to `None`. The next `asArray()`/`asMetaArray()` then runs `np.concatenate` over every settled frame, and `frameTimes()` re-runs `astype(int32)`/diff/argwhere over the full exposure row (including the unsettled tail), even though `_ExposureEdges` already tracks those edges incrementally.

  So a consumer that reads the stack on each partial does quadratic work. Example: 512×512 uint16 at 100 fps for 10 s with 50 ms partials. Partial *k* holds about 5*k* frames (2.5*k* MB), so 200 partials copy about 0.5 MB × Σ5k ≈ 50 GB. The final result alone is 0.5 GB. The copy runs while `result.lock` is held. `_updatePartial` only tries that lock and skips the update when it fails, so settlement stalls while a consumer rebuilds. `getResult()`'s `_finish` also blocks on the lock.

  No consumer in the repo does this today: the camera dock reads only `frames()[-1]`, and only the tests call `asMetaArray()` on partials. That keeps the importance low. Still, the API offers these methods on the partial object with nothing to warn about the cost.
- **Importance:** 2 — quadratic copying of image data, hit by the first analysis module that reads the stack during a run; no current caller does.
- **Action:** fix
- **Solutions:**
  - **F1.1** Grow the cached stack instead of clearing it. Keep `_arr` as a buffer that doubles its capacity, copy in only the new frames in `_updatePartial`, and return a `[:n]` view. Extend `_frameTimes` from the edges `_ExposureEdges` has already found rather than rescanning the row. Each frame is then copied once over the whole run.
  - **F1.2** Weaker: say in the `asArray`/`asMetaArray`/`frameTimes` docstrings that during a run each call costs O(all frames), and point consumers to `frames()`. This only describes the trap and does not remove it.

### F2. Each partial copies the whole frame list twice

- **Where:** acq4/devices/Camera/Camera.py:810–813 (`peekAtResult()` and then `arrived[:n]`), 1368–1369 (`peekAtResult` returns `self._frames[:]`); acq4/devices/Camera/taskGUI.py:128 (`result.frames()` copies the list to read its last element)
- **Scope:** in-diff (the call sites; `peekAtResult` already existed)
- **Problem:** Each call makes two O(N) list copies on the DAQ reader thread, even when no new frame has arrived or `_settledFrameCount` will return 0. This also delays delivery of every partial. At realistic sizes it is small: 1,000 frames is about 2×8 KB of pointers per partial. At the extreme of 60,000 frames with 10 ms updates it is about 0.4 ms per partial, roughly 4% of one core spent under the GIL.
- **Importance:** 1 — quadratic in principle, negligible at the frame counts this PR targets.
- **Action:** ignore
- **Solutions:**
  - **F2.1** Compute `n` first, return early when it equals the current settled count, and append only `arrived[len(self._frames):n]` to the result's own list (or have the future expose its length and a slice instead of a full copy).
