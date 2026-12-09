# Simplicity review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

### F1. Incremental `_ExposureEdges` class where recomputing over the settled prefix would do

- **Where:** acq4/devices/Camera/Camera.py:632, 839–850, 865–903
- **Scope:** in-diff
- **Problem:** Deciding how many frames are settled needs one number: how many on-edges in the settled part of the exposure row are followed by an off-edge. The change keeps a stateful helper class for this, stored on the task and created lazily. It tracks five fields (`_scanned`, `_last`, `_onEdges`, `_lastOff`, `_row`), has a special first-chunk branch that stitches across chunk boundaries with `np.concatenate`, and uses `bisect`. All that state exists only to avoid rescanning samples. But a whole recording's exposure row is small: 10 s at 10 kHz is 100k samples, and one `np.diff` over it every 50 ms takes well under a millisecond. The incremental version brings two imports, a task attribute and a class with a chunk-boundary edge case that needs its own tests. It also restates `frameTimes()`'s edge rule in a second place. That copy has already drifted: its docstring says it "uses CameraTaskResult.frameTimes()' edge rule", but the off-edges it detects use `exd < -0.5` (line 895), while `frameTimes()` uses `exd < 0.5` (line 1048).
- **Importance:** 3: a sizeable stateful mechanism to save work that costs almost nothing, and it already disagrees with the code it claims to copy.
- **Action:** fix
- **Solutions:**
  - **F1.1** Replace the class with a function such as `_completePulses(ex, startsHigh)` that runs on `daqResult.asarray()[row, :nSettled]` every partial: compute `exd = np.diff(ex.astype(np.int32))`, find the on-edges (adding sample 0 when `startsHigh and ex[0] > 0.5`) and the last off-edge, then return `np.searchsorted(on, lastOff)`. This removes `_exposureEdges`, `bisect` and the chunk-stitching branch. Better still, pull out an edge helper that `_computeFrameTimes` shares, so the edge rule lives in one place.

### F2. `_resultComplete` stores state that `resultObj.isComplete()` already holds

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** `self._resultComplete` is set to True in the same locked block that calls `result._finish()` or builds a complete `CameraTaskResult`. Both of those mark the result complete through `SettlementMixin._setComplete()`. So the flag always equals `self.resultObj is not None and self.resultObj.isComplete()`. Keeping a second copy of a fact means any future path that completes or replaces the result has to update both, or they drift apart.
- **Importance:** 2: a redundant flag across five sites, cheap to remove.
- **Action:** fix
- **Solutions:**
  - **F2.1** Drop `_resultComplete` and add a small `_isComplete()` that returns `self.resultObj is not None and self.resultObj.isComplete()`. Use it in `getResult()` and in both checks in `partialResult()`.

### F3. Unreachable "not a prefix" fallback that silently returns a different object

- **Where:** acq4/devices/Camera/Camera.py:775–783, 949–952
- **Scope:** in-diff
- **Problem:** The partial frames come from `FrameAcquisitionFuture.peekAtResult()`, which returns `self._frames[:]`. The final frames come from `wait()`, which resolves with that same append-only `self._frames` list. So partial frames are always a prefix of the final ones, by object identity. Fixed-count futures publish no frames, so an empty prefix holds trivially there too. The `_isPrefixOf` method, the warning and the "return a new object" branch defend against a case the future cannot produce. If that case did happen, the branch would contradict the stated design ("Loud failures … raises instead of returning a different object"), because it logs a warning and hands back an object that consumers of the partials never saw.
- **Importance:** 3: dead defensive code, and its one behaviour goes against the PR's own failure policy.
- **Action:** fix
- **Solutions:**
  - **F3.1** Remove `_isPrefixOf` and the fallback branch, and always `_finish()` the existing result (or build one if none exists).
  - **F3.2** If a check is wanted, make it raise, as the DAQ path does, rather than swap objects.

### F4. Duck-typed `getattr(..., "peekAtResult")` repeats a condition the task already knows

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** The code probes the future for `peekAtResult` to tell a fixed-count acquisition apart, and the comment explains the probe. But the task already branches on `self.fixedFrameCount is not None` to choose which future to create (lines 711, 730) and in `settleSpecs()` (line 821). Asking the object about its type, when the task knows which one it built, is indirection and needs a comment to explain it.
- **Importance:** 2: small, but a direct condition would remove both the comment and the `getattr`.
- **Action:** fix
- **Solutions:**
  - **F4.1** Use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`.

### F5. `_clearCaches()` repeats the cache initialisation in `__init__`

- **Where:** acq4/devices/Camera/Camera.py:918–921, 927–931
- **Scope:** in-diff
- **Problem:** `__init__` sets `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` by hand, and the new `_clearCaches()` sets the same four fields again. Adding a cache later means editing both places.
- **Importance:** 2: minor duplication with an obvious fix.
- **Action:** fix
- **Solutions:**
  - **F5.1** Call `self._clearCaches()` from `__init__` in place of the four assignments.
