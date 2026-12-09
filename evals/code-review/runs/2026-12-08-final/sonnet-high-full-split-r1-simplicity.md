# Simplicity review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

### F1. Incremental `_ExposureEdges` class re-implements frameTimes' edge detection with persistent state

- **Where:** acq4/devices/Camera/Camera.py:632, 833-850, 865-904 (`_exposureEdges`, `_settledFrameCount`, `_ExposureEdges`); the original rule lives at ~1030-1040
- **Scope:** in-diff
- **Problem:** The change adds a 40-line stateful class (`_scanned`, `_last`, `_onEdges`, `_lastOff`, plus a lazily created instance on the task) to count completed exposure pulses over the settled prefix. It is a second copy of the edge rule in `_computeFrameTimes`, so the two can drift. They already differ: the class docstring says it "uses frameTimes()' edge rule" with an off-edge as a drop by more than 0.5, but `_computeFrameTimes` selects off times with `exd < 0.5` (every non-rising sample). The cross-chunk bookkeeping (`_last` carry-over, the `base` offset, special handling of sample 0) is where the complexity and the risk sit. The settled prefix is only a few hundred thousand samples at most, and the reader runs a few times a second to dozens of times a second. A stateless function over `data[row, :nSettled]` would be fast enough and has no carry-over state.
- **Importance:** 3 — a lot of state and a duplicated rule for something a stateless prefix scan could do, and the docstring's claim of the same rule is already wrong.
- **Action:** fix
- **Solutions:**
  - **F1.1** Replace the class with one pure function, `completeExposurePulses(row_data, startsHigh)`. It returns the number of on-edges before the last off-edge, computed over the settled prefix on every call. Delete `_exposureEdges`, `_ExposureEdges` and the lazy construction. If recomputation proves too slow, keep an incremental version, but move the edge rule into one helper that `_computeFrameTimes` also calls.
  - **F1.2** Have `_computeFrameTimes` and the partial path share one `_exposureOnOffEdges(ex, startsHigh)` helper, so there is a single definition of an edge.

### F2. `_resultComplete` stores what `resultObj.isComplete()` already says

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** The task keeps a separate boolean next to `resultObj`. Both `getResult()` and `partialResult()` use it to mean "the result object is final". `CameraTaskResult` already has `isComplete()` through `SettlementMixin`, set by `_finish()` or by the constructor with `complete=True`. There are now two sources of truth to keep in step, and the lock-free early-return in `partialResult()` depends on both being updated in the right order.
- **Importance:** 2 — a small amount of duplicated state, but it sits next to threading logic that is hard to reason about.
- **Action:** fix
- **Solutions:**
  - **F2.1** Add `def _isFinal(self): return self.resultObj is not None and self.resultObj.isComplete()` and use it in place of `_resultComplete`. Delete the field.

### F3. Fallback in `getResult()` for non-extending partial frames is a branch the design says cannot happen

- **Where:** acq4/devices/Camera/Camera.py:775-783 and `CameraTaskResult._isPrefixOf` (~946-949)
- **Scope:** in-diff
- **Problem:** `getResult()` checks that the final frames extend the partial frames with an O(n) identity scan. If they do not, it logs a warning and returns a new object. Partial frames are slices of `future.peekAtResult()`, a copy of the same `_frames` list that `wait()` later returns. The prefix is therefore true by construction. The fallback also contradicts the stated "partial result is the final result" and "loud failures" contract, because it quietly returns a different object instead of raising. It adds a method, a branch and a warning that nothing exercises in production.
- **Importance:** 2 — dead defensive code that undercuts the design guarantee.
- **Action:** fix
- **Solutions:**
  - **F3.1** Drop `_isPrefixOf` and the fallback. Call `result._finish(frames, daqResult)` when a partial exists, and `CameraTaskResult(...)` otherwise. If the guarantee needs enforcing, raise in `_finish` when the prefix does not match, which is consistent with the other loud failures.

### F4. Duck-typed `getattr(self._future, "peekAtResult", None)` duplicates the fixed-frame-count condition used elsewhere

- **Where:** acq4/devices/Camera/Camera.py:810-811, 821
- **Scope:** in-diff
- **Problem:** `partialResult()` finds out whether the future supports peeking by probing for the method. `settleSpecs()` already decides the same thing with `self.fixedFrameCount is not None`. The future type is chosen from that same property (lines 711-731). Two different tests encode one fact. The probe is also looser than it looks, since any future gaining `peekAtResult` would silently change behaviour.
- **Importance:** 2 — minor, but one test is easier to read than two.
- **Action:** fix
- **Solutions:**
  - **F4.1** Use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`. Then delete the `getattr` and the `None` check. The test fake `FakeFixedFuture` stays valid.

### F5. `_preciseTimingApplies()` copies the condition still written inline in `_computeFrameTimes`

- **Where:** acq4/devices/Camera/Camera.py:827-832 and the inline condition at ~1062-1066
- **Scope:** in-diff
- **Problem:** The new helper says it is "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel", and it re-states the `triggerMode != 'Normal' or triggerProtocol` test. `_computeFrameTimes` keeps its own copy of that test. If one changes, partial settling and the final frame times quietly disagree, and the disagreement shows up as a failed final-versus-settled check. The helper lives on the task and the other copy on the result, so there is no visible link between them.
- **Importance:** 2 — a duplicated rule whose drift would break the settled-means-final guarantee.
- **Action:** fix
- **Solutions:**
  - **F5.1** Have `_computeFrameTimes` call `self._task._preciseTimingApplies()` in place of its inline condition, so there is a single definition.

### F6. `CameraTaskResult.__init__` repeats the cache resets that `_clearCaches()` now provides

- **Where:** acq4/devices/Camera/Camera.py:917-920 and 927-931
- **Scope:** in-diff
- **Problem:** `__init__` assigns `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` by hand, and the new `_clearCaches()` assigns the same four. A fifth cache added later would be missed in one of them.
- **Importance:** 1 — tiny duplication.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Call `self._clearCaches()` from `__init__`.
