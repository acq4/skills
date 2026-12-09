# Performance review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Rates and sizes assumed: `partialResult()` runs once per DAQ chunk, so 20 times a second at 50 ms updates and 100 times a second at 10 ms. Over a 10 s run that is 200 to 1000 calls. Frame counts per task go from tens to a few thousand: about 1000 at 100 fps, and about 10^4 for a fast camera running at 1 kHz. The exposure row has the same length as the DAQ record, 10^5 to 10^6 samples.

The hot path holds up. `_ExposureEdges` scans only samples it has not seen before, and its lookup is a bisect, so exposure detection costs O(new samples) per chunk with no rescans. The try-lock calls never block the reader thread. `_isPrefixOf` and `_finish` each run once per task. Neither finding below is worth acting on at realistic sizes.

### F1. Each partial copies the whole frame list twice, even when no new frame settled

- **Where:** acq4/devices/Camera/Camera.py:810–813 (`peek()` → `peekAtResult()` returns `self._frames[:]`, at line 1368; then `arrived[:n]`), plus `_updatePartial` at 933–948
- **Scope:** in-diff
- **Problem:** Every reader-thread chunk builds one full copy of the arrived-frame list and a second copy of the settled prefix. When `n` has not changed, `_updatePartial` throws the second copy away. The camera dock's `_showLiveImage` then calls `result.frames()` and makes a third copy, just to read `[-1]` (it is throttled to about 20 Hz). The cost is O(frames) pointer copies per chunk. Even in the worst case (1 kHz camera, 10 ms updates, 10 s run) that comes to about 10^7 pointer copies in total, a few tens of ms across the whole run. At the typical 100 fps and 50 ms it is about 4×10^5 copies, which is negligible. It also runs under `_partialLock`, but only against `getResult()`, so it delays no other partial.
- **Importance:** 1 — real repeated work, but it stays negligible even at extreme frame rates and chunk rates.
- **Action:** ignore
- **Solutions:**
  - **F1.1** Compare `n` against `self.resultObj.settlement()['frames']` and slice only when it has grown. `peekAtResult` could also return only `len()` plus a prefix slice, so the full copy is skipped.

### F2. Every settled-frame update clears the derived caches, so a partial consumer of `asArray()`/`frameTimes()` pays O(n) per partial

- **Where:** acq4/devices/Camera/Camera.py:927–931 (`_clearCaches`), 943–946 (called whenever frames grow or `daqResult` changes), 981–984 (`asArray` concatenates every frame), 1012–1060 (`_computeFrameTimes` rescans the whole exposure row)
- **Scope:** in-diff
- **Problem:** The partial result is the same object as the final one, and `_updatePartial` drops `_arr` and `_frameTimes` on every growth. Any consumer that calls `asArray()`, `asMetaArray()` or `frameTimes()` on a partial therefore re-concatenates all frames (each one a full image, e.g. 4 MB at 1–2 MP uint16) and rescans the full exposure record. Over the run that is O(n²): 200 partials × up to 1000 frames is about 10^5 image copies, which runs to hundreds of GB of memcpy. No in-tree consumer does this today. The camera dock reads only `frames()[-1]`, and the full-result calls in Scanner/DeviceGui.py and taskGUI.handleResult only run on the final result. However, the stated intent advertises partials to `AnalysisModule.newPartialFrame` and programmatic consumers, and nothing in `CameraTaskResult`'s docstring warns them off these methods.
- **Importance:** 2 — a latent quadratic trap for the consumers the feature invites. Nothing hits it yet.
- **Action:** ignore
- **Solutions:**
  - **F2.1** Add a line to `CameraTaskResult`'s docstring saying that `asArray()`/`asMetaArray()`/`frameTimes()` rebuild from scratch on every partial, and that live consumers should use `frames()`.
  - **F2.2** If a live consumer ever needs them, extend `_arr` incrementally by appending the newly settled frames instead of clearing it.
