# Duplication review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: duplication. Line numbers are from the head commit.

### F1. The camera writes its own "partial result disagrees with final" rule, and it no longer matches the DAQ one

- **Where:** acq4/devices/Camera/Camera.py:774–785 (`getResult`), 949–952 (`_isPrefixOf`); the rule it copies is acq4/devices/DAQGeneric/resultAccumulator.py `_finish` / `_fail`
- **Scope:** in-diff
- **Problem:** The rule "the final result must extend the published partial, or else ..." exists in two places. `ResultAccumulator._finish` logs an error and raises `RuntimeError`, which is what the stated intent promises ("getResult() logs and raises instead of returning a different object"). `CameraTask.getResult` has its own version that logs a *warning* and quietly builds a **new** `CameraTaskResult`. Every consumer that kept the partial object then holds an object that never completes, and the `getResult()` value differs from what they were shown. So the two copies already disagree. Each new device that publishes partials will have to pick one of them by hand, and future changes to the policy will have to be made in both places.
- **Importance:** 4: the copies have already drifted, and the camera copy breaks the stated "loud failure" contract.
- **Action:** fix
- **Solutions:**
  - **F1.1** Make the camera mismatch path log an error and raise, just as `ResultAccumulator._fail` does. Better still, move the log-and-raise helper into `acq4/util/partial_results.py` so both devices call the same function.
  - **F1.2** If replacing the object is actually wanted for cameras, weaken the stated contract so it says so. Then document the exception in the intent and in the `getResult` docstring, so readers don't rely on the DAQ behaviour.

### F2. `_ExposureEdges` re-implements the exposure-edge rule from `_computeFrameTimes`, and its off-edge rule already differs

- **Where:** acq4/devices/Camera/Camera.py:865–904 (`_ExposureEdges`), 1036–1049 (`_computeFrameTimes` edge extraction), 847 (`startsHigh` taken from `triggerProtocol`)
- **Scope:** in-diff
- **Problem:** Each frame's settled status depends on reproducing exactly the on-edges that `frameTimes()` will later use: the int32 cast, `diff > 0.5`, the `+1` index offset, and the extra edge at sample 0 when `triggerProtocol` is set and `ex[0] > 0.5`. That rule is written twice, once incrementally in `_ExposureEdges.update` and once as a batch in `_computeFrameTimes`, and nothing keeps them in step except a docstring. The docstring says `_ExposureEdges` "uses CameraTaskResult.frameTimes()' edge rule … an off-edge, less by more than 0.5". But `frameTimes` detects off-edges with `exd < 0.5` (line 1048), not `exd < -0.5`. The off-edge copies therefore already differ (harmless today, because `frameTimes` only feeds off-times into the unused `txLen`/`expLen`). Suppose someone later changes the threshold, the first-edge rule, or the edge-to-frame mapping in `frameTimes`. The settled count would then admit frames whose times still change, which silently breaks "settled means final", or would hold frames back for the whole run. The camera-hardware path is listed as unverified, so drift here would go unnoticed.
- **Importance:** 3: a rule kept in two places that must agree for "settled means final" to hold, and the copies already differ in one part.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` get its on-edges from `_ExposureEdges`: run it over the full exposure row (`update(data, n)`) and index `timeVals` with its on-edge indices. That leaves a single edge rule.
  - **F2.2** At minimum, correct the `_ExposureEdges` docstring so it stops claiming the off-edge rule matches. Add a test that, for random exposure traces split into random chunks, compares `_ExposureEdges` on-edges with the `onTimes` from `frameTimes`.

### F3. `_preciseTimingApplies` restates the condition under which `frameTimes` uses the exposure channel

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 1030–1031 and 1057–1065 (`_computeFrameTimes`), 659–663 (`configure`)
- **Scope:** in-diff
- **Problem:** The docstring of `_preciseTimingApplies` defines it as "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel", but it re-derives that condition rather than sharing it: `triggerMode != "Normal" or triggerProtocol`, combined with an exposure channel being recorded. `frameTimes` has its own negated copy (`== "Normal" and not triggerProtocol`) and tests for the channel differently (`daqResult.hasColumn("Channel", "exposure")` against `"exposure" in self.bufferedChannels`). Suppose the copies drift, for example a new trigger mode treated differently in one place, or the default for a missing `triggerMode` changed in one copy. If `_preciseTimingApplies` returns False while `frameTimes` uses exposure times, every arrived frame is published as settled with camera timestamps, and the final times then rewrite them. In the opposite case, frames are held back for no reason and `settleSpecs` reports the wrong lag.
- **Importance:** 3: a second copy of a rule that decides whether published frames are final.
- **Action:** fix
- **Solutions:**
  - **F3.1** Have `_computeFrameTimes` call `self._task._preciseTimingApplies()`, or a shared `_triggered()` helper, instead of re-testing `triggerMode`/`triggerProtocol` inline.

### F4. Whether the camera is in fixed-frame-count mode is worked out two different ways

- **Where:** acq4/devices/Camera/Camera.py:809–811 (`partialResult`: `getattr(self._future, "peekAtResult", None)`), 821–822 (`settleSpecs`: `self.fixedFrameCount is not None`)
- **Scope:** in-diff
- **Problem:** `settleSpecs` decides that frames do not settle until the end by checking `fixedFrameCount`. `partialResult` reaches the same conclusion by duck-typing the future's class: `asynch(...)` futures have no `peekAtResult`, while `FrameAcquisitionFuture` does. The comment ties the two together ("fixed-count acquisitions deliver their frames only at the end"), but nothing in the code does. If `driverSupportedFixedFrameAcquisition` someday returns a `FrameAcquisitionFuture`, or the streaming future loses `peekAtResult`, partials will start publishing frames that `settleSpecs` (and therefore the TaskRunner `!` report) says will not update, or the other way round.
- **Importance:** 2: an easy, obvious fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** In `partialResult`, use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`.

