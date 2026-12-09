### F1. Exposure-edge rule is implemented twice (incremental `_ExposureEdges` and batch `_computeFrameTimes`)

- **Where:** acq4/devices/Camera/Camera.py:865-905 (`_ExposureEdges`), 1034-1050 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements the on/off-edge detection that `frameTimes()` already does, including the startsHigh special case and int32 differencing, so every future change to the rule must be made in two places. The copies already differ: `_computeFrameTimes` finds off edges with `exd < 0.5` (any non-rising sample), while `_ExposureEdges` uses `exd < -0.5`, and its docstring says it uses frameTimes' rule. Whether they agree on the prefix counted as settled is not obvious from reading either.
- **Importance:** 3 — duplicated logic with a visible divergence, in the code that decides which frames count as settled.
- **Action:** fix
- **Solutions:**
  - **F1.1** Pull the edge detection into one helper (for example `_exposureEdgeIndices(ex, startsHigh)`) that both `_ExposureEdges.update` and `_computeFrameTimes` call.
  - **F1.2** Drop `_ExposureEdges` and, on each partial, call a shared pure function over the whole settled prefix. This costs O(n) per partial but removes the incremental state (`_scanned`, `_last`, `_onEdges`, `_lastOff`).

### F2. The "precise timing applies" condition is duplicated

- **Where:** acq4/devices/Camera/Camera.py:822-828 (`_preciseTimingApplies`), 1057-1059 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` restates the `triggerMode != "Normal" or triggerProtocol` test that `_computeFrameTimes` still spells inline. Its docstring says it mirrors that code, so the two can drift apart.
- **Importance:** 2 — small, but the comment already admits the coupling.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` call a shared predicate (`self._task._triggered()`) instead of the inline expression.

### F3. Completion is stored in two flags and the result object

- **Where:** acq4/devices/Camera/Camera.py:629-630, 765, 800-806
- **Scope:** in-diff
- **Problem:** `_resultComplete` is set in the same block that calls `result._finish(...)` or builds a complete result. The result's own `isComplete()` from `SettlementMixin` records the same fact. `partialResult()` and `getResult()` therefore test two copies, and `_partialLock` has to cover both.
- **Importance:** 2 — a small amount of redundant state.
- **Action:** fix
- **Solutions:**
  - **F3.1** Replace `_resultComplete` with `self.resultObj is not None and self.resultObj.isComplete()`.

### F4. Defensive fallbacks for cases already ruled out

- **Where:** acq4/devices/Camera/Camera.py:775-779 (non-prefix fallback), 810-811 (`getattr(self._future, "peekAtResult", None)`)
- **Scope:** in-diff
- **Problem:** `partialResult()` probes the future with `getattr` to detect fixed-count acquisitions, but `fixedFrameCount` is already known and is what `settleSpecs()` uses. The "final frames do not extend the partial result" branch builds a second result object. It exists only to guard a case that settling is meant to make impossible, and the object-identity prefix check runs over every frame. Both add a path that needs its own tests.
- **Importance:** 2 — extra branches, little value.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Branch on `self.fixedFrameCount is not None` instead of `getattr`.
  - **F4.2** If the prefix invariant is trusted, drop the fallback and let `_finish` raise on a violation.
