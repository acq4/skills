# Duplication review: acq4/devices/Camera/Camera.py

Range: mini-rig 175c16bf..claude/partial-task-results 8fe76c61. Lens: duplication. Line numbers are for the head commit.

### F1. Exposure edge detection is written twice, and the copy's docstring claims a rule the original does not use

- **Where:** acq4/devices/Camera/Camera.py:865–903 (`_ExposureEdges`), 839–851 (`_settledFrameCount`), 1036–1049 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** The settled frame count depends on `_ExposureEdges` finding the same exposure pulses that `frameTimes()` later uses to assign final times. These are two separate implementations: an incremental one (`exd > 0.5` / `exd < -0.5`, with `startsHigh` adding sample 0) and the whole-trace one (`argwhere(exd > 0.5) + 1`, `triggerProtocol and ex[0] > 0.5`, and the exposure row looked up by `hasColumn`/`["Channel":"exposure"]`). The `_ExposureEdges` docstring says it "uses CameraTaskResult.frameTimes()' edge rule", but the off-edge rules already differ: `frameTimes` uses `exd < 0.5` (line 1048), which matches every sample that does not rise, and `_ExposureEdges` uses `exd < -0.5`. Today this does no harm, because `frameTimes` only uses off-times for `txLen`/`expLen`, which are computed and never read. Still, the claim is false, and the agreement between the two copies is exactly what makes a camera frame "settled means final". Suppose someone edits the threshold, the `startsHigh`/`triggerProtocol` handling, or the 0.5 rule in `frameTimes` (for example to fix the `< 0.5` typo, or to let precise timing depend on off-edges). Then the settled count silently drifts from the final times, and frames get published as settled with times that later change. The only check is in a test outside this scope, and it covers the PRECISE trigger setup only (`test_partial_frame_times_are_final_times`). The PR also notes the camera path is untested on hardware.
- **Importance:** 3: a rule kept in two places that must agree, and the stated parity is already inaccurate. A test outside this scope partly guards it.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move on/off edge detection into one helper (for example `_exposureEdgeIndices(ex, startsHigh, prev=None)`). Have `_computeFrameTimes` call it on the whole trace and `_ExposureEdges.update` call it per chunk.
  - **F1.2** At minimum, fix the `_ExposureEdges` docstring so it says which rule it copies (on-edges only), and add a test that checks settled counts against final `frameTimes()` in triggerProtocol mode as well.

### F2. Completing the published partial is implemented twice with opposite failure policies

- **Where:** acq4/devices/Camera/Camera.py:764–791 (`CameraTask.getResult`), 949–952 (`_isPrefixOf`); compare acq4/devices/DAQGeneric/resultAccumulator.py `getResult`/`_finish`/`_fail`
- **Scope:** in-diff
- **Problem:** `CameraTask` reimplements the lifecycle that `ResultAccumulator` already owns: a complete flag beside the result, a partial lock, a double-checked fast path, and "complete the partial object or else...". The two copies disagree on the "or else". `ResultAccumulator` logs an error and raises if the final data does not extend what was published, which matches the stated intent ("getResult() logs and raises instead of returning a different object"). `CameraTask.getResult` logs a warning and quietly returns a new `CameraTaskResult` (line 778). A consumer that kept the partial object then holds a stale, never-completed result, and the only sign is a warning. Lock waiting also differs: the accumulator gives up after `_FINISH_LOCK_TIMEOUT`, while the camera blocks on `_partialLock` and `self.lock` with no timeout. A future change to the failure contract has to find and change both places.
- **Importance:** 3: the same rule lives in two places and has already drifted from the PR's stated contract. The mismatch path is unlikely in practice, since frames are the same objects from one future.
- **Action:** fix
- **Solutions:**
  - **F2.1** Make the camera mismatch path log an error and raise, matching `ResultAccumulator._fail`, so there is one contract.
  - **F2.2** Pull the shared "partial object, then complete it once under a bounded lock, raise on mismatch" lifecycle into a small helper in `acq4/util/partial_results.py` that both the accumulator and `CameraTask` use.

