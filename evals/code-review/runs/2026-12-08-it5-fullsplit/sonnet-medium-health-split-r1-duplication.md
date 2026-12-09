# Duplication review: acq4/devices/Camera/Camera.py (175c16b..8fe76c6)

### F1. Exposure-edge rule is re-implemented in `_ExposureEdges` and has already drifted from `frameTimes()`

- **Where:** acq4/devices/Camera/Camera.py: `_ExposureEdges` (docstring, `update`, `completePulses`) vs `CameraTaskResult._computeFrameTimes` (the `exd > 0.5` / `exd < 0.5` / `ex[0] > 0.5` handling)
- **Scope:** in-diff
- **Problem:** The docstring says the class "uses frameTimes()' edge rule", but the two copies disagree. `_computeFrameTimes` takes off-edges as `exd < 0.5`, which also matches samples with zero change. `_ExposureEdges` uses `exd < -0.5`, a real falling edge. The copies also work differently. One is a one-shot scan over the whole row. The other is an incremental scan with carried state (`_last`, `_scanned`, `_lastOff`, and the start-high special case). The settle logic (`completePulses`) decides which frames count as having final times, and it rests on a different definition of an edge than the code that later computes those times. If the rules drift further (a threshold change, a new start-high rule), frames can be published as settled with times that the final computation then changes. That is the case the "settled means final" guarantee exists to prevent. A fix to one copy will not reach the other.
- **Importance:** 4 — two copies of a rule that must agree, and they already do not; the claim in the docstring is false as written.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the edge detection into one shared helper (for example an incremental scanner class). Have `_computeFrameTimes` call it over the full row, so the final times and the settle count use the same on/off-edge rule and the same start-high rule.
  - **F1.2** If the two must stay separate, add a test that runs both on the same exposure traces, including zero-change samples and a trace that starts high, and asserts that `completePulses()` matches the pulse count `frameTimes()` finds.

### F2. The "precise timing applies" condition is written twice, once inverted

- **Where:** acq4/devices/Camera/Camera.py: `CameraTask._preciseTimingApplies` vs the `triggerMode == "Normal" and not triggerProtocol` branch in `CameraTaskResult._computeFrameTimes`
- **Scope:** in-diff
- **Problem:** The docstring says the method is "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". That is a hand-kept mirror of the branch in `_computeFrameTimes`, which tests the negation and then falls to `elif len(onTimes) > 0`. `settleSpecs()` and `_settledFrameCount` rely on the mirror to decide whether frames wait for the exposure channel. If the branch in `frameTimes()` gains a case, such as another trigger mode, the settle logic will release frames early, or hold them forever, without any error.
- **Importance:** 3 — a rule written in two places that must agree, with a plausible way to drift. It currently matches, apart from the extra `len(onTimes) > 0` check in `frameTimes`.
- **Action:** fix
- **Solutions:**
  - **F2.1** Make `_computeFrameTimes` call `self._task._preciseTimingApplies()` (or share one module-level predicate) in place of its inline condition.

### F3. Completion and frame count are each stored twice and kept in step by hand

- **Where:** acq4/devices/Camera/Camera.py: `CameraTask._resultComplete` vs the result's `_setComplete()`/`isComplete()`; `CameraTaskResult._frames` vs `_setSettled("frames", ...)`; `info()["validFrames"]`
- **Scope:** in-diff
- **Problem:** `CameraTask._resultComplete` duplicates the completion state that the result already records through `SettlementMixin`. The settled count is a second copy of `len(self._frames)` and is updated at three sites (`__init__`, `_updatePartial`, `_finish`), plus a fourth value in `validFrames` in `info()`. `_updatePartial` also contains a branch where a changed DAQ result clears the caches but leaves the count alone, which only works because the count is derived from `_frames` at that point. If someone updates `_frames` without updating the count (or the reverse), `settlement()`, `frames()` and `info()` will disagree.
- **Importance:** 2 — the copies are consistent today and the update sites are few and local.
- **Action:** ignore
- **Solutions:**
  - **F3.1** Have `getResult()` and `partialResult()` read `self.resultObj.isComplete()` instead of keeping `_resultComplete`, and compute the settled count from `len(self._frames)` in one place.
