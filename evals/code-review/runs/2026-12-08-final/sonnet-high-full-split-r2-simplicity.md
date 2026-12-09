# Simplicity review: acq4/devices/Camera/Camera.py (175c16bf..8fe76c61)

Lens: simplicity. Assumes the change works. Only Camera.py was in scope; `partial_results.py`, `DAQGenericTask`, and the `peekAtResult` future were read for context.

### F1. `_ExposureEdges` is a second, incremental copy of the exposure edge-detection rule that `_computeFrameTimes` already has

- **Where:** acq4/devices/Camera/Camera.py:865–905 (`_ExposureEdges`), 826–850 (`_preciseTimingApplies`, `_settledFrameCount`), and `_computeFrameTimes` (about 1019–1050)
- **Scope:** in-diff
- **Problem:** The rule for what counts as an on-edge or off-edge in the exposure row now exists twice: once in `_computeFrameTimes` and once, incrementally, in `_ExposureEdges`. The incremental version needs four pieces of carried state (`_scanned`, `_last`, `_onEdges`, `_lastOff`), a lazily created instance on the task, a `bisect` import, and special handling for the first chunk versus later chunks (stitching `_last` across the chunk boundary). The two copies already disagree. The docstring says an off-edge is "less by more than 0.5", and the code uses `exd < -0.5`. `_computeFrameTimes` uses `exd < 0.5`, which is true for every non-rising sample. The "triggered and exposure buffered" condition is also written three times: in `_preciseTimingApplies`, in `settleSpecs`, and in the `_computeFrameTimes` branch. The saving is only an O(settled) vectorised scan per partial, which is small next to the `np.concatenate` and `Frame` list copies the camera path already does.
- **Importance:** 3 — adds a stateful class and a duplicated rule to avoid a cheap rescan, and the duplicated rule has already drifted.
- **Action:** fix
- **Solutions:**
  - **F1.1** Drop the carried state. Extract one pure helper, `_exposureEdgeIndices(ex_int32, startsHigh) -> (onInds, offInds)`. Have `_computeFrameTimes` use it on the full row, and have `_settledFrameCount` use it on the settled prefix `[0:settled]` each time. Then count `bisect_left(onInds, offInds[-1])` or the equivalent. This removes `_ExposureEdges`, `self._exposureEdges`, the `bisect` import, and the first-chunk/later-chunk split.
  - **F1.2** If the incremental scan has to stay, make `_computeFrameTimes` use `_ExposureEdges` on the full row too, so the rule is defined once. Keep the on/off thresholds identical in both places.

### F2. Final-frames "is this a prefix of the partial?" check and fallback to a new object

- **Where:** acq4/devices/Camera/Camera.py:775–785 (`getResult`), `_isPrefixOf` (about 951–954)
- **Scope:** in-diff
- **Problem:** `getResult` verifies with an O(n) identity scan that the final frames extend the partial frames. If they don't, it logs and builds a brand-new `CameraTaskResult`. That branch cannot happen with the current future. `FrameAcquisition` only appends to `_frames`, `peekAtResult()` returns a copy of that list, and the final `wait()` resolves with the same list, so the partial is always a prefix. The fallback also contradicts the stated intent ("raises instead of returning a different object"). It adds a method and a branch that are untested in practice and keep two result-construction paths (`CameraTaskResult(...)` and `_finish`).
- **Importance:** 2 — dead defensive code and a second construction path. Easy to remove.
- **Action:** fix
- **Solutions:**
  - **F2.1** Delete `_isPrefixOf` and the fallback. If `resultObj is None`, construct a complete result. Otherwise call `_finish(frames, daqResult)`.
  - **F2.2** If the invariant needs enforcing, replace the fallback with a raise to match the stated "loud failure" contract. This still removes the second construction path.

### F3. `_resultComplete` stores what `resultObj.isComplete()` already says

- **Where:** acq4/devices/Camera/Camera.py:629–630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** `_resultComplete` is set in the same critical section where `_finish()` or the constructor calls `_setComplete()`, so it is a second copy of `resultObj.isComplete()`. Having both means there are two sources of truth to keep in step. The change also leaves `resultObj` non-None but incomplete for the whole run, so the old "`resultObj is None` means not done" test had to be replaced.
- **Importance:** 2 — small redundant state.
- **Action:** fix
- **Solutions:**
  - **F3.1** Replace the flag with a derived check, e.g. `self.resultObj is not None and self.resultObj.isComplete()` (a small `_isFinished()` helper), and delete the field.

### F4. Duck-typed `getattr(self._future, "peekAtResult", None)` where the task already knows which case it is in

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** The only future without `peekAtResult` is the fixed-count one, and `fixedFrameCount is not None` already identifies it. `settleSpecs` branches on `fixedFrameCount` explicitly. This site instead probes the attribute at runtime. That leaves two different ways of saying "fixed-count acquisitions have no partial frames", and a reader has to infer the link from the comment.
- **Importance:** 2 — indirection that an existing condition removes.
- **Action:** fix
- **Solutions:**
  - **F4.1** Write `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`.

### F5. Cache-reset lines duplicated between `__init__` and `_clearCaches`; the frame list is copied twice per partial

- **Where:** acq4/devices/Camera/Camera.py:919–929 (`__init__`, `_clearCaches`), 806–813, `_updatePartial`
- **Scope:** in-diff
- **Problem:** `__init__` sets `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` by hand, and `_clearCaches` repeats the same four assignments. Separately, each partial copies the full frame list twice (`peekAtResult()` returns `_frames[:]`, then `arrived[:n]` slices it again), and `_updatePartial` then replaces `self._frames` wholesale and compares lengths to detect change. This is minor, and the cost only matters for long recordings.
- **Importance:** 1 — marginal.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Call `self._clearCaches()` from `__init__` instead of repeating the four assignments.

## Not raised

- Splitting `frameTimes()` into a locking wrapper plus `_computeFrameTimes()` is an acceptable way to keep the dedent small. The recursive lock would allow a single method, but the saving is trivial.
- Having both `_partialLock` and the result's own `lock` is a layered design, but the two locks protect different things: which object is current versus the cached arrays. It reads as intentional.
