# Simplicity review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

### F1. Exposure-edge detection is re-implemented as a stateful incremental class instead of reusing the existing edge code

- **Where:** acq4/devices/Camera/Camera.py:848–905 (`_ExposureEdges`), 838–856 (`_settledFrameCount`), 632 (`_exposureEdges`); the code it mirrors is in `CameraTaskResult._computeFrameTimes`, ~1030–1045
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` is about 40 lines with five pieces of carried state (`_scanned`, `_last`, `_onEdges`, `_lastOff`, `_startsHigh`), plus a cross-chunk seam case. All of it exists to count complete exposure pulses over the settled prefix. `_computeFrameTimes` already finds on and off edges over an exposure row with a few numpy lines. The new class's docstring says it "uses frameTimes' edge rule", but the two now differ. The old code treats every sample with `exd < 0.5` as an off time, including zero differences. The new class uses `exd < -0.5`. Two edge rules in one file will drift apart. The incremental form only saves work that is cheap here: an int32 diff over at most the settled samples, once per partial.
- **Importance:** 3. It is the largest piece of state the change adds, and a simple recompute would remove it. The one tradeoff is O(settled samples) work per partial; that matters only for very long, very fast records.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Drop the class. In `_settledFrameCount`, take `ex = daqResult.asarray()[row, :settled].astype(np.int32)`, diff it once, and return `min(nArrived, number of on-edges before the last off-edge)`. This removes `_ExposureEdges` and the `_exposureEdges` attribute. Put the on/off-edge extraction in one small helper that `_computeFrameTimes` also calls, so there is a single edge rule.
  - **F1.2** If the O(n) recompute per partial is judged too costly for long records, keep the class but give it and `_computeFrameTimes` one shared edge predicate. Fix the docstring so it states the rule actually used.

### F2. `_resultComplete` stores what `resultObj.isComplete()` already says

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** `CameraTaskResult` is a `SettlementMixin` and records completion in `isComplete()`. `CameraTask` keeps a second boolean for the same fact, and two flags must be set in step. The task-level flag also forces `partialResult()` to test it twice, before and after taking the lock.
- **Importance:** 2. It is small, but it is state that could be derived.
- **Action:** fix
- **Solutions:**
  - **F2.1** Replace the flag with a derived check, `self.resultObj is not None and self.resultObj.isComplete()`. Add a one-line private property if the expression is used more than twice.

### F3. `getResult()` falls back to building a new result when the partial is not a prefix of the final frames

- **Where:** acq4/devices/Camera/Camera.py:776–783, 953–956 (`_isPrefixOf`)
- **Scope:** in-diff
- **Problem:** The partial's frames come from `peekAtResult()`, a copy of the append-only list that `wait()` later returns, so the partial is a prefix of the final list by construction. For fixed-count acquisitions the partial holds no frames at all. The check, its warning, the discard-and-rebuild branch and the helper guard a state the code cannot reach. Because of that branch, `getResult()` also has two construction paths (`CameraTaskResult(...)` and `_finish(...)`). That is why the constructor needs its `complete` flag, which is also not needed to build a final result.
- **Importance:** 2. It is defensive code the problem does not need, but it is cheap and harmless.
- **Action:** fix
- **Solutions:**
  - **F3.1** Remove `_isPrefixOf` and the fallback. In `getResult()`, create the result if `resultObj` is None, then always call `_finish(frames, daqResult)`. The "Final frames do not extend the partial" case then no longer needs a separate path.

### F4. `getattr(self._future, "peekAtResult", None)` probes for a capability that is already known from `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:810–811
- **Scope:** in-diff
- **Problem:** Which kind of future the task holds is decided by `fixedFrameCount`. `settleSpecs()` already branches on `fixedFrameCount`, but `partialResult()` rediscovers the same fact by duck-typing the future. Two different tests for one condition hide the dependency.
- **Importance:** 2. It is a minor indirection.
- **Action:** fix
- **Solutions:**
  - **F4.1** Write `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`.

### F5. The "triggered timing" condition is now written twice

- **Where:** acq4/devices/Camera/Camera.py:831–836 (`_preciseTimingApplies`) and `_computeFrameTimes` ~1052–1056
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` restates `triggerMode != "Normal" or triggerProtocol`. `_computeFrameTimes` still spells out the inverse (`== "Normal" and not triggerProtocol`) in an `if ... pass / elif` that does nothing. Its docstring claims to track what `frameTimes()` does, so the two need to stay in step. This is a second copy of a condition that must agree with the first.
- **Importance:** 2. It is a small duplication with an obvious fix.
- **Action:** fix
- **Solutions:**
  - **F5.1** Pull out a helper for the triggered-camera test, with no exposure-channel check. Have `_preciseTimingApplies` and `_computeFrameTimes` both call it, so `_computeFrameTimes` uses `elif triggered and len(onTimes) > 0` and the no-op `if ... pass` branch goes away.

### F6. `frameTimes()` split into a public and a private function although the lock is already recursive

- **Where:** acq4/devices/Camera/Camera.py:1008–1013
- **Scope:** in-diff
- **Problem:** `frameTimes()` only wraps `_computeFrameTimes()` in `with self.lock`. The lock is `Mutex(recursive=True)`, and `asMetaArray` already calls `frameTimes()` while holding it. `_computeFrameTimes` has no other caller. The indirection adds a function and re-indents the whole body for no behavioural gain.
- **Importance:** 1. Fine to notice; not worth changing on its own.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Keep one `frameTimes()` that holds `with self.lock:` around its body.

### F7. `_clearCaches` repeats four assignments that `__init__` makes

- **Where:** acq4/devices/Camera/Camera.py:917–930
- **Scope:** in-diff
- **Problem:** `__init__` sets `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` to their empty values. `_clearCaches` sets the same four fields. Both need updating if a cache is added.
- **Importance:** 1. It is a trivial duplication.
- **Action:** ignore
- **Solutions:**
  - **F7.1** Have `__init__` call `self._clearCaches()` in place of the four assignments.
