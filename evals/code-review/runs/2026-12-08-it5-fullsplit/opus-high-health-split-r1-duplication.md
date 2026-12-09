# Duplication review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Line numbers refer to the head version of `acq4/devices/Camera/Camera.py`.

### F1. `_ExposureEdges` re-implements `frameTimes()`' exposure-edge rule, and the two copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:865–903 (`_ExposureEdges`), 1036–1049 (`_computeFrameTimes` edge extraction); a third copy is in acq4/devices/Camera/tests/test_camera_partial_results.py:36–40
- **Scope:** in-diff
- **Problem:** Which frames count as settled depends on `_ExposureEdges` counting on-edges (`exd > 0.5`, index +1, plus "sample 0 is an on-edge if `triggerProtocol` and `ex[0] > 0.5`"). The precise frame times come from a separate copy of that rule in `_computeFrameTimes`. The settled-means-final promise for camera frames holds only while the two agree: frame *i* is settled because `_ExposureEdges` found its on-edge, and its time is `onTimes[i]` from the other copy. If someone changes the threshold, the first-edge rule or the index offset in `frameTimes()` and not in `_ExposureEdges`, a published "settled" frame gets a different time in the final result. Nothing catches that: `getResult()` checks camera frames only by identity (`_isPrefixOf`), not by their times. The copies have already drifted on off-edges. The `_ExposureEdges` docstring says it follows `frameTimes()`' rule, where an off-edge is a drop of more than 0.5 (`exd < -0.5`). `frameTimes()` actually uses `exd < 0.5` (line 1048), which counts every flat sample as an off-edge. Today the gap is harmless, because `frameTimes()` uses off-times only for the unused `txLen`/`expLen`. But it shows the copies are already out of step, and the docstring is false.
- **Importance:** 3 — two hand-synced copies of a rule behind a correctness promise, already drifted and with no check to catch it.
- **Action:** fix
- **Solutions:**
  - **F1.1** Make one edge detector, e.g. a function returning on/off indices for a slice plus carry-in state. Have `_computeFrameTimes` call it over the whole trace (or read `onEdges` from an `_ExposureEdges` fed the complete row). Then settled counts and frame times come from one rule.
  - **F1.2** At least correct the docstring's off-edge claim, and add a test asserting that `_ExposureEdges` on-edges equal the `frameTimes()` `onTimes` indices for the same trace (with and without `triggerProtocol`).

### F2. `_preciseTimingApplies()` restates `frameTimes()`' decision on whether to use exposure timing

- **Where:** acq4/devices/Camera/Camera.py:831–837, 1030–1031 and 1057–1065; trigger default also at 651–652
- **Scope:** in-diff
- **Problem:** The docstring of `_preciseTimingApplies` says it is "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". But it re-derives that answer instead of sharing it:
  - It repeats the predicate `triggerMode != "Normal" or triggerProtocol`, including the `"Normal"` default.
  - It checks `"exposure" in self.bufferedChannels` where `frameTimes()` checks `daqResult.hasColumn("Channel", "exposure")`.
  - It ignores `frameTimes()`' extra `len(onTimes) > 0` condition.
  
  `_settledFrameCount` and `settleSpecs` both branch on this copy. Suppose `frameTimes()` starts correcting Normal-mode times from the exposure trace (the `pass` branch at 1060–1063 invites this). `_settledFrameCount` would then still treat every arrived frame as settled while its time is not yet final, and `settleSpecs` would still report 0 lag.
- **Importance:** 3 — a rule that must agree in two places, where drift silently breaks settled-means-final.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` decide its triggered branch by calling `self._task._preciseTimingApplies()` (or a shared helper over `camCmd`), so one predicate governs both timing and settlement.

### F3. `CameraTask._resultComplete` duplicates `CameraTaskResult.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 775–785, 799, 804; `_setComplete` at 925, 961
- **Scope:** in-diff
- **Problem:** The task keeps its own completion flag next to the result's `SettlementMixin._complete`. They are set in separate steps: `result._finish()` or the constructor marks the result complete, then `getResult()` sets `self._resultComplete = True`. Every reader of either flag relies on getResult keeping them in step by hand. If a later edit completes the result on another path (or a failure lands between the two assignments), `partialResult()` and `getResult()` act on one flag while consumers read the other.
- **Importance:** 2 — two flags for one fact; the fix is easy.
- **Action:** fix
- **Solutions:**
  - **F3.1** Drop `_resultComplete`. Test `self.resultObj is not None and self.resultObj.isComplete()` instead, perhaps behind a small `_isComplete()` helper on the task.

### F4. Cache reset and the frames/settlement update are written out several times in `CameraTaskResult`

- **Where:** acq4/devices/Camera/Camera.py:917–925 (`__init__`), 927–931 (`_clearCaches`), 933–947 (`_updatePartial`), 954–961 (`_finish`); getResult's two construction paths at 779–783
- **Scope:** in-diff
- **Problem:**
  - `__init__` assigns `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` itself instead of calling `_clearCaches()`. If a cache is added in one place and missed in the other, a stale cached value survives a partial update.
  - "Complete with these frames" is written twice: `__init__(complete=True)` repeats `_finish()`'s `_setSettled` + `_setComplete`. So `getResult()` has two completion paths, a new complete object or `_finish()` on the partial, that must produce identical state.
  - The settled count `settlement()['frames']` is a stored copy of `len(self._frames)` that every mutating path must remember to refresh.
- **Importance:** 2 — small, local copies with an obvious consolidation.
- **Action:** fix
- **Solutions:**
  - **F4.1** Call `self._clearCaches()` from `__init__`.
  - **F4.2** Always construct with `complete=False` and finish through `_finish()`, removing the `complete` parameter's duplicate completion path.

### F5. "Fixed-count frames arrive only at the end" is encoded twice, by different tests

- **Where:** acq4/devices/Camera/Camera.py:809–811 (`getattr(self._future, "peekAtResult", None)`), 821–822 (`settleSpecs` on `fixedFrameCount is not None`)
- **Scope:** in-diff
- **Problem:** `partialResult()` decides whether frames can be peeked by duck-typing the future. `settleSpecs()` decides it from `fixedFrameCount`. If the fixed-count future gains `peekAtResult`, or a free-running future loses it, the reported settle spec (`inf` vs. finite) and the actual partial behavior disagree. TaskRunner's `!` report would then misstate which components update.
- **Importance:** 2 — two encodings of one fact; low current risk.
- **Action:** fix
- **Solutions:**
  - **F5.1** Base both on the same condition, e.g. `self.fixedFrameCount is None` in `partialResult()` (or a `_framesPeekable()` helper used by both).