### F5. `CameraTask._resultComplete` duplicates `CameraTaskResult.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804 (task flag), 922–924 and 954–961 (`_setComplete` on the result)
- **Scope:** in-diff
- **Problem:** Completion is now recorded both as a task flag and as the result's `SettlementMixin._complete`. They are only kept in step because every path in `getResult` that sets one also sets the other: `CameraTaskResult(..., complete=True)` or `_finish()`, followed by `_resultComplete = True`. A future path that completes or replaces the result without updating both, such as a reset for a re-run or an error path, would leave `partialResult` either skipping updates or still updating a finished object.
- **Importance:** 2: a duplicated fact kept in step by hand; easy to remove.
- **Action:** fix
- **Solutions:**
  - **F5.1** Drop `_resultComplete` and test `r = self.resultObj; r is not None and r.isComplete()`. That works lock-free in the `partialResult` fast path, as the flag does now.

### F6. The cache reset is written twice, and `_finish` / `_updatePartial` repeat the same update sequence

- **Where:** acq4/devices/Camera/Camera.py:917–921 (cache fields in `__init__`), 927–931 (`_clearCaches`), 933–947 (`_updatePartial`), 954–961 (`_finish`)
- **Scope:** in-diff
- **Problem:** `_clearCaches` lists the same four fields that `__init__` initialises. Add a new cached field (as `asMetaArray`/`frameTimes` grow) to only one of them, and partials will serve stale derived data for the old frame list. `_finish` and `_updatePartial` also both repeat the sequence "assign `_frames`/`_daqResult`, `_clearCaches()`, `_setSettled('frames', len)`".
- **Importance:** 2: small, with an obvious fix.
- **Action:** fix
- **Solutions:**
  - **F6.1** Have `__init__` call `self._clearCaches()` in place of the four assignments.
  - **F6.2** Optionally give `_finish` and `_updatePartial` a shared `_setFrames(frames, daqResult)` helper.

### F7. `info()['preciseTiming']` reports a cached flag that each partial update resets

- **Where:** acq4/devices/Camera/Camera.py:976 (`info`), 931 (`_clearCaches` resets `_frameTimesPrecise`), 1090 (set by `_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `preciseTiming` is a cached copy of what `frameTimes()` computes, and `info()` reports the cached copy without computing it. Before this change the flag reset only once per result. Now `_clearCaches()` resets it to False on every partial update and in `_finish`. So during the run, a consumer that calls `result.info()` without first calling `frameTimes()`/`asMetaArray()` reads `preciseTiming: False` even when the times are exposure-derived. `storeResult` gets the right value only because the dict literal happens to call `asMetaArray()` before `info()`.
- **Importance:** 2: a cached value beside its source, and this change makes it go stale far more often.
- **Action:** fix
- **Solutions:**
  - **F7.1** In `info()`, take the value from `self.frameTimes()[1]` (under the lock) rather than reading `_frameTimesPrecise` directly.
