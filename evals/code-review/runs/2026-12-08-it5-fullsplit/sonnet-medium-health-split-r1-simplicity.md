# Simplicity review: acq4/devices/Camera/Camera.py (175c16b..8fe76c6)

### F1. Exposure-edge rule is implemented twice (incremental `_ExposureEdges` and batch `_computeFrameTimes`)

- **Where:** acq4/devices/Camera/Camera.py:865-905 (`_ExposureEdges`), acq4/devices/Camera/Camera.py:1033-1049 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** The class docstring says it uses `frameTimes()`' edge rule, but that rule now lives in two places that must be kept in sync by hand. They already differ: the batch code finds off-edges with `exd < 0.5`, while `_ExposureEdges` uses `exd < -0.5`. The startsHigh handling (`triggerProtocol and ex[0] > 0.5`) is also duplicated. The settled-frame count therefore rests on a copy of the logic, not on the logic that assigns the times.
- **Importance:** 3 — two copies of delicate edge logic is the main added complexity in the file, and drift would silently miscount settled frames.
- **Action:** fix
- **Solutions:**
  - **F1.1** Extract one pure helper, `exposureEdges(ex, startsHigh) -> (onInds, offInds)`, used by `_computeFrameTimes` and by `_ExposureEdges`, so the rule exists once.
  - **F1.2** Drop the incremental class. On each partial, call the same helper on the settled prefix, `data[row, :nSettled]`. This is O(n) per partial, which is trivial next to the chunk read, and it removes `_scanned`, `_last`, `_onEdges`, `_lastOff` and `_exposureEdges` task state.

### F2. Completion is stored twice: `_resultComplete` alongside `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:629-631, 765, 795-805
- **Scope:** in-diff
- **Problem:** `CameraTask._resultComplete` mirrors the state `SettlementMixin` already keeps (`_setComplete()` / `isComplete()`), so there are two flags to keep consistent. `partialResult` re-checks the task flag, takes the lock, and re-checks it again.
- **Importance:** 2 — small, but it is state that could be derived.
- **Action:** fix
- **Solutions:**
  - **F2.1** Replace `_resultComplete` with `self.resultObj is not None and self.resultObj.isComplete()`. A one-line helper would do.

### F3. Defensive "final frames don't extend the partial" fallback

- **Where:** acq4/devices/Camera/Camera.py:776-784 (`getResult`), 826-829 (`_isPrefixOf`)
- **Scope:** in-diff
- **Problem:** If the final frames don't extend the partial's frames, the code logs a warning and builds a second result object. That adds a branch, a helper (`_isPrefixOf`, an identity comparison across all frames) and a path that gives callers a different object from the one they were given. This contradicts the stated intent that such a mismatch should raise. It also guards a case that should not arise: `_updatePartial` only ever swaps in a longer list taken from the same future.
- **Importance:** 2 — extra code for an unreachable or should-be-fatal case.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Raise, as the intent states, or simply call `_finish`. Either removes the fork where the result is rebuilt.

### F4. Optional `peekAtResult` via `getattr`, plus an `inf` settle spec for fixed-count acquisitions

- **Where:** acq4/devices/Camera/Camera.py:808-812, 836-837
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` is duck-typing for futures that lack the method. It exists only because the fixed-count future has no `peekAtResult`, and `fixedFrameCount` is then special-cased in `settleSpecs`. Both are workarounds for one missing method.
- **Importance:** 2 — a minor indirection.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Give the fixed-count future a `peekAtResult()` that returns `[]`. `partialResult` can then call it unconditionally. The `settleSpecs` special case could stay for the reason text.

### F5. Two locks and a try-lock dance for one result

- **Where:** acq4/devices/Camera/Camera.py:630, 811-827, 933-946
- **Scope:** in-diff
- **Problem:** `_partialLock` on the task and `result.lock` (try-lock in `_updatePartial`) both guard the result. Each silently skips its update on contention, which is hard to reason about. `_updatePartial` also keeps a `changed` flag and then clears caches in `_clearCaches`, but `_finish` and `__init__` repeat the same cache-reset fields.
- **Importance:** 2 — more locking machinery than the single reader thread plus the final `getResult` seems to need.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Use only `result.lock` (try-lock from `partialResult`, blocking in `_finish`) and drop `_partialLock`. Have `__init__` call `_clearCaches()` to remove the duplicate initialisation.
