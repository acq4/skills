# Simplicity review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

### F1. `_ExposureEdges` is an incremental copy of `frameTimes()`' edge detection, and the copy has already drifted

- **Where:** acq4/devices/Camera/Camera.py:865–906 (`_ExposureEdges`), 840–850 (`_settledFrameCount`), 1032–1049 (`_computeFrameTimes` edge extraction)
- **Scope:** in-diff
- **Problem:** To count settled frames, the change adds a 40-line stateful class (`_scanned`, `_last`, `_onEdges`, `_lastOff`, two branches for the first and later chunks with different index bases, plus a lazily cached instance on the task) that re-implements the on/off-edge rule from `_computeFrameTimes`. Its docstring says it uses frameTimes' rule, but it doesn't: frameTimes takes off-edges as `exd < 0.5` (any non-rising sample), while `_ExposureEdges` uses `exd < -0.5`. So two copies of "where are the exposure pulses" already disagree. The incremental approach saves very little: rescanning the settled prefix of one int row (e.g. 100k samples for a 10 s record at 10 kHz) every 50 ms is cheap next to the DAQ reads.
- **Importance:** 3 — the extra state and duplicated rule make the code harder to check, and it has already drifted from the code it claims to mirror.
- **Action:** fix
- **Solutions:**
  - **F1.1** Pull a single module function, e.g. `_exposureEdges(ex, startsHigh) -> (onInds, offInds)`, out of `_computeFrameTimes`. Have `_settledFrameCount` call it on `daqResult.asarray()[row, :settled]` each partial and return `min(nArrived, bisect_left(onInds, offInds[-1]))`. That removes the `_ExposureEdges` class, `self._exposureEdges`, and the chunk-boundary bookkeeping. Settle the `< 0.5` / `< -0.5` difference on purpose in that one place.

### F2. `getResult()` has a second "new object" path that the stated design rules out

- **Where:** acq4/devices/Camera/Camera.py:774–785, 951–954 (`_isPrefixOf`)
- **Scope:** in-diff
- **Problem:** If the partial frames are not a prefix of the final frames, `getResult()` logs a warning and builds a fresh `CameraTaskResult`. That adds a second construction path and the `_isPrefixOf` helper. It also goes against the PR's own contract: "getResult() logs and raises instead of returning a different object", and the DAQ side does raise. The partial frames are slices of the same future's frame list, so this branch is defensive code for a state the design says should be an error.
- **Importance:** 3 — an extra branch and helper whose result breaks the "partial result is the final result" invariant without raising.
- **Action:** fix
- **Solutions:**
  - **F2.1** Raise, as the DAQ accumulator does, instead of building a replacement. Then `getResult()` always ends with `result._finish(...)` (or with a single construction when no partial exists).
  - **F2.2** If it is truly unreachable, drop the check and `_isPrefixOf` entirely.

### F3. `_resultComplete` stores what `resultObj.isComplete()` already says

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** `CameraTaskResult` now carries `SettlementMixin.isComplete()`, and `_resultComplete` is set right after `_finish()`/construction marks the result complete. Two flags have to be kept in step, and partialResult reads one of them twice.
- **Importance:** 2 — a small amount of duplicate state, with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F3.1** Replace it with `self.resultObj is not None and self.resultObj.isComplete()` (a small `_isFinished()` helper if that reads too long), and delete the attribute.

### F4. Fixed-count detection is duck-typed through `getattr(self._future, "peekAtResult", None)`

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** Whether frames can be peeked is inferred from whether the future type happens to have a method. The task already knows the answer directly (`self.fixedFrameCount is not None`), and `settleSpecs()` uses that test for the same fact. The indirection needs a comment to explain it, and it would break silently if the async future ever gained a `peekAtResult`.
- **Importance:** 2 — slight indirection; the explicit check is just as short.
- **Action:** fix
- **Solutions:**
  - **F4.1** `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`, and drop the comment.

### F5. `_updatePartial` tracks `changed`, and `__init__` repeats `_clearCaches`

- **Where:** acq4/devices/Camera/Camera.py:915–921, 927–932, 934–948
- **Scope:** in-diff
- **Problem:** `__init__` sets the four cache fields that `_clearCaches()` also resets, so they now exist in two places. `_updatePartial` keeps a `changed` flag based on `daqResult is not self._daqResult`. But the DAQ partial is the same `TaskResultArray` filled in place, so that identity test is effectively "first call only". The flag mostly decides whether to clear caches that are cheap to rebuild. It also means cached frame times are kept while the exposure data under them keeps growing.
- **Importance:** 2 — minor bookkeeping with an obvious simpler form.
- **Action:** fix
- **Solutions:**
  - **F5.1** Call `self._clearCaches()` from `__init__`. In `_updatePartial`, assign `_daqResult`, extend the frames when longer, then always clear the caches and set the settled count. This removes `changed`.
