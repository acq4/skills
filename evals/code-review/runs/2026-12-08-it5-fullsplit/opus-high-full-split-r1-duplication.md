# Duplication review: acq4/devices/Camera/Camera.py

Lens: duplication. Range: mini-rig 175c16bf..claude/partial-task-results 8fe76c61. Scope: acq4/devices/Camera/Camera.py. Line numbers are in the head version.

### F1. The exposure edge-detection rule is written twice, and the two copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:865–903 (`_ExposureEdges`), 1036–1049 (`CameraTaskResult._computeFrameTimes`), 847 and 1045 (two separate reads of `triggerProtocol` for the starts-high case)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements the edge rule from `_computeFrameTimes`: cast to int32, on-edge where the diff is > 0.5 at index+1, and a leading on-edge at sample 0 when `triggerProtocol` is set and `ex[0] > 0.5`. Its docstring says it "Uses CameraTaskResult.frameTimes()' edge rule". For off-edges that claim is already false. `_ExposureEdges` uses `exd < -0.5`; `_computeFrameTimes` uses `exd < 0.5` (line 1048), which matches every sample that does not rise. Today nothing breaks, because frameTimes only uses its off-edges for `txLen`/`expLen`, and it computes those and never reads them. But the incremental copy decides which frames count as settled, and the batch copy decides their final times. If someone edits one copy (a threshold, the starts-high handling, how a missed first edge is treated), frames get published as settled with times that the final computation then changes. That breaks the PR's "settled means final" guarantee. Nothing catches it, because the camera's final check (`_isPrefixOf`) compares frame identity, not times.
- **Importance:** 3. Two copies of a rule that must agree, one docstring claim already untrue, and no check to catch drift.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the on-edge rule into one helper (for example `_exposureOnEdgeIndices(ex, startsHigh, prev=None)`) and call it from both `_ExposureEdges.update` and `_computeFrameTimes`. Keep the off-edge rule only in `_ExposureEdges` and remove the "edge rule" claim from its docstring, or fix line 1048 to `< -0.5` in its own commit.
  - **F1.2** At minimum, correct the `_ExposureEdges` docstring so it does not say the off-edge rule matches frameTimes, and add a test that compares `_ExposureEdges` on-edges against `_computeFrameTimes` onTimes for the same trace, split into chunks.

