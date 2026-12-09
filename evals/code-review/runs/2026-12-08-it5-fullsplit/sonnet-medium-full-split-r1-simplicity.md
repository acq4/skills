Simplicity review of acq4/devices/Camera/Camera.py, 175c16bf..8fe76c61 (read-only; no edits or commits made).

### F1. Exposure-edge detection is written twice, with a different off-edge rule

- **Where:** acq4/devices/Camera/Camera.py:865-905 (`_ExposureEdges`), 1037-1048 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements the on-edge/off-edge scan that `_computeFrameTimes` already does, as a second incremental implementation. The docstring says it uses "frameTimes()' edge rule", but the final code uses `exd < 0.5` for off-edges (`np.argwhere(exd < 0.5)`) while the incremental version uses `exd < -0.5`. The two cannot be assumed to agree, and `completePulses()` is a separate notion of "settled" from what the final computation uses. The result is two edge detectors to keep in sync, plus a comment that asserts equivalence that does not hold in the source.
- **Importance:** 4 — duplicated logic that already disagrees on one rule; every future change to the timing rule must be made twice.
- **Action:** fix
- **Solutions:**
  - **F1.1** Pull the edge scan (on-edges, off-edges, startsHigh handling) into one helper used by both `_computeFrameTimes` (called on the whole array) and the incremental path (called on the new slice). That removes the duplicate rule and the false equivalence claim.
  - **F1.2** If the incremental class stays, drop the claim in the docstring and add a test asserting it matches `frameTimes()` on the same data.

### F2. A separate `_resultComplete` flag duplicates the result's own completion state

- **Where:** acq4/devices/Camera/Camera.py:629-630, 766, 785, 799-804
- **Scope:** in-diff
- **Problem:** `CameraTaskResult` already tracks completion through `SettlementMixin` (`_setComplete()`, `isComplete()`). `CameraTask` also stores `_resultComplete` and checks it three times (including a re-check inside the lock). This is state stored twice that could be derived from `self.resultObj is not None and self.resultObj.isComplete()`.
- **Importance:** 2 — a small amount of redundant state with a drift risk.
- **Action:** fix
- **Solutions:**
  - **F2.1** Replace `_resultComplete` with a property that reads `resultObj.isComplete()`, and delete the field.

### F3. The "final frames don't extend the partial" fallback adds a second construction path

- **Where:** acq4/devices/Camera/Camera.py:775-787, 933-936 (`_isPrefixOf`)
- **Scope:** in-diff
- **Problem:** `getResult()` checks that the partial's frames are a prefix of the final frames, logs a warning, and may build a fresh `CameraTaskResult`. That gives three outcomes (no partial, a prefix partial, a non-prefix partial) and breaks the claim that the partial is the final object. The frames come from the same future and `peekAtResult()` is a view of the same growing list, so the branch looks unreachable. It carries a helper (`_isPrefixOf`), a log message and a code path that nothing exercises. If the case can occur, an error would be simpler than a silent substitute.
- **Importance:** 2 — defensive code for a case the design suggests cannot happen.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Remove `_isPrefixOf` and the fallback; always `_finish()` the existing object (or construct one if none exists).
  - **F3.2** Keep the check but raise instead of substituting, so there is one outcome.

### F4. `getattr(self._future, "peekAtResult", None)` probes for an optional method

- **Where:** acq4/devices/Camera/Camera.py:809-811
- **Scope:** in-diff
- **Problem:** The code checks for the method by name to cope with fixed-count futures, which have no `peekAtResult()`. The `settleSpecs` code already knows this case from `self.fixedFrameCount is not None`. Duck-typing here hides the fixed-count rule in two places: the explicit branch in `settleSpecs` and the implicit one in `partialResult`.
- **Importance:** 2 — minor indirection.
- **Action:** fix
- **Solutions:**
  - **F4.1** Branch on `self.fixedFrameCount is not None` (arrived = []) as `settleSpecs` does, or give the fixed-count future a `peekAtResult()` that returns `[]`.

### F5. The camera-trigger condition is repeated rather than shared

- **Where:** acq4/devices/Camera/Camera.py:827-833 (`_preciseTimingApplies`), 1057-1063 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` restates the "triggerMode != Normal or triggerProtocol" test that `_computeFrameTimes` still spells out inline (as `== "Normal" and not triggerProtocol`). It is a docstring-asserted mirror of the other branch, so the two copies can drift apart.
- **Importance:** 2 — small duplication.
- **Action:** fix
- **Solutions:**
  - **F5.1** Have `_computeFrameTimes` call `self._task._preciseTimingApplies()`-style logic for the trigger part, so the condition has one definition.

### F6. `frameTimes()` and `_computeFrameTimes()` split exists only to change lock scope

- **Where:** acq4/devices/Camera/Camera.py:1008-1011
- **Scope:** in-diff
- **Problem:** `frameTimes()` takes the lock and delegates to `_computeFrameTimes()`, which holds the logic with the lock removed. This widens the lock to cover the whole computation. It is an extra method for a locking change, and the existing code inside already needed the lock only for parts. The wrapper is acceptable but adds a hop; also the `try: ... except: raise` that is already there is dead and was kept.
- **Importance:** 1 — trivial.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Keep the lock in `frameTimes()` itself and inline the helper.
