### F1. Exposure-edge detection is written twice: incremental `_ExposureEdges` and batch `_computeFrameTimes`

- **Where:** acq4/devices/Camera/Camera.py:865-905 (`_ExposureEdges`), acq4/devices/Camera/Camera.py:1033-1049 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements the on-edge/off-edge rule that `_computeFrameTimes` already applies, including the `startsHigh` / `triggerProtocol and ex[0] > 0.5` special case. It adds about 40 lines of cursor state (`_scanned`, `_last`, `_onEdges`, `_lastOff`). The two copies must be kept in step by hand. They already differ: the batch code uses `exd < 0.5` for off-edges, while the incremental code uses `exd < -0.5`. A later change to one rule will silently desynchronise the settled-frame count from the final frame times.
- **Importance:** 3 — duplicated rule with state that has to be maintained; the copies have already diverged.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Extract one edge-finding helper, `(ex_int32, startsHigh) -> (onIdx, offIdx)`, and call it from both places. The incremental class could then drop its cursor bookkeeping.
  - **F1.2** Drop the incremental scanner. In `_settledFrameCount`, run the batch helper on the settled prefix of the exposure row each partial. This is O(n) per partial but removes all the state. It is only worth it if the cost is acceptable at the update rates in use.

### F2. `_resultComplete` flag duplicates what the result's own settlement state already records

- **Where:** acq4/devices/Camera/Camera.py:629-630, 765, 783-788, 804-807
- **Scope:** in-diff
- **Problem:** `CameraTask` stores `_resultComplete` next to `resultObj`. The result object tracks completion itself (`_setComplete()` / `isComplete()` in `SettlementMixin`). Getting the flag and the object to agree needs a lock, plus a double-checked `if self._resultComplete` in `partialResult`. Two sources of truth for "done" is more state than needed.
- **Importance:** 2 — small, and the flag does give a cheap early-out outside the lock.
- **Action:** fix
- **Solutions:**
  - **F2.1** Replace the flag with `self.resultObj is not None and self.resultObj.isComplete()`, or a small `_isComplete()` property.

### F3. `getattr(self._future, "peekAtResult", None)` fallback guards a future type that the real code does not use

- **Where:** acq4/devices/Camera/Camera.py:810-811
- **Scope:** in-diff
- **Problem:** The duck-typing check exists so that a test fake without `peekAtResult` (the fixed-count future in `camera_fakes.py`) can pass. `settleSpecs` already treats `fixedFrameCount` as a separate case where frames only arrive at the end. The check adds a defensive path that the production futures do not appear to need. It is worth confirming that the fixed-count future in production has no `peekAtResult`. If it does, the fallback is dead code. If it does not, the check could be replaced by an explicit `if self.fixedFrameCount is not None: arrived = []`, which makes the rule visible and does not depend on attribute presence.
- **Importance:** 2 — a minor defensive indirection.
- **Action:** fix
- **Solutions:**
  - **F3.1** Branch on `self.fixedFrameCount` (the same condition `settleSpecs` uses) instead of probing the future's attributes.

### F4. `_updatePartial` makes the `_clearCaches` + `_setSettled` update conditional with a `changed` flag, plus a non-blocking `tryLock`

- **Where:** acq4/devices/Camera/Camera.py:938-952
- **Scope:** in-diff
- **Problem:** `partialResult` already takes `_partialLock` non-blockingly, and `_updatePartial` then takes `lock.tryLock()` as a second skip layer. The `changed` bookkeeping is there only to avoid clearing caches and republishing when nothing moved. Always clearing the caches and setting the settled count would be simpler. It would cost one recomputation of frame times on the next read, and only when nothing changed.
- **Importance:** 1 — a small amount of extra branching; the optimisation may be intentional.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Update unconditionally, and keep the `tryLock` only if a consumer can hold `lock` for long.
