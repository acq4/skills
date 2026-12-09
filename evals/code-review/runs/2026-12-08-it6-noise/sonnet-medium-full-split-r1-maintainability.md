## Review: maintainability lens, acq4/devices/Camera/Camera.py (175c16b..8fe76c6)

### F1. `_ExposureEdges` docstring claims it matches `frameTimes()`' edge rule, but the off-edge rule differs

- **Where:** acq4/devices/Camera/Camera.py:866-873 (docstring), 884-900 (`update`); compare `_computeFrameTimes` offTimes (`exd < 0.5`)
- **Scope:** in-diff
- **Problem:** The docstring says it "Uses CameraTaskResult.frameTimes()' edge rule" with an off-edge being "less by more than 0.5". `_computeFrameTimes` actually computes `offTimes` from `exd < 0.5`, which also matches every flat (zero-difference) sample. The new class uses `exd < -0.5`. The two rules are different, and nothing checks that they agree. `completePulses()` (which decides how many frames count as settled) and the final frame times can disagree. A maintainer who trusts the docstring will not look for the discrepancy when settled-frame counts and final frame times diverge, or when someone edits one rule and assumes the other follows.
- **Importance:** 4 — the comment asserts equivalence that is false in the code it points at, and the settled-frame gate depends on it.
- **Action:** fix
- **Solutions:**
  - **F1.1** Correct the docstring to state exactly how the rule differs from `frameTimes()` and why the difference is safe; or
  - **F1.2** Share one edge-detection helper between `_ExposureEdges` and `_computeFrameTimes`, so the rule cannot drift.

### F2. `partialResult()` swallows failure paths silently and returns an ambiguous `self.resultObj`

- **Where:** acq4/devices/Camera/Camera.py:793-815 (`partialResult`), `_updatePartial` (`if not self.lock.tryLock(): return`)
- **Scope:** in-diff
- **Problem:** When `_future is None`, when `_partialLock` is busy, or when `_updatePartial` cannot take the result lock, the code returns early and logs nothing. The caller gets either `None` or a stale result and cannot tell "no frames yet" from "skipped this update". `getattr(self._future, "peekAtResult", None)` falls back to `[]` with no log, so a future type lacking `peekAtResult` yields a camera that never settles a frame and leaves nothing to debug. Someone debugging "camera dock never updates" has nothing to go on.
- **Importance:** 3 — the skips are intentional (docstring says never waits), but the silent fallbacks leave no trace.
- **Action:** fix
- **Solutions:**
  - **F2.1** Log at debug level (once per task) when the future lacks `peekAtResult` or when updates are skipped on contention.
  - **F2.2** Call `peekAtResult` directly if every future type supplies it, removing the silent fallback.

### F3. `info()` reads state without the lock and its docstring overstates `validFrames`

- **Where:** acq4/devices/Camera/Camera.py:966-977
- **Scope:** in-diff
- **Problem:** `info()` takes `frames = self._frames` and reads `_frameTimesPrecise` without `self.lock`, while `_updatePartial` and `_finish` swap `_frames` and clear the caches under that lock. During a run, `preciseTiming` can be stale relative to `validFrames`, because the cache is only populated when `frameTimes()` has been called and is cleared on each update. The docstring says `validFrames` is the "number of frames in this result", which hides that `preciseTiming` may not describe those frames yet.
- **Importance:** 2 — a reader would assume the two fields are consistent.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Take `self.lock` in `info()`, or note in the docstring that `preciseTiming` is only meaningful after `frameTimes()` has been called.

### F4. `getResult()` fallback replaces the partial object, with a warning that gives no detail

- **Where:** acq4/devices/Camera/Camera.py:775-785
- **Scope:** in-diff
- **Problem:** The warning "Final frames do not extend the partial result; returning a new object" does not say how many frames differed or which one. It also contradicts the class docstring ("getResult() completes the same object"), and consumers holding the partial object now silently hold a different one. The next person debugging a dock that shows different frames from the stored data cannot tell what happened.
- **Importance:** 2 — the path is logged, but the log carries too little to act on.
- **Action:** fix
- **Solutions:**
  - **F4.1** Include the partial and final frame counts and the first mismatching index in the warning, and mention the fallback in the class docstring.

### F5. `settleSpecs()` uses an infinite delay when the exposure channel is missing, with a misleading reason

- **Where:** acq4/devices/Camera/Camera.py:822-826
- **Scope:** in-diff
- **Problem:** `delay = math.inf if exposure is None else exposure.delay` reuses the reason "waits for the exposure channel". In the `None` case the frames never settle during the run, and the reason text implies the wait will end. `_preciseTimingApplies()` requires `"exposure" in self.bufferedChannels`, so this branch looks unreachable. Nothing says so, which makes it either dead code or an unexplained invariant.
- **Importance:** 1 — minor, an unreachable branch with a slightly misleading message.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Drop the `None` case, or give it its own reason text.
