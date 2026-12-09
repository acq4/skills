# Duplication review: acq4/devices/Camera/Camera.py (mini-rig..claude/partial-task-results)

### F1. Exposure-edge detection is written twice (`_ExposureEdges` and `CameraTaskResult._computeFrameTimes`) and the two must agree

- **Where:** acq4/devices/Camera/Camera.py:865-905 (`_ExposureEdges.update`, `completePulses`), acq4/devices/Camera/Camera.py:1030-1052 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements the on-edge/off-edge rule, the `startsHigh` first-sample rule and the int32 cast from `_computeFrameTimes`, and its docstring says it follows that rule. The copies have already drifted: `_computeFrameTimes` finds off-edges with `exd < 0.5` (every non-rising sample, so almost every sample), while `_ExposureEdges` uses `exd < -0.5`. The incremental copy decides how many frames count as settled. If the two disagree on which pulses exist, a frame can be called settled and then get a different time in the final `frameTimes()`. The partial result would then differ from the final one, which the change promises never happens. Any later change to the edge rule in one place will break this silently.
- **Importance:** 4 — a rule that must agree is kept in two places and already differs.
- **Action:** fix
- **Solutions:**
  - **F1.1** Pull edge detection into one helper that both `_computeFrameTimes` and `_ExposureEdges` call, and decide explicitly whether the off-edge test is `< 0.5` or `< -0.5`.
  - **F1.2** Add a test that runs both on the same recorded exposure rows, chunked and whole, and asserts the same pulse count and times.

### F2. The "precise timing applies" condition is restated in `_preciseTimingApplies` and `_computeFrameTimes`

- **Where:** acq4/devices/Camera/Camera.py:824-830, acq4/devices/Camera/Camera.py:1054-1058 (also the `startsHigh` / `triggerProtocol` read at 846)
- **Scope:** in-diff
- **Problem:** The trigger-mode and trigger-protocol test appears in `_preciseTimingApplies` (used by `settleSpecs` and `_settledFrameCount`) and again, inverted, in `_computeFrameTimes`. `_computeFrameTimes` also has an `if triggerMode == Normal and not triggerProtocol: pass` branch. The docstring says the two agree, but nothing enforces it. If they drift, frames are held back or released against the wrong rule, and `settleSpecs` reports the wrong lag.
- **Importance:** 3 — a short condition, but it is a rule that must agree, and nothing enforces that.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` call `self._task._preciseTimingApplies()` for the triggered check, keeping the "exposure channel present" check local.

### F3. Frame settlement is recorded in three places in `CameraTaskResult`

- **Where:** acq4/devices/Camera/Camera.py:922-926, 943-955, 959-967 (`_setSettled("frames", ...)` in `__init__`, `_updatePartial` and `_finish`), plus `validFrames` in `info()` at 976
- **Scope:** in-diff
- **Problem:** The settled frame count is kept as `settlement()['frames']`, as `len(self._frames)`, and as `info()['validFrames']`. `_updatePartial` and `_finish` each set the frames, daqResult, cache clearing and settled count by hand. A new code path that changes `_frames` and forgets `_setSettled` or `_clearCaches` leaves them out of step.
- **Importance:** 2 — small and contained, and `_clearCaches` already groups part of it.
- **Action:** ignore
- **Solutions:**
  - **F3.1** Have `_setSettled` be the only writer: a single `_setFrames(frames, daqResult)` that assigns, clears caches and sets the count, used by `__init__`, `_updatePartial` and `_finish`.

### F4. Cache fields are initialised twice

- **Where:** acq4/devices/Camera/Camera.py:917-920 (`__init__`) and 930-934 (`_clearCaches`)
- **Scope:** in-diff
- **Problem:** `__init__` assigns `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` by hand, and `_clearCaches` repeats the same four. A cache field added to one and not the other leaves stale data.
- **Importance:** 1 — four lines, and `__init__` could call `_clearCaches`.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Call `self._clearCaches()` from `__init__`.