### F2. "When are frame times taken from the exposure channel" is decided in two places

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`CameraTask._preciseTimingApplies`), 1028–1031 and 1057–1062 (`_computeFrameTimes`: exposure-column check and the trigger-mode branch with its `pass` placeholder), 818–829 (`settleSpecs`, which uses `_preciseTimingApplies`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` restates the condition from `_computeFrameTimes`: (triggerMode != "Normal" or triggerProtocol) and an exposure channel present. Its docstring says it mirrors that method ("True if CameraTaskResult.frameTimes() will take frame times from the exposure channel"). The two copies match today. But `_computeFrameTimes` keeps a placeholder branch for Normal mode ("Can we make a good guess about frame times even without having triggered the first frame? ... pass"), which invites exactly the edit that would split them. If that branch is ever filled in, `_preciseTimingApplies` still returns False. Frames would then settle immediately on camera timestamps, and the final result would rewrite those times from the exposure trace. `settleSpecs` would also tell the TaskRunner `!` report "camera timestamps / 0 s lag" when that is wrong. The default `"triggerMode", "Normal"` and the `triggerProtocol` lookup are now spelled out in four places (670, 690, 834–835, 1058–1059).
- **Importance:** 3. A rule that must agree, written twice, next to a placeholder that invites one-sided edits.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` call `self._task._preciseTimingApplies()` for its trigger-mode decision, so one predicate drives both settlement and timing.
  - **F2.2** Put the trigger test in one small function (for example `_cameraIsTriggered(camCmd)`) and call it from `configure`, `_preciseTimingApplies` and `_computeFrameTimes`.

### F3. Camera has its own copy of the "final result disagrees with the partial" policy, and it contradicts the shared one

- **Where:** acq4/devices/Camera/Camera.py:775–785 (`getResult`), 954–961 (`_finish`, which blocks on `self.lock` with no timeout); compare acq4/devices/DAQGeneric/resultAccumulator.py:12, 160–175
- **Scope:** in-diff (the shared side is outside the scope)
- **Problem:** The PR states one rule for all tasks: if settled values disagree with the final data, or a chunk listener holds the result too long, `getResult()` "logs and raises instead of returning a different object". `ResultAccumulator` does that: `logger.error` + `RuntimeError`, plus a `_FINISH_LOCK_TIMEOUT` on the result lock. `CameraTask.getResult` re-implements the check differently. When final frames do not extend the partial ones, it logs a warning and returns a **new** `CameraTaskResult`. And `_finish` waits on the result lock forever instead of timing out. A dock or analysis module holding the partial object then keeps a stale, never-completed result, while `getResult()` callers get a different object. This is the silent split the shared rule exists to prevent. Because the camera's copy of the policy lives apart from the DAQ copy, the two will keep diverging as either one changes. `test_camera_partial_results.py:318` asserts the warning, so the divergence looks deliberate, but the PR description does not mention it.
- **Importance:** 3. Two implementations of a cross-device contract, with opposite behaviour, and only one of them is documented.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Make the camera follow the shared policy: log an error and raise on a non-prefix final, and use a bounded lock acquire in `_finish`. If possible, share the message and timeout constant with `resultAccumulator`.
  - **F3.2** If cameras really need the fallback, say so in the PR description and in the `getResult` docstring as a documented exception to the rule.

### F4. `_resultComplete` duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804; `SettlementMixin._setComplete` via 925 and 960
- **Scope:** in-diff
- **Problem:** The task keeps a `_resultComplete` flag next to the result's own completion state (`SettlementMixin._complete`, set by `CameraTaskResult(..., complete=True)` and `_finish`). Both are set together in `getResult` today, but they have to be kept in step by hand. If another completion path calls `_finish` without setting the flag, `partialResult` keeps calling `_updatePartial` on a finished result. If something sets the flag without completing the result, `getResult` returns an object that says `isComplete() == False`.
- **Importance:** 2. Cheap to remove, and the drift today is only hypothetical.
- **Action:** fix
- **Solutions:**
  - **F4.1** Drop `_resultComplete` and test `self.resultObj is not None and self.resultObj.isComplete()`.

### F5. `_clearCaches` repeats the cache fields that `__init__` initialises

- **Where:** acq4/devices/Camera/Camera.py:917–921 (`CameraTaskResult.__init__`), 927–931 (`_clearCaches`)
- **Scope:** in-diff
- **Problem:** The same four assignments (`_marr`, `_arr`, `_frameTimes`, `_frameTimesPrecise`) appear in both places. If someone adds a cache to `__init__` and not to `_clearCaches`, a partial update (`_updatePartial`) or `_finish` leaves a stale cached value built from the old frames.
- **Importance:** 2. Trivial fix that removes a real drift path.
- **Action:** fix
- **Solutions:**
  - **F5.1** Call `self._clearCaches()` from `__init__` instead of repeating the assignments.

### F6. "Fixed frame count means no partial frames" is encoded in two different ways

- **Where:** acq4/devices/Camera/Camera.py:821–822 (`settleSpecs` checks `self.fixedFrameCount is not None`), 809–811 (`partialResult` relies on the future lacking `peekAtResult`)
- **Scope:** in-diff
- **Problem:** `settleSpecs` reports frames as never settling based on `fixedFrameCount`. `partialResult` withholds frames only because the `asynch(driverSupportedFixedFrameAcquisition)` future happens not to have `peekAtResult`, a duck-typed fact the code comment describes ("fixed-count acquisitions deliver their frames only at the end"). If the fixed-count path ever returns a future with `peekAtResult`, frames get published as settled while `settleSpecs` still says they never update. The reverse also holds: if the indefinite path's future loses `peekAtResult`, partials stall with no reported reason.
- **Importance:** 2. Minor. The fix is easy and makes the rule explicit.
- **Action:** fix
- **Solutions:**
  - **F6.1** In `partialResult`, use `[] if self.fixedFrameCount is not None else self._future.peekAtResult()` so both places use the same fact.
