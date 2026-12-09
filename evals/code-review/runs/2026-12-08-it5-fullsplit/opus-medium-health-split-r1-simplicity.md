# Simplicity review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

### F1. `_ExposureEdges` is a stateful incremental re-implementation of an O(n) numpy scan

- **Where:** acq4/devices/Camera/Camera.py:865–902, 839–850 (`_settledFrameCount`), 632 (`self._exposureEdges`), 3 (`import bisect`)
- **Scope:** in-diff
- **Problem:** To count complete exposure pulses in the settled prefix, the change adds a 40-line class that keeps a scan cursor, the last sample value, an on-edge list, the last off-edge index, a first-chunk/later-chunk branch, and a lazily created instance on the task, plus `bisect`. The same count is a few lines of stateless numpy over `daqResult.asarray()[row, :nSettled]`: diff the int32 trace, take on-edge indices (plus sample 0 when `triggerProtocol` and it starts high), and count on-edges before the last off-edge. Rescanning a 10 s record costs about one `np.diff` per partial, which is negligible next to the rest of the work a partial does. The incremental version also re-states `frameTimes()`'s edge rule in a second place, and its docstring says it "uses CameraTaskResult.frameTimes()' edge rule", but it does not: `frameTimes()` finds off-edges with `exd < 0.5` and `_ExposureEdges` uses `exd < -0.5`. A second copy of the rule has already drifted from the first.
- **Importance:** 3: it adds a cursor-and-cache class and task state the problem doesn't need, and the duplicated rule has already diverged.
- **Action:** fix
- **Solutions:**
  - **F1.1** Swap `_ExposureEdges` and `_exposureEdges` for a stateless helper, e.g. `_completeExposurePulses(trace, startsHigh)`, that scans the settled prefix on each call, and drop `import bisect`.
  - **F1.2** Have both `frameTimes()` and the helper call one shared edge-detection function so the rule exists in one place. Check the `< 0.5` vs `< -0.5` difference before choosing which one is canonical.

### F2. The "not a prefix, return a new object" fallback in `getResult()` guards a case the frame source can't produce, and contradicts the stated invariant

- **Where:** acq4/devices/Camera/Camera.py:774–785, 949–952 (`_isPrefixOf`)
- **Scope:** in-diff
- **Problem:** Partial frames are `peekAtResult()[:n]`, a copy of `FrameAcquisitionFuture._frames`, which only ever grows by appending. The final frames are that same list. So every partial is a prefix of the final frames, with the same object identities. The defensive branch adds `_isPrefixOf`, a warning path, and a second mode where `getResult()` quietly returns a different object than the partials published. The stated intent says the opposite: "getResult() logs and raises instead of returning a different object". The branch costs code, and it weakens the guarantee that "the partial result is the final result".
- **Importance:** 3: it is defensive code for an impossible case, and the behaviour it adds goes against the design's own rule.
- **Action:** fix
- **Solutions:**
  - **F2.1** Drop `_isPrefixOf` and the fallback: when a partial exists, always call `result._finish(frames, daqResult)`.
  - **F2.2** If the check is kept as an assertion, raise (as the DAQ path does) instead of building a replacement object.

### F3. `_resultComplete` duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** `CameraTaskResult` now carries `SettlementMixin`, so its `isComplete()` already records whether `getResult()` has finished it. The task also keeps its own `_resultComplete` flag, set at the same moment. That is a second copy of state that has to be kept in sync by hand.
- **Importance:** 2: it is a small redundancy with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F3.1** Replace the flag with a helper such as `_finished()` returning `self.resultObj is not None and self.resultObj.isComplete()`, and use it at all four checks.

### F4. Duck-typed `getattr(self._future, "peekAtResult", None)` stands in for `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** The code tells fixed-count acquisitions apart by probing the future for a method. The task already names that distinction as `self.fixedFrameCount`, and `settleSpecs()` uses it a few lines further down. Probing hides the reason and lets any future type without `peekAtResult` silently produce zero frames.
- **Importance:** 2: it is an indirect test where a direct one already exists.
- **Action:** fix
- **Solutions:**
  - **F4.1** Use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()` and drop the comment, since the condition now says what it means.

### F5. `_clearCaches()` repeats the cache resets in `__init__`

- **Where:** acq4/devices/Camera/Camera.py:917–921, 927–931
- **Scope:** in-diff
- **Problem:** `__init__` still sets `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` inline, and `_clearCaches()` sets the same four fields. If someone adds a cache, it has to go in both places.
- **Importance:** 1: it is small and harmless, but easy to tidy.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Call `self._clearCaches()` from `__init__` in place of the four inline assignments.
