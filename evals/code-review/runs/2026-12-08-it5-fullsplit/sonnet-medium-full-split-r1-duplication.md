# Duplication review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

### F1. Exposure edge rule is re-implemented in `_ExposureEdges`, and the copy is not the same rule

- **Where:** acq4/devices/Camera/Camera.py:`_ExposureEdges.update` (about 886-905) vs `CameraTaskResult._computeFrameTimes` (about 1035-1051)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements the on/off edge detection that `_computeFrameTimes` uses on the final data. Its docstring claims "CameraTaskResult.frameTimes()' edge rule". The two differ: the settled-count logic counts off-edges as `exd < -0.5`, but `_computeFrameTimes` uses `exd < 0.5`, which also matches every flat sample. Both also inline the `startsHigh` / `triggerProtocol and ex[0] > 0.5` special case. `_settledFrameCount` decides how many frames count as settled from the incremental copy, while the final times come from the original. If the two disagree (any edge-rule change, or the existing `< 0.5` off-edge quirk), frames are published as settled and later get different times. The "settled means final" guarantee then rests on a hand-kept equivalence with no shared code. The final result never rechecks it, because `_isPrefixOf` compares frame identity only.
- **Importance:** 4 — a rule that must agree in two places, which already do not agree textually, guarding the settled-equals-final invariant
- **Action:** fix
- **Solutions:**
  - **F1.1** Extract the edge rule (threshold, int32 cast, startsHigh) into one helper used by both `_ExposureEdges` and `_computeFrameTimes`.
  - **F1.2** Add a test that runs the final `_computeFrameTimes` on random exposure traces and compares its on-edges and completed-pulse count with `_ExposureEdges` fed in arbitrary chunks.

### F2. "Is precise timing in effect" is written three times

- **Where:** Camera.py `_preciseTimingApplies` (about 831-837), `settleSpecs` (about 807-815), `_computeFrameTimes` Normal-mode check (about 1057-1061)
- **Scope:** in-diff
- **Problem:** `_computeFrameTimes` decides precise timing with `triggerMode == "Normal" and not triggerProtocol` (then also requires an exposure column and `len(onTimes) > 0`). `_preciseTimingApplies` restates that condition negated and ANDed with `"exposure" in self.bufferedChannels`, and `settleSpecs` branches on it again. The docstring says it "is True if frameTimes() will take frame times from the exposure channel", but it is a separate copy. If one changes (a new trigger mode, or the `len(onTimes) > 0` fallback), the partial path will treat frames as settled by camera timestamps while the final path rewrites them from the exposure channel, or the reverse. The result is held-back frames that never needed holding, or settled frames whose times change at the end.
- **Importance:** 3 — drift is plausible, and the failure is silent, with times changing at the end
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` call the task's `_preciseTimingApplies()` for the trigger condition so there is one definition.

### F3. Completion is recorded twice: `_resultComplete` beside the result's own completion state

- **Where:** Camera.py `CameraTask.__init__` / `getResult` / `partialResult` (`_resultComplete`) vs `CameraTaskResult._setComplete` / `isComplete()`
- **Scope:** in-diff
- **Problem:** The task keeps a boolean `_resultComplete` and the result object tracks its own completeness via `SettlementMixin`. They are set together under `_partialLock`, but nothing ties them together. A future early return or exception between `result._finish` and `self._resultComplete = True` (or a caller that calls `_finish` elsewhere) leaves the task and result disagreeing. `getResult` would then re-run the whole completion path, including `_future.stop()` and the camera restart logic.
- **Importance:** 2 — small now, but a hand-synchronised duplicate flag
- **Action:** fix
- **Solutions:**
  - **F3.1** Drop `_resultComplete` and test `self.resultObj is not None and self.resultObj.isComplete()`.

### F4. Cache-reset list repeated in `__init__` and `_clearCaches`

- **Where:** Camera.py `CameraTaskResult.__init__` (about 919-922) and `_clearCaches` (about 925-929)
- **Scope:** in-diff
- **Problem:** The four cache fields (`_marr`, `_arr`, `_frameTimes`, `_frameTimesPrecise`) are initialised in `__init__` and reset in `_clearCaches` by separate lists. Adding a cache field means updating both, and a missed one serves stale data after a partial update.
- **Importance:** 2 — easy fix, low consequence
- **Action:** fix
- **Solutions:**
  - **F4.1** Have `__init__` call `_clearCaches()`.

### F5. Frame-list prefix logic split across `_updatePartial`, `_isPrefixOf` and `getResult`

- **Where:** Camera.py `CameraTask.partialResult`, `CameraTaskResult._updatePartial`, `_isPrefixOf`, `getResult`
- **Scope:** in-diff
- **Problem:** The "frames only grow, and are a prefix of the final list" invariant is enforced by `_updatePartial` (grow only on `len >` ) and checked again in `_isPrefixOf` at the end, with a fallback to a new object. These are two copies of one invariant, and `_updatePartial` does not check that the new frames extend the old ones. It only compares lengths, so a mismatch is caught only at the end.
- **Importance:** 1 — noticing only; the final check covers it
- **Action:** ignore
- **Solutions:**
  - **F5.1** Optionally have `_updatePartial` use `_isPrefixOf` before replacing frames.
