# Simplicity review: acq4/devices/Camera/Camera.py (175c16bf..8fe76c61)

Lens: simplicity. Scope: Camera.py only.

### F1. Exposure edge detection is a second, incremental copy of the rule in `_computeFrameTimes`

- **Where:** acq4/devices/Camera/Camera.py:865-905 (`_ExposureEdges`), acq4/devices/Camera/Camera.py:1030-1050 (`_computeFrameTimes` edge extraction)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` carries six pieces of state (`_scanned`, `_last`, `_onEdges`, `_lastOff`, `_row`, `_startsHigh`) to re-implement the on-edge/off-edge rule that `_computeFrameTimes` already applies. The two copies must be kept in sync by hand. They are not quite the same. The docstring says an off-edge is a drop of more than 0.5, but `_computeFrameTimes` collects off times with `exd < 0.5`, which is every non-rising sample. A reader has to work out whether the difference matters.
- **Importance:** 3 — a second copy of a signal-processing rule with a subtle mismatch is a maintenance trap, though the class is small and self-contained.
- **Action:** fix
- **Solutions:**
  - **F1.1** Extract one module-level helper, `exposureEdges(ex, startsHigh)` returning on/off sample indices. Call it from `_computeFrameTimes` and, on the settled prefix, from `_settledFrameCount`. This removes the incremental state, because rescanning the settled prefix at partial-result rate is O(n) numpy work. Only the `completePulses` count remains.
  - **F1.2** If incremental scanning is needed for cost, keep the class but make `_computeFrameTimes` use it too, so there is a single implementation.

### F2. `_resultComplete` is stored state that duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** `getResult()` sets `resultObj` and `_resultComplete` together under `_partialLock`, and `CameraTaskResult._finish`/`complete=True` already sets `_complete`. The task-level flag can be derived. Two flags that must be flipped together can drift apart.
- **Importance:** 2 — small, but easy to remove.
- **Action:** fix
- **Solutions:**
  - **F2.1** Replace the flag with a `_isComplete()` check: `self.resultObj is not None and self.resultObj.isComplete()`. Delete `_resultComplete`.

### F3. `getattr(self._future, "peekAtResult", None)` guards a case the task already knows about

- **Where:** acq4/devices/Camera/Camera.py:810-811
- **Scope:** in-diff
- **Problem:** Only fixed-count acquisitions use a future without `peekAtResult`. `fixedFrameCount` is already the explicit test in `settleSpecs`. Duck-typing here hides that coupling and makes the "no partial frames" case implicit.
- **Importance:** 2 — a minor clarity cost.
- **Action:** fix
- **Solutions:**
  - **F3.1** Use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`.

### F4. Fallback branch in `getResult` for "final frames do not extend the partial result"

- **Where:** acq4/devices/Camera/Camera.py:775-784, `_isPrefixOf` at ~954
- **Scope:** in-diff
- **Problem:** Partial frames come from slices of the same growing frame list the future later resolves, so the prefix property holds by construction. `_isPrefixOf` (an identity comparison over every frame), the warning, and the construct-a-new-object path all guard a case that should not happen. If it ever did, the new object would silently break the stated "the partial result is the final result" guarantee, instead of failing loudly as the intent says other mismatches do. That is complexity for a path that is both unreachable and unsafe.
- **Importance:** 2 — defensive code the problem doesn't need.
- **Action:** ask_human
- **Solutions:**
  - **F4.1** Drop `_isPrefixOf` and the fallback, and have `_finish` raise if the invariant is violated. Or keep a cheap `len` check only.

### F5. `_clearCaches` duplicates the cache initialisation in `__init__`

- **Where:** acq4/devices/Camera/Camera.py:~917-929
- **Scope:** in-diff
- **Problem:** The same four attributes are set to their empty values in `__init__` and in `_clearCaches`.
- **Importance:** 1 — trivial.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Call `self._clearCaches()` from `__init__`.
