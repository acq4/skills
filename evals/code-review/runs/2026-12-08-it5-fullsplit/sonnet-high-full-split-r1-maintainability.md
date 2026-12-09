# Maintainability review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

### F1. `_ExposureEdges` docstring claims it uses `frameTimes()`' edge rule, but the off-edge rule differs

- **Where:** acq4/devices/Camera/Camera.py:865-880 (`_ExposureEdges` docstring, `update`), compare `_computeFrameTimes` (`inds = np.argwhere(exd < 0.5)`, ~line 1048)
- **Scope:** in-diff
- **Problem:** The docstring says "Uses CameraTaskResult.frameTimes()' edge rule: ... an off-edge, less by more than 0.5". `frameTimes()` actually finds off times with `exd < 0.5` (every non-rising sample), while `_ExposureEdges.update` uses `exd < -0.5`. Only the on-edge rule and the `startsHigh` rule are shared. The off-edge difference currently has no visible effect, because `frameTimes()` uses offTimes only for the unused `txLen`/`expLen`. The next person to fix or use `offTimes` there will trust the docstring and believe the two detectors agree. The settled-frame count and the final frame times can then diverge with nothing to flag it. No test or shared helper ties the two copies together.
- **Importance:** 4 — the comment asserts equivalence that is false today, and there are two independent copies of a rule that has to stay identical.
- **Action:** fix
- **Solutions:**
  - **F1.1** Correct the docstring to state the actual difference (off-edges are strict `< -0.5` here), or drop the equivalence claim.
  - **F1.2** Extract one edge-detection helper used by both `_ExposureEdges.update` and `_computeFrameTimes`, so the rule exists once.
  - **F1.3** Add a test that runs both detectors on the same traces and asserts the on-edge indices match.

### F2. Fixed-count acquisition is detected by probing the future with `getattr(..., "peekAtResult", None)`

- **Where:** acq4/devices/Camera/Camera.py:809-812 (`partialResult`); the fixed-count branch in `settleSpecs` (~line 818)
- **Scope:** in-diff
- **Problem:** `partialResult` decides "fixed-count acquisitions deliver their frames only at the end" by checking whether the future happens to have a `peekAtResult` method. The real fixed-count future is an `asynch(...)` future with no such method, and the test fake `FakeFixedFuture` mimics that by omitting it. `settleSpecs` makes the same decision a different way, with `self.fixedFrameCount is not None`. A reader of `partialResult` has to infer from a one-line comment which futures lack the method. If `peekAtResult` is ever added to the fixed-count future, or the method is renamed on `FrameAcquisitionFuture`, partials silently become empty (`[]`) or start returning half-collected fixed-count frames. `settleSpecs` would still declare `delay=inf`, and nothing would fail.
- **Importance:** 2 — a duck-typing fallback hides the real condition, but the comment gives a clue and the failure only shows up if the future classes change.
- **Action:** fix
- **Solutions:**
  - **F2.1** Branch on `self.fixedFrameCount is not None` in `partialResult`, as `settleSpecs` does, and call `self._future.peekAtResult()` directly.

### F3. Completion state is stored twice: `CameraTask._resultComplete` and `CameraTaskResult.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766-785, 799-805 (`CameraTask`); `SettlementMixin._complete`, set by `_finish` and the constructor
- **Scope:** in-diff
- **Problem:** `getResult` sets `_resultComplete = True` under `_partialLock` right after `_finish()` has already set the result's own `_complete`. `partialResult` reads the task flag (twice, around the lock) instead of asking `self.resultObj.isComplete()`. A maintainer who changes how a result becomes complete (for example the replace-object path in `getResult`, or a future early stop) has to keep both in step. If they diverge, `getResult` re-enters the finish path, or `partialResult` mutates a result that has been published as complete.
- **Importance:** 2 — a duplicated flag, harmless while the two writes sit together in one block.
- **Action:** ignore
- **Solutions:**
  - **F3.1** Drop `_resultComplete` and use `self.resultObj is not None and self.resultObj.isComplete()`, perhaps through a small `_isResultComplete()` helper.

### F4. `_updatePartial` silently skips the update when the result lock is busy

- **Where:** acq4/devices/Camera/Camera.py:932-947 (`_updatePartial`), with the caller at ~line 813
- **Scope:** in-diff
- **Problem:** If `self.lock.tryLock()` fails (for example a consumer inside `asMetaArray()` or `frameTimes()` holds it), the method returns with no log, no counter and no return value. `partialResult()` then returns the result as if it had been updated. The docstring says "Skipped while the lock is held", so the skip is intended and the next partial catches up. Someone debugging "the camera dock lagged or stalled" has nothing to look at. Neither `partialResultErrors` nor a debug log shows how many updates were dropped, and `partialResult` cannot tell the skip from a real update. This matters most for the last partial before the task ends.
- **Importance:** 2 — the skip is documented and recoverable, but it is a silent fallback that leaves no trace.
- **Action:** log_friction
- **Solutions:**
  - **F4.1** Return a bool from `_updatePartial`, and have `partialResult` write a debug-level log line or bump a counter when an update is skipped.

### F5. Dead and noisy code is re-indented inside `_computeFrameTimes` and now shows up as part of this diff

- **Where:** acq4/devices/Camera/Camera.py:1020-1062 (`_computeFrameTimes`: `try: ... except: raise`; unused `txLen` and `expLen`; the empty `pass` branch with its comment)
- **Scope:** outside-diff
- **Problem:** The diff moves this block out of a `with self.lock:` and re-indents it. That makes `try/except: raise` (a no-op), `txLen`/`expLen` (computed, never read) and the `if ... pass` branch (a long comment with no code) look newly written. The next reader also has to decide whether `offTimes` matters. That is exactly what F1's docstring claim obscures.
- **Importance:** 1 — pre-existing; the move changes only the nesting.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Leave it. If F1.2 is taken, remove the unused `offTimes`, `txLen` and `expLen` in the same change.
