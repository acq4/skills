# Duplication review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

### F1. Exposure-edge detection is a second copy of frameTimes()' rule, and the copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:865–905 (`_ExposureEdges`), 1036–1049 (`CameraTaskResult._computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements how `frameTimes()` finds exposure pulses: the int32 cast, the `> 0.5` rising-edge test, the `+1` index offset, and the "sample 0 counts as an on-edge when `triggerProtocol` and `ex[0] > 0.5`" special case. Its docstring says it "Uses CameraTaskResult.frameTimes()' edge rule". The two have already drifted. `_ExposureEdges` treats a falling edge as `exd < -0.5`, but `frameTimes()` uses `np.argwhere(exd < 0.5)` (line 1048), which matches every sample that does not rise, flat ones included. So the docstring's claim is false, and the rule that decides when a frame counts as settled is not the rule that produces the frame's final time and its `txLen`/`expLen` statistics. Neither copy points to the other. A later fix to either one (for example correcting line 1048, or changing the triggerProtocol first-edge handling) silently changes the meaning of "settled frame" without touching the other copy. The settled-equals-final guarantee for cameras relies on these two staying in step.
- **Importance:** 4 — one rule kept in two places that must agree for "settled means final", and they already differ.
- **Action:** fix
- **Solutions:**
  - **F1.1** Have `_computeFrameTimes()` get its on/off edge indices from one shared helper (for example a module-level `_exposureEdgeIndices(ex, startsHigh)` that `_ExposureEdges.update` also calls on each new slice), so there is one edge rule. Decide on purpose whether the off-edge test is `< -0.5` or the existing `< 0.5`.
  - **F1.2** At minimum, correct the `_ExposureEdges` docstring to state the off-edge difference, and add a test that compares `_ExposureEdges` on-edges with the `onTimes` from `frameTimes()` on the same trace.

### F2. The "precise timing applies" condition is written twice: in `_preciseTimingApplies()` and inside `frameTimes()`

- **Where:** acq4/devices/Camera/Camera.py:831–837, 1028–1031, 1057–1065
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies()` says it is "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". It re-derives that from `triggerMode != "Normal" or triggerProtocol` plus `"exposure" in self.bufferedChannels`. `frameTimes()` makes the same decision on its own, using the negated form at 1057–1059 and checking `daqResult.hasColumn("Channel", "exposure")` instead of `bufferedChannels`. The checks are not identical: `frameTimes()` also needs `len(onTimes) > 0`, and it uses the result's columns rather than the task's buffered channel list. If either changes (a new trigger mode, a different source for the exposure channel), frames may be published as settled under camera timestamps while the final result rewrites their times from exposure pulses, or the reverse. Both the `settleSpecs()` report and `_settledFrameCount` depend on this copy.
- **Importance:** 3 — two copies of one decision that must agree, with no shared source.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes()` call `self._task._preciseTimingApplies()` (or a shared `_isTriggered(camCmd)` helper) in place of its inline `triggerMode`/`triggerProtocol` test, so the trigger rule lives in one place.

### F3. Task-level `_resultComplete` repeats the result's own `isComplete()` flag

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 775–785, 799–805
- **Scope:** in-diff
- **Problem:** `CameraTask._resultComplete` is set to True right after `result._finish(...)` or construction with `complete=True`, and either of those already sets `SettlementMixin._complete` on `self.resultObj`. These are two flags for one fact, kept in step by hand inside `getResult()`. Today they are always set together under `_partialLock`. A future path that completes the result some other way, or replaces `resultObj`, would have to remember both flags. `partialResult()` reads the task flag without the lock.
- **Importance:** 2 — minor; easy to drop one flag.
- **Action:** fix
- **Solutions:**
  - **F3.1** Replace `self._resultComplete` with a small property such as `self.resultObj is not None and self.resultObj.isComplete()`.

### F4. `_clearCaches()` repeats the cache initialisation in `__init__`

- **Where:** acq4/devices/Camera/Camera.py:918–921, 927–931
- **Scope:** in-diff
- **Problem:** `__init__` sets `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` one by one, and `_clearCaches()` resets the same four fields. A cache added later in one place but not the other would survive a partial update and serve stale data.
- **Importance:** 2 — easy, obvious fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Have `__init__` call `self._clearCaches()` in place of the four assignments.
