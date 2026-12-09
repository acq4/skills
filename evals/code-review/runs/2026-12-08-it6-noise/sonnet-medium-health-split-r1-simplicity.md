# Simplicity review: acq4/devices/Camera/Camera.py (175c16b..8fe76c6)

### F1. `_resultComplete` duplicates state the result object already stores

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** `CameraTask._resultComplete` is a second copy of what `CameraTaskResult.isComplete()` (from `SettlementMixin`) already tracks. Two flags must be kept in step, and `getResult()` and `partialResult()` each check the task flag in two places. It is stored when it could be derived.
- **Importance:** 2: small, but removes one piece of mutable state.
- **Action:** fix
- **Solutions:**
  - **F1.1** Replace the flag with `self.resultObj is not None and self.resultObj.isComplete()`, via a small private property on the task.

### F2. `_ExposureEdges` re-implements the edge rule of `_computeFrameTimes`

- **Where:** acq4/devices/Camera/Camera.py:865-905 (`_ExposureEdges`), 1034-1050 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** The on/off edge detection (int32 diff, >0.5 / <-0.5, startsHigh handling) is written twice, once incrementally and once over the whole row. The two have to agree exactly or frames get counted as settled against a different pulse count than the one used for their times. The incremental class carries extra state (`_last`, `_scanned`, `_onEdges`, `_lastOff`) and needs its own offset arithmetic. The docstring's claim that it follows the same rule can only be kept true by hand. The off-edge test also differs subtly: the original uses `exd < 0.5` for off-times, the new class uses `< -0.5`.
- **Importance:** 3: a real parallel implementation of a subtle rule, though it is isolated and documented.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Extract one pure function, e.g. `_pulseEdges(ex, startsHigh)`, that returns the on and off indices, and use it from both `_computeFrameTimes` and `_settledFrameCount`. Re-run it on the settled prefix each partial instead of keeping incremental state. Cost is O(n) per partial on an int32 row, so measure it at 200 partials on a 10 s record first.
  - **F2.2** If the incremental scan is kept for performance, add a test that asserts it matches `_computeFrameTimes`' edges on random chunkings.

### F3. `_isPrefixOf` plus the "new object" fallback in `getResult`

- **Where:** acq4/devices/Camera/Camera.py:777-784, 947-950
- **Scope:** in-diff
- **Problem:** `getResult` checks that the partial frames are an identity-prefix of the final frames, and otherwise builds a different object. That is a defensive branch for a case the design says should not happen (frames are only appended). It adds a method, a log message and a second construction path. If the case is reachable, the published partial is silently not the final result, which contradicts the stated "partial is the final result" goal.
- **Importance:** 2: the guard is cheap and the stated intent favors loud failure, but it is extra surface.
- **Action:** ignore
- **Solutions:**
  - **F3.1** Raise instead of falling back, to match the "loud failure" policy and drop the second construction path. Or drop the check if `peekAtResult()` is guaranteed append-only.

### F4. `getattr(self._future, "peekAtResult", None)` for a fixed-count future

- **Where:** acq4/devices/Camera/Camera.py:810-811, with `settleSpecs` at 800-815
- **Scope:** in-diff
- **Problem:** Capability probing by `getattr` means `partialResult` handles two future shapes. The fixed-count case is already known from `self.fixedFrameCount`, which `settleSpecs` branches on. The same condition is expressed two different ways.
- **Importance:** 2: minor inconsistency.
- **Action:** fix
- **Solutions:**
  - **F4.1** Use `self.fixedFrameCount is not None` in `partialResult` (no frames until the end), or give the fixed-count future a `peekAtResult` that returns `[]`.

### F5. `_preciseTimingApplies` duplicates the condition inside `_computeFrameTimes`

- **Where:** acq4/devices/Camera/Camera.py:834-840, 1057-1063
- **Scope:** in-diff
- **Problem:** The "triggered" condition (`triggerMode != "Normal" or triggerProtocol`) is now written in the new helper and still written inline, inverted, in `_computeFrameTimes`. The docstring says they must match, but nothing enforces it. The old code is left with an empty `pass` branch.
- **Importance:** 2: two copies of a condition that must stay equal.
- **Action:** fix
- **Solutions:**
  - **F5.1** Have `_computeFrameTimes` call the task's helper (split out a `_isTriggered()` that does not depend on `bufferedChannels`).

### F6. Partial-update lock choreography

- **Where:** acq4/devices/Camera/Camera.py:629 (`_partialLock`), 797-815 (`partialResult`), 929-940 (`_updatePartial`)
- **Scope:** in-diff
- **Problem:** There are two locks (`_partialLock`, taken non-blocking, and the result's recursive `lock`, taken with `tryLock`). Both silently skip the update when contended, and `partialResult` repeats the `_resultComplete` check before and after taking the lock. This is needed because the reader thread must never block, but the result is three layers of try-lock and re-check. A skipped update is invisible, so a contended partial returns a stale object that still claims to be current.
- **Importance:** 2: it is probably the minimum the threading model requires, but it is the hardest part of the change to follow.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Drop the inner `tryLock` in `_updatePartial`, since `_partialLock` already serializes writers. Only `frameTimes()` readers contend, and a short wait there is acceptable.

### F7. `asArray` indentation change

- **Where:** acq4/devices/Camera/Camera.py:981-984
- **Scope:** in-diff
- **Problem:** `return self._arr` moved inside the `with` block. This is the right fix, but the change is unrelated to the feature as described and is easy to miss.
- **Importance:** 1: noting only.
- **Action:** ignore
- **Solutions:**
  - **F7.1** None needed.
