### F1. `_ExposureEdges` re-implements the exposure edge rule from `_computeFrameTimes`, and has already drifted from it

- **Where:** acq4/devices/Camera/Camera.py:865–905 (`_ExposureEdges`), acq4/devices/Camera/Camera.py:1034–1052 (`_computeFrameTimes`, edge extraction)
- **Scope:** in-diff
- **Problem:** The new class says it "uses CameraTaskResult.frameTimes()' edge rule" and holds a second copy of it: int32 cast, `exd = diff`, `> 0.5` on-edges, the `startsHigh` special case for sample 0, and off-edges. The copy is not the same rule. `_computeFrameTimes` computes off-edges as `exd < 0.5`, which is every sample that did not rise, so `offTimes` contains nearly every sample. `_ExposureEdges` uses `exd < -0.5`, the genuine falling edges. The docstring's equivalence claim is therefore false. The two also feed different consumers. `_ExposureEdges.completePulses()` decides how many frames count as settled. `_computeFrameTimes` uses the on-edges to set the final times of those frames. If someone changes the edge rule in one place (for example fixing the `< 0.5` off-edge test, or changing how an on-edge at sample 0 is detected), the settled-frame gate and the final frame times stop agreeing. A frame can then be published as settled with a time that the final result changes. That breaks the "settled means final" guarantee for the camera, and nothing tests the two against each other on real exposure traces.
- **Importance:** 4 — a rule that must agree in two places is already written two different ways, and the divergence risks publishing frame times that later change.
- **Action:** fix
- **Solutions:**
  - **F1.1** Pull the on-edge extraction (int32 cast, diff, `> 0.5`, `startsHigh` handling) into one shared function that returns on-edge sample indices. Have both `_computeFrameTimes` and `_ExposureEdges.update` call it, and decide explicitly whether off-edge means `< -0.5` or `< 0.5`.
  - **F1.2** Have `_computeFrameTimes` take its on-edge indices from an `_ExposureEdges` instance fed the whole exposure row. The incremental class then defines the rule once.
  - **F1.3** If the two are kept separate, add a test that runs both over the same exposure traces (including a trace that starts high and one cut mid-pulse) and asserts that the first `completePulses()` on-edges equal the ones `frameTimes()` uses.

### F2. "Does precise exposure timing apply" is spelled out in three places

- **Where:** acq4/devices/Camera/Camera.py:822–836 (`_preciseTimingApplies`), acq4/devices/Camera/Camera.py:1053–1060 (`_computeFrameTimes`, `triggerMode == "Normal" and not triggerProtocol` branch), acq4/devices/Camera/Camera.py:810–820 (`settleSpecs`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` has a docstring saying it is true if `frameTimes()` will take times from the exposure channel. It restates `frameTimes()`' condition `triggerMode != "Normal" or triggerProtocol` (the negation of the existing `== "Normal" and not triggerProtocol` check) with a different second part: `"exposure" in bufferedChannels` rather than `daqResult.hasColumn("Channel", "exposure")`. The same rule is used a third time by `settleSpecs` (the `"frames"` spec) and `_settledFrameCount`, and the `getattr(..., triggerProtocol)` lookup is repeated in `_ExposureEdges(...)` construction. If `frameTimes()` gains another precise-timing case, or the trigger modes change, `settleSpecs` can promise instant frame updates (`SettleSpec(0.0, "camera timestamps")`) while the final times come from the exposure channel. Frames would then be published with provisional camera-clock times and later rewritten. The reverse can also happen: the dock tells the user frames will lag when they won't.
- **Importance:** 3 — a rule written twice, with a docstring as the only link between the copies.
- **Action:** fix
- **Solutions:**
  - **F2.1** Make `_computeFrameTimes` call `self._task._triggeredExposureTiming()` (the trigger half of `_preciseTimingApplies`) in place of its inline condition, so there is one definition.
  - **F2.2** Give the trigger test a single name on `CameraTask` and use it in `settleSpecs`, `_settledFrameCount` and `_computeFrameTimes`.

### F3. `_resultComplete` is a hand-maintained flag beside `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:629–631, 765–791 (`getResult`), 799–803 (`partialResult`); `CameraTaskResult._setComplete` at acq4/util/partial_results.py:65
- **Scope:** in-diff
- **Problem:** `CameraTask` keeps `_resultComplete`, and the result object it points to already records completion in `_complete` (`isComplete()`). `getResult` sets both: `result._finish(...)` or the `CameraTaskResult(...)` constructor sets the object's flag, and then `self._resultComplete = True` sets the task's flag. `partialResult` tests the task's flag. Because the flag is set separately from the result object, a code path that completes the result object without going through the flag-setting block, or that replaces `self.resultObj` with a complete object, leaves `partialResult` writing into a finished result. The reverse is also possible. Today the two flags change together under `_partialLock`, but only by convention.
- **Importance:** 2 — the flag and the status are set in one place today, so this is a drift risk rather than a bug.
- **Action:** fix
- **Solutions:**
  - **F3.1** Replace `_resultComplete` with `self.resultObj is not None and self.resultObj.isComplete()`, wrapped in a small property.

### F4. Cache reset list is written twice in `CameraTaskResult`

- **Where:** acq4/devices/Camera/Camera.py:915–935 (`__init__`) and `_clearCaches`
- **Scope:** in-diff
- **Problem:** `__init__` assigns `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` to their empty values, and the new `_clearCaches` assigns exactly the same four fields. If a derived cache is added (for example a cached time axis), it has to be added to both places, and forgetting `_clearCaches` leaves a stale value across partial updates.
- **Importance:** 1 — a short list, two places, and the cost of drift is small.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Have `__init__` call `self._clearCaches()` instead of the four assignments.

### F5. `validFrames` is recorded in `info()` beside `settlement()['frames']`

- **Where:** acq4/devices/Camera/Camera.py:966–977 (`info()`), `_setSettled("frames", ...)` at the end of `_updatePartial` and `_finish`
- **Scope:** in-diff
- **Problem:** The count of valid frames is kept as `len(self._frames)` in `info()['validFrames']` and again as `settlement()['frames']`. They match only because every mutation of `_frames` is followed by a manual `_setSettled("frames", len(self._frames))` call. The code does this in `_updatePartial`, `_finish` and `__init__`. A new path that edits `_frames` without the call lets the two disagree, and the dock reads one while analysis code reads the other.
- **Importance:** 1 — three call sites, all adjacent to the mutation; no drift yet.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Route every change to `_frames` through one helper that sets the frames and updates settlement together.
