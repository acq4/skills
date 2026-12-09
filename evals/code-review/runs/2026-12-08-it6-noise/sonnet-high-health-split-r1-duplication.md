# Duplication review: acq4/devices/Camera/Camera.py (base 175c16bf..head 8fe76c61)

Lens: duplication. Assumes the code works; looks for repeated logic, rules in more than one place that must agree, and facts kept twice.

### F1. Exposure edge-detection rule is written twice, and the copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:866–905 (`_ExposureEdges`), acq4/devices/Camera/Camera.py:1036–1049 (`CameraTaskResult._computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements, incrementally, the on-edge / off-edge rule that `_computeFrameTimes` applies in one pass: int32 cast, diff, `> 0.5` for on-edges, the `startsHigh` special case for sample 0 when `triggerProtocol` is set. Its docstring says it "uses CameraTaskResult.frameTimes()' edge rule", but the copies differ on off-edges. `_computeFrameTimes` uses `exd < 0.5` (line 1048, so any non-rising sample counts as "off"). `_ExposureEdges` uses `exd < -0.5`. The partial path counts a frame as settled once its pulse has an off-edge, using one rule. The final path computes `offTimes` and `txLen` with the other. When the two drift further, frames can be released as settled under rule A, then get different times under rule B at `getResult()` time. That breaks the "settled means final" contract the PR relies on. Nothing ties the two together, and the docstring already misstates the relationship.
- **Importance:** 4 — a rule that must agree between the live and final paths, and it has already diverged.
- **Action:** fix
- **Solutions:**
  - **F1.1** Extract the pulse-edge rule (thresholds, `startsHigh` handling) into one helper that both `_ExposureEdges.update` and `_computeFrameTimes` call. Decide explicitly whether the off-edge test is `< 0.5` or `< -0.5`.
  - **F1.2** Add a test that runs both paths over the same exposure traces and asserts they agree on on-edge and off-edge sample indices.
  - **F1.3** If the `< 0.5` in the legacy code is a bug, fix it there and keep one rule. Otherwise correct the `_ExposureEdges` docstring to say where it differs and why that is safe.

### F2. "Does precise timing apply" condition is written twice

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), acq4/devices/Camera/Camera.py:1057–1065 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` states the rule `triggerMode != "Normal" or triggerProtocol` and `"exposure" in bufferedChannels`. Its docstring promises it matches what `frameTimes()` does. `_computeFrameTimes` keeps its own inverted copy, `triggerMode == "Normal" and not triggerProtocol`, which also depends on whether the exposure column exists in the result (`expose is not None`), not on `bufferedChannels`. `settleSpecs()` and `_settledFrameCount` rely on the first copy to decide when frames may be released. If someone changes the trigger conditions in one place, such as adding a trigger mode, frames could be held back forever, or released before their times are final. The two checks also read different sources for "exposure is recorded" (`bufferedChannels` versus the result's columns).
- **Importance:** 3 — an easy-to-miss paired rule, but small and local.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` call `self._task._preciseTimingApplies()` (or share a module-level predicate on `camCmd`) instead of repeating the trigger-mode test.
  - **F2.2** Keep the single predicate beside `frameTimes` and have the task delegate to it.

### F3. Settled frame count and recorded `validFrames` are kept beside `len(self._frames)` by hand

- **Where:** acq4/devices/Camera/Camera.py:922–925, 946–947, 959–964 (`__init__`, `_updatePartial`, `_finish`), acq4/devices/Camera/Camera.py:976 (`info`)
- **Scope:** in-diff
- **Problem:** The settlement entry `"frames"` is a second copy of `len(self._frames)`. It is written separately in `__init__`, `_updatePartial` and `_finish` after each assignment to `_frames`. `info()['validFrames']` is a third copy, computed from `len(frames)`. Every future code path that changes `_frames` has to remember to call `_setSettled`. Missing one leaves `settlement()['frames']` out of step with `frames()`, which the PR describes as a loud-failure condition. The drift risk is modest because there are only three writers today.
- **Importance:** 2 — a fact kept twice with a small number of writers.
- **Action:** ignore
- **Solutions:**
  - **F3.1** Route all `_frames` assignments through one `_setFrames(frames)` method that also calls `_setSettled`, if more writers appear.