### F3. The "precise timing applies" condition is restated rather than shared with frameTimes()

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 1032–1035 and 1057–1067 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` says in its docstring that it predicts when `frameTimes()` will take times from the exposure channel, but it re-derives that condition instead of sharing it. It is written in the opposite polarity (`triggerMode != "Normal" or triggerProtocol` against `== "Normal" and not triggerProtocol`) and checks exposure differently (`"exposure" in self.bufferedChannels` against `daqResult.hasColumn("Channel", "exposure")`). If one copy changes, for instance by implementing the `pass` branch that guesses times in Normal mode, then `settleSpecs()` and `_settledFrameCount` hand out settled frames, or report a lag of 0 ("camera timestamps"), while `frameTimes()` rewrites those frames' times at completion.
- **Importance:** 2: matches today, and the fix is easy.
- **Action:** fix
- **Solutions:**
  - **F3.1** Have `_computeFrameTimes` decide whether to use exposure times by calling the task's `_preciseTimingApplies()`, or a shared module-level predicate on `camCmd`, so there is one source.

### F4. `_resultComplete` duplicates the result's own `isComplete()` state

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804; 922–924 and 954–961 (`_setComplete` in `CameraTaskResult`)
- **Scope:** in-diff
- **Problem:** `CameraTask._resultComplete` and `self.resultObj.isComplete()` record the same fact, and only the ordering inside `getResult` keeps them in step. Both code paths happen to set them together today: `_finish` or `complete=True`, then the flag. Any new path that completes or replaces `resultObj` without touching the flag, or the reverse, would make `partialResult()` return a completed object as if it were partial, or keep updating a finished one.
- **Importance:** 2: in step today, cheap to remove.
- **Action:** fix
- **Solutions:**
  - **F4.1** Replace the flag with `self.resultObj is not None and self.resultObj.isComplete()`.

### F5. Cache reset is listed twice, in `__init__` and `_clearCaches`

- **Where:** acq4/devices/Camera/Camera.py:913–921, 927–931; also the near-duplicate update bodies in 933–947 (`_updatePartial`) and 954–961 (`_finish`)
- **Scope:** in-diff
- **Problem:** `__init__` and `_clearCaches` each set the same four fields (`_marr`, `_arr`, `_frameTimes`, `_frameTimesPrecise`). If a new lazy cache is added to `__init__` but not to `_clearCaches`, partial updates will serve stale data from it. That would break the "partial caches equal final" property that `test_final_matches_legacy(usePartialCaches=True)` relies on. `_updatePartial` and `_finish` also both repeat "assign frames/daqResult, clear caches, set settled".
- **Importance:** 2: easy, obvious fix.
- **Action:** fix
- **Solutions:**
  - **F5.1** Call `self._clearCaches()` from `__init__` in place of the four assignments. Optionally, have `_finish` and `_updatePartial` share a `_replace(frames, daqResult)` helper.

### F6. The fixed-frame-count "no partial frames" rule is expressed two different ways

- **Where:** acq4/devices/Camera/Camera.py:809–811 (`getattr(self._future, "peekAtResult", None)`), 820–821 (`settleSpecs`); 710–711, 728–731 (future construction)
- **Scope:** in-diff
- **Problem:** `settleSpecs()` reports `frames` as never updating when `self.fixedFrameCount is not None`. `partialResult()` reaches the same conclusion by duck typing, on the grounds that the fixed-count future happens to lack `peekAtResult`. These two have to agree, but they key on different facts. If the fixed-count path ever returns a future with `peekAtResult` (for example a `FrameAcquisitionFuture`, as the non-fixed branch uses), partials would publish frames while the TaskRunner `!` report says they won't update. The reverse also holds: a non-fixed future without the method would publish none while the report promises updates with zero lag.
- **Importance:** 2: harmless today, and the fix is a one-line condition.
- **Action:** fix
- **Solutions:**
  - **F6.1** Branch on `self.fixedFrameCount is not None` in `partialResult()`, the same test `settleSpecs()` uses, and call `self._future.peekAtResult()` directly otherwise.
