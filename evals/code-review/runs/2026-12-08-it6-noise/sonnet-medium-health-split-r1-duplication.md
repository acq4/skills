# Duplication review: acq4/devices/Camera/Camera.py (175c16bf..8fe76c61)

### F1. Exposure edge rule is written twice and the copies already disagree on off-edges

- **Where:** acq4/devices/Camera/Camera.py:_ExposureEdges.update (about 890-905), CameraTaskResult._computeFrameTimes (about 1030-1050)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements the edge detection in `_computeFrameTimes` so partials can settle frames incrementally, and its docstring says it uses the same rule. It does not. `_computeFrameTimes` finds off-edges with `exd < 0.5`, which counts every sample that is not a rising step, i.e. almost every sample. `_ExposureEdges` uses `exd < -0.5`, a real falling edge. The two also differ in how the first sample is handled (`startsHigh` against the inline `triggerProtocol and ex[0] > 0.5` test). The settled-frame count therefore comes from different pulse/edge logic than the final frame times. A frame can be released as settled based on `completePulses()` while the final computation sees different on/off times, which breaks the "settled means final" guarantee. Any future fix to one copy will silently diverge from the other.
- **Importance:** 4 — the guarantee that partial and final results agree depends on two rules that must match, and they already differ.
- **Action:** fix
- **Solutions:**
  - **F1.1** Make one edge-detection helper (on-edge indices, off-edge indices) used by both `_ExposureEdges` and `_computeFrameTimes`, so there is a single definition of an edge.
  - **F1.2** If the `< 0.5` off-edge rule is a pre-existing bug, decide it explicitly in one place and add a test that compares `_ExposureEdges` output to `_computeFrameTimes` on the same trace.

### F2. "Precise timing applies" condition is duplicated and not reused by the code it describes

- **Where:** Camera.py:CameraTask._preciseTimingApplies (about 827-833) and CameraTaskResult._computeFrameTimes (about 1055-1062)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` documents itself as "true if frameTimes() will take frame times from the exposure channel", but `frameTimes()` keeps its own inline copy of the trigger test (`triggerMode == "Normal" and not triggerProtocol`, written in negated form). The new copy also adds `"exposure" in self.bufferedChannels`, while the original checks `daqResult.hasColumn("Channel","exposure")` and `len(onTimes) > 0`. If either side changes (a new trigger mode, a different exposure channel rule), `settleSpecs()` and `_settledFrameCount` will describe a timing path that `frameTimes()` does not take. The result is frames held back forever, or frames released before their times are final.
- **Importance:** 3 — the two must agree for settlement to be right, but today they match in the common cases.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` call `self._task._preciseTimingApplies()` for the trigger part, so the rule exists once.

### F3. Frame count is kept in three places that must be updated together

- **Where:** Camera.py:CameraTaskResult.__init__, _updatePartial, _finish, info()
- **Scope:** in-diff
- **Problem:** The number of valid frames lives in `len(self._frames)`, in `settlement()['frames']` (via `_setSettled`), and in `info()['validFrames']`. `_updatePartial` and `_finish` each have to remember to call `_setSettled` after changing `_frames` (and `__init__` does it a third way). `info()` derives `validFrames` from `len(frames)` rather than from settlement. A new path that replaces `_frames` without calling `_setSettled` would leave settlement and `validFrames` disagreeing.
- **Importance:** 2 — the three update sites are all in one class and currently consistent.
- **Action:** ignore
- **Solutions:**
  - **F3.1** Route all frame replacement through one private setter that also records the settled count.

### F4. Cache invalidation list written twice

- **Where:** Camera.py:CameraTaskResult.__init__ (cache fields) and _clearCaches
- **Scope:** in-diff
- **Problem:** `__init__` sets `_marr`, `_arr`, `_frameTimes`, `_frameTimesPrecise` to their empty values, and `_clearCaches` repeats the same four assignments. Adding a cache field means touching both.
- **Importance:** 1 — trivial and local.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Call `_clearCaches()` from `__init__`.
