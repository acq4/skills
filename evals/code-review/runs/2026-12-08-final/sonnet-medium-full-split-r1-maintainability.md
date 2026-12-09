# Maintainability review: acq4/devices/Camera/Camera.py (175c16b..8fe76c6)

Note: I mistakenly tried a `git checkout --detach` in the worktree; the harness denied it, so nothing was changed.

### F1. `_ExposureEdges` docstring claims to mirror `frameTimes()`' edge rule, but the off-edge rule differs

- **Where:** acq4/devices/Camera/Camera.py:865-905 (`_ExposureEdges` docstring and `update`), :1040-1046 (`_computeFrameTimes` off-edge rule)
- **Scope:** in-diff
- **Problem:** The docstring says it "uses CameraTaskResult.frameTimes()' edge rule" and that an off-edge is "less by more than 0.5". `_computeFrameTimes` actually finds off-edges with `exd < 0.5`, which also matches every sample with zero change. `_ExposureEdges` uses `exd < -0.5`. The two rules are different, and the docstring tells the next reader they are the same. Whoever debugs a disagreement between "settled frame count" and final frame times will trust the comment and look elsewhere. Nothing checks that the two implementations agree; the edge rule exists twice, once in batch form and once incremental. A change to one will silently diverge from the other.
- **Importance:** 4 — a comment that asserts equivalence nothing checks, and that is false on its face for the off-edge rule.
- **Action:** fix
- **Solutions:**
  - **F1.1** Decide which off-edge rule is intended, make both places use it, and correct the docstring.
  - **F1.2** Have `_computeFrameTimes` and `_ExposureEdges` share one edge-detection helper, or add a test that compares the two on the same trace.

### F2. A missing `peekAtResult` is silently treated as "no frames yet"

- **Where:** acq4/devices/Camera/Camera.py:809-811 (`partialResult`)
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` falling back to `[]` is duck typing for fixed-count futures. If a future type is renamed or loses the method, no frames ever settle and nothing is logged. The comment says "fixed-count acquisitions deliver their frames only at the end", but the code is keyed on the method's presence, not on `fixedFrameCount`. `settleSpecs` keys on `fixedFrameCount`, so the two places express the same fact differently. A future with the method but a fixed count would behave differently from what the specs report.
- **Importance:** 3 — hidden coupling and a silent fallback; moderate debugging cost.
- **Action:** fix
- **Solutions:**
  - **F2.1** Branch on `self.fixedFrameCount is not None` (as `settleSpecs` does) instead of `getattr`.
  - **F2.2** Keep the check but log once at debug level when the fallback is taken.

### F3. `getResult()` docstring overstates the identity guarantee

- **Where:** acq4/devices/Camera/Camera.py:765 (docstring), :777-780 (fallback branch)
- **Scope:** in-diff
- **Problem:** The docstring says getResult returns "the object partialResult() returned, if any". When the final frames do not extend the partial ones, it logs a warning and returns a different object. Callers who hold a partial and rely on the docstring would see a stale object with no other signal. The log line is the only trace and it does not say how many frames differed.
- **Importance:** 2 — a minor misleading comment, and the code does log.
- **Action:** fix
- **Solutions:**
  - **F3.1** Add "unless the frames do not extend it, in which case a new object is returned" to the docstring, and put frame counts in the warning.

### F4. `_updatePartial` silently drops updates when the lock is busy

- **Where:** acq4/devices/Camera/Camera.py:938-953; `partialResult` at :801-803
- **Scope:** in-diff
- **Problem:** Both `_updatePartial` (`tryLock` failure) and `partialResult` (`acquire(blocking=False)` failure) return without any log or counter. A reader debugging "why did settlement not advance for N partials" has nothing to look at. `partialResult` then returns a result whose settlement is stale. The docstring mentions the skip, but there is no trace at runtime. Because skipped updates are tolerated, a lock held for a long time by a consumer would go unnoticed in this class.
- **Importance:** 2 — acceptable by design, but costly to debug when it happens.
- **Action:** log_friction
- **Solutions:**
  - **F4.1** Count skipped updates and include the count in `info()` or a debug log.

### F5. Split of frame-time logic across `frameTimes`, `_computeFrameTimes` and `_ExposureEdges` is hard to follow

- **Where:** acq4/devices/Camera/Camera.py:839-851, :1005-1011, :865-905
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies()` re-derives, in a third form, the condition that `_computeFrameTimes` tests inline (`triggerMode == "Normal" and not triggerProtocol`, negated). The docstring says it is "True if frameTimes() will take frame times from the exposure channel", but nothing ties it to the `elif len(onTimes) > 0` branch (which also requires at least one detected pulse). A future edit to one condition leaves the other stale, which would produce wrong settled counts without an error.
- **Importance:** 3 — a duplicated condition with a claim that nothing checks.
- **Action:** fix
- **Solutions:**
  - **F5.1** Have `_computeFrameTimes` call the same predicate (`_preciseTimingApplies`) instead of the inline comparison.
