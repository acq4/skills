# Duplication review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

### F1. `_ExposureEdges` copies the exposure edge rule from `frameTimes()`, and the two copies already disagree on off-edges

- **Where:** acq4/devices/Camera/Camera.py:865–906 (`_ExposureEdges`, off rule at 895), 1037–1049 (`_computeFrameTimes` edge detection, off rule at 1048)
- **Scope:** in-diff
- **Problem:** The settling gate re-implements the pulse detection that `_computeFrameTimes()` uses to assign frame times. Its docstring says it "Uses CameraTaskResult.frameTimes()' edge rule", but the copies have already drifted. `_ExposureEdges` counts an off-edge where `exd < -0.5`; `_computeFrameTimes` uses `exd < 0.5`, which matches every sample that is not a rising edge. The on-edge rule (`exd > 0.5`) and the start-high rule for `triggerProtocol` are copied too. The settled-frame count is only correct if it describes the same pulses that `frameTimes()` reads, and nothing ties the two together. A change to either copy, such as fixing the `< 0.5` typo or changing how the first pulse is handled, quietly breaks "settled means final" for camera frames, and no test catches it unless one compares them directly. The docstring's claim is also false right now.
- **Importance:** 4: two copies of the rule must agree for the settled-equals-final guarantee to hold, they already disagree, and the docstring says they match.
- **Action:** fix
- **Solutions:**
  - **F1.1** Pull the on/off edge rule (diff threshold plus the start-high rule) into one module-level helper. `_computeFrameTimes` and `_ExposureEdges.update` both call it, so a change happens in one place. Decide on purpose whether the off rule is `< -0.5` or `< 0.5`, and pin it with a test.
  - **F1.2** If keeping them separate, at minimum correct the docstring and add a test that runs both on the same exposure trace and asserts they report the same pulses.

### F2. `_preciseTimingApplies()` restates the trigger condition that `_computeFrameTimes()` uses to decide whether times are precise

- **Where:** acq4/devices/Camera/Camera.py:831–837, 1057–1063 (also 663–670 in `configure`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` is documented as "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel", but it re-derives that from `triggerMode != "Normal" or triggerProtocol` plus `"exposure" in bufferedChannels`. `_computeFrameTimes` makes the same decision from its own inverted copy of the condition, plus `daqResult.hasColumn("exposure")` and `len(onTimes) > 0`. If either copy changes (say, a new trigger mode, or a Normal-mode guess filling in the `pass` branch), partial results will either hold back frames that never needed the exposure data or release frames whose times later change, which `getResult()` then flags as a settlement mismatch.
- **Importance:** 3: a rule kept in two places that must agree, though it is small and both copies sit in the same file.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` call a shared trigger predicate (for example `self._task._isTriggered()`) instead of repeating the `triggerMode`/`triggerProtocol` expression, and build `_preciseTimingApplies` on the same predicate.

### F3. Completion is stored both as `CameraTask._resultComplete` and as `CameraTaskResult.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804; 925, 961 (`_setComplete`)
- **Scope:** in-diff
- **Problem:** The task keeps its own `_resultComplete` flag next to the result's `SettlementMixin` completion state. Both are set by hand in `getResult()` (the flag at 785, the result through `_finish`/the constructor). They agree today only because both writes happen together under `_partialLock`. A future path that completes or replaces `resultObj` without setting the flag (or the reverse) would let `partialResult()` keep calling `_updatePartial` on a finished result, or let `getResult()` redo its finish work.
- **Importance:** 2: the two writes sit side by side today, but removing the redundant flag is an easy, obvious change.
- **Action:** fix
- **Solutions:**
  - **F3.1** Drop `_resultComplete` and test `self.resultObj is not None and self.resultObj.isComplete()`.

### F4. `_clearCaches()` repeats the cache initialisation in `CameraTaskResult.__init__`

- **Where:** acq4/devices/Camera/Camera.py:917–921, 927–931
- **Scope:** in-diff
- **Problem:** `__init__` and `_clearCaches` set the same four cache fields (`_marr`, `_arr`, `_frameTimes`, `_frameTimesPrecise`). A cache field added later in only one place either is never reset when partial frames grow (stale `asArray`/`frameTimes`) or starts uninitialised.
- **Importance:** 2: an easy, obvious fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Call `self._clearCaches()` from `__init__` in place of the four assignments.
