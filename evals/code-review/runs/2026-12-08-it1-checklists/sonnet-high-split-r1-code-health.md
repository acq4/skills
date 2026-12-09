# Code-health review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

Lens: code-health. Read-only review via `git show`/`git diff` against the worktree; nothing was edited. (One attempted `git checkout --detach` was blocked and not retried.)

### F1. Exposure edge rule is implemented twice, and the new copy's docstring claims a match it does not have

- **Where:** acq4/devices/Camera/Camera.py:`_ExposureEdges` (class docstring, `update`, `completePulses`) vs `CameraTaskResult._computeFrameTimes` (the `exd > 0.5` / `exd < 0.5` / `triggerProtocol and ex[0] > 0.5` block)
- **Scope:** in-diff
- **Problem:** "Settled means final" for camera frames rests on `_ExposureEdges` agreeing with the edge detection that `_computeFrameTimes` later runs on the full array. Two implementations are kept in step by hand. They are not in step today: the docstring says it "uses CameraTaskResult.frameTimes()' edge rule" with an off-edge being a drop of more than 0.5, but `_computeFrameTimes` finds off-edges with `exd < 0.5` (any non-rising sample) while `_ExposureEdges` uses `exd < -0.5`. A reader who trusts the docstring will think the two are interchangeable. A future edit to either one will not fail anything until a rig shows frame times that differ between the partial and final result. The off-edge difference is probably harmless today, because `txLen`/`expLen` are computed from `offTimes` but never used afterwards, and on-edge times alone set the frame times. That is something a reader has to work out for themselves.
- **Importance:** 4 — the invariant the whole feature depends on is guarded by a hand-synchronised duplicate plus a comment that is false in one detail.
- **Action:** fix
- **Solutions:**
  - **F1.1** Make `_computeFrameTimes` use `_ExposureEdges` for on-edge times (feed it the whole array and read the edge list). One rule then drives both the partial gating and the final times. Delete the unused `offTimes`/`txLen`/`expLen` code, or leave it and correct the docstring.
  - **F1.2** If the duplicate stays, correct the docstring to say exactly where it differs, and add a test that runs both on the same exposure traces and compares the on-edge indices.

### F2. "Does precise timing apply" is decided by two separate conditions

