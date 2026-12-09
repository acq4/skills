# Duplication review: acq4/devices/Camera/Camera.py (175c16bf..8fe76c61)

### F1. Exposure-edge rule written twice: `_ExposureEdges` re-derives what `frameTimes()` computes, and the copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:865–906 (`_ExposureEdges`, `update`, `completePulses`), acq4/devices/Camera/Camera.py:1036–1049 (`_computeFrameTimes` edge extraction)
- **Scope:** in-diff
- **Problem:** The partial path decides how many frames are settled by counting exposure pulses with its own incremental edge detector. The final frame times come from a separate whole-record detector in `_computeFrameTimes`. The settled-frame count is only correct while both copies find the same on-edges: same threshold (`> 0.5` on int32 diffs), same `+1` index offset, and the same "sample 0 counts as an on-edge when `triggerProtocol` is set and `ex[0] > 0.5`" rule. The `_ExposureEdges` docstring says it "Uses CameraTaskResult.frameTimes()' edge rule". For off-edges that is already false. `_ExposureEdges` treats an off-edge as `exd < -0.5`, but `_computeFrameTimes` uses `exd < 0.5` (line 1048), which counts every flat sample as an "off" time. The final times do not use off-times today (`txLen`/`expLen` are computed but never used), so nothing breaks yet. But the docstring now claims an equivalence that does not hold, and any later change to either detector (debouncing, a threshold change, a different first-sample rule) quietly makes partial results publish frames as settled before their final times are known, or hold them back. Nothing ties the two together except that docstring.
- **Importance:** 4: a rule that must agree in two places, already out of step in one part, and backing the "settled means final" guarantee.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move edge detection into one helper (for example, a function that returns on/off sample indices for an exposure row and a `startsHigh` flag). Have `_ExposureEdges.update` run it on its slice, and have `_computeFrameTimes` turn its indices into `timeVals` lookups. Then the two cannot drift.
  - **F1.2** At minimum, fix the docstring so it describes the off-edge rule each copy really uses. Add a test that runs `_ExposureEdges` chunk by chunk over a recorded exposure trace and checks that `completePulses()` matches `len(onTimes)` from `frameTimes()` on the same trace.

### F2. "Precise timing applies" condition duplicated between `_preciseTimingApplies` and `_computeFrameTimes`

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), acq4/devices/Camera/Camera.py:1030–1031 and 1057–1059 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` says it is "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". It does this by restating the condition `frameTimes()` uses: trigger mode is not `"Normal"` or `triggerProtocol` is set, and an exposure channel exists. The copies already test different things for the exposure part. One checks `"exposure" in self.bufferedChannels`, the other checks `daqResult.hasColumn("Channel", "exposure")`. `frameTimes()` also requires `len(onTimes) > 0`. If the trigger condition in `frameTimes()` changes, or an exposure column exists without being buffered (or the reverse), `settleSpecs()` and `_settledFrameCount` will hold frames back for exposure data that is never used, or release frames whose times `frameTimes()` will later rewrite. The `triggerProtocol` lookup alone is now spread across four spots (lines 835, 847, 1045, 1059).
- **Importance:** 3: two copies of one predicate that must agree, already worded differently.
- **Action:** fix
- **Solutions:**
  - **F2.1** Keep the trigger predicate in one place, as a `CameraTask` method or property (for example, `_isTriggered()`). Have `_computeFrameTimes` call it through `self._task` instead of re-reading `camCmd`.

### F3. Completion stored twice: `CameraTask._resultComplete` beside `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 783–785, 799–805 (task flag); acq4/devices/Camera/Camera.py:923–925, 961 (`_setComplete` on the result)
- **Scope:** in-diff
- **Problem:** The task keeps its own `_resultComplete` boolean. The result object it guards already carries the same fact through `SettlementMixin.isComplete()`. Every place that completes the result has to set both: `getResult()` builds a complete `CameraTaskResult` or calls `_finish()`, then separately sets `_resultComplete = True`. A future path that completes or replaces `resultObj` without updating the flag would leave `partialResult()` mutating a finished result, or `getResult()` redoing the final computation.
- **Importance:** 2: today both are set together, under one lock, in one place, but it is a hand-synchronised duplicate with an obvious single source.
- **Action:** fix
- **Solutions:**
  - **F3.1** Drop `_resultComplete` and test `self.resultObj is not None and self.resultObj.isComplete()`. Wrap that in a small property if it reads better.

### F4. Cache reset listed in both `__init__` and `_clearCaches`

- **Where:** acq4/devices/Camera/Camera.py:918–921, 927–931
- **Scope:** in-diff
- **Problem:** `__init__` sets `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` line by line, and `_clearCaches` repeats those same four assignments. If someone adds a cached field to one and not the other, it is either never reset on a partial update (so stale arrays or times get served) or never initialised.
- **Importance:** 2: small, with an easy and obvious fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Have `__init__` call `self._clearCaches()` in place of the four assignments.