- **Where:** Camera.py:`CameraTask._preciseTimingApplies`, `settleSpecs`, `_settledFrameCount`; `CameraTaskResult._computeFrameTimes` (the `triggerMode == "Normal" and not triggerProtocol` branch)
- **Scope:** in-diff
- **Problem:** The new helper restates the trigger condition that `_computeFrameTimes` already tests inline (negated, with an empty `pass` branch). The helper's docstring says it is true if `frameTimes()` "will take frame times from the exposure channel". That is stronger than what `_computeFrameTimes` does: it also needs the exposure column to exist in the DAQ result and `len(onTimes) > 0`. If someone changes the trigger conditions in one place, `settleSpecs()` and the settling logic will disagree with the times actually produced. The user-facing "won't update during the run" report would then be wrong without anything failing.
- **Importance:** 3 — a second copy of one fact, and a docstring that over-claims.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` call `self._task._preciseTimingApplies()` in place of the inline Normal-mode check. Narrow the docstring to "trigger configuration that makes exposure timing authoritative".

### F3. Fixed-frame-count acquisitions are detected by two different tests

- **Where:** Camera.py:`CameraTask.partialResult` (`getattr(self._future, "peekAtResult", None)` and the "fixed-count acquisitions deliver their frames only at the end" comment) vs `CameraTask.settleSpecs` (`self.fixedFrameCount is not None`)
- **Scope:** in-diff
- **Problem:** The same fact, "this task is fixed-count", is read in `settleSpecs` from the command and in `partialResult` by duck-typing the future. The duck-typing check also depends on the future classes differing in a method the test fakes have to omit on purpose (`camera_fakes.py`: "no peekAtResult()"). Adding `peekAtResult` to the fixed-count future would silently change behaviour. The `getattr` fallback is also a defensive check that the code does not need, since the task already knows which kind of future it has.
- **Importance:** 3 — two sources of one fact, and an implicit contract between a method name and a mode.
- **Action:** fix
- **Solutions:**
  - **F3.1** Branch on `self.fixedFrameCount is None` in `partialResult` (`arrived = self._future.peekAtResult() if self.fixedFrameCount is None else []`), and drop the `getattr`.

### F4. Result completion and partial state are guarded by three locks and three flags, and a skipped update is silent

- **Where:** Camera.py:`CameraTask.__init__` (`_resultComplete`, `_partialLock`), `partialResult`, `getResult`; `CameraTaskResult._updatePartial` (`lock.tryLock()`), `_finish`, `isComplete`
- **Scope:** in-diff
- **Problem:** "Is the result complete" lives in `CameraTask._resultComplete` and in `CameraTaskResult._complete` (via `SettlementMixin`), and the code sets both by hand. The task also has `lock`, `_partialLock` and the result's `lock`. Two of the three are used with non-blocking acquisition (`acquire(blocking=False)` and `tryLock()`), so a partial that loses the race is dropped. The caller then gets back a result whose settlement lags, with no sign that an update was skipped. For a feature meant to give "settled data while a task runs", a reader has to prove a lock-ordering argument (reader thread takes `_partialLock` then `tryLock`s the result; `getResult` takes `_partialLock` then blocks on the result lock) to be sure there is no deadlock and no lost final state. The code never states that argument.
- **Importance:** 3 — hard to reason about and to extend, though it appears to work.
- **Action:** fix
- **Solutions:**
  - **F4.1** Derive completeness: replace `_resultComplete` with `self.resultObj is not None and self.resultObj.isComplete()`, so there is one flag.
  - **F4.2** Add a short comment at the lock declarations stating the order and the rule that a dropped partial is recovered by the next one. Count dropped partials, or log them at debug level, so lag has a visible cause.

### F5. Premise: "the partial result is the same object as the final result" forces most of the machinery in `CameraTaskResult`

- **Where:** Camera.py:`CameraTaskResult._updatePartial`, `_finish`, `_clearCaches`, `_isPrefixOf`; `CameraTask.getResult` ("Final frames do not extend the partial result; returning a new object" branch)
- **Scope:** in-diff (the requirement itself is in the PR's design, outside the diff)
- **Problem:** Making the camera result a mutable, in-place object means cache invalidation (`_clearCaches`), a prefix identity check (`_isPrefixOf`, comparing frames with `is`), a `tryLock` dance, and a fallback in `getResult` that creates a different object and so breaks the very contract it exists to keep. In that fallback, consumers holding the earlier partial are left with an object that never completes, and the only trace is one warning. Unlike the DAQ arrays, a camera result is a list of references to immutable-ish frames, so a fresh snapshot per partial would be cheap and would remove the locking, `_finish`, `_isPrefixOf` and `_resultComplete`. Consumers would hold a complete object only from `getResult()`. The in-place contract is stated for device tasks in general, so I cannot tell whether camera should be exempt.
- **Importance:** 3 — most of the added complexity in this file comes from this one requirement, and the escape hatch is the weakest part of it.
- **Action:** ask_human
- **Solutions:**
  - **F5.1** Ask whether the identity guarantee must hold for camera results. If not, make `partialResult()` return a fresh `CameraTaskResult(complete=False)` snapshot each time and delete the in-place update path.
  - **F5.2** If it must hold, delete the "new object" fallback in `getResult` and fail loudly instead, as the PR says the DAQ side does ("logs and raises").

### F6. Lazily built `_exposureEdges` state, and edge detection placed in the device module

- **Where:** Camera.py:`CameraTask.__init__` (`self._exposureEdges = None`), `_settledFrameCount`; `_ExposureEdges`
- **Scope:** in-diff
- **Problem:** The incremental edge tracker is created inside `_settledFrameCount`, from the row index and `triggerProtocol` flag at that moment. `__init__` only declares it as None. The class is a self-contained helper with no camera dependencies, but it sits in a file of over 1,400 lines that already mixes device, task and result code. Anyone looking for how settling works has to read the device module top to bottom.
- **Importance:** 2 — a minor structure cost.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Optionally move `_ExposureEdges` to a small module (alongside `acq4/util/partial_results.py`) when F1.1 makes it the shared edge rule.
