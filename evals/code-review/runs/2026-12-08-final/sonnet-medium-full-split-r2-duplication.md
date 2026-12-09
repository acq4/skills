# Duplication review: acq4/devices/Camera/Camera.py (175c16b..8fe76c6)

### F1. Exposure-edge detection is written twice (frameTimes and _ExposureEdges), and the copies already disagree on the off-edge rule

- **Where:** acq4/devices/Camera/Camera.py:866-905 (`_ExposureEdges`), :1030-1050 (`CameraTaskResult._computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` docstring says it "uses frameTimes()' edge rule", but it re-implements it. Drift already exists. The off-edge test in `_ExposureEdges.update` is `exd < -0.5`. In `_computeFrameTimes` it is `exd < 0.5`, which also matches every flat sample. The final code therefore gets many more "off times" than the partial counter sees. The `startsHigh` handling and the int32 diff are also written twice. Partial gating (`completePulses`) decides which frames count as settled. If the final computation's notion of an exposure pulse differs, the settled-frame count can disagree with the times computed at the end. That is the "settled means final" guarantee the change claims.
- **Importance:** 4: a rule that must agree is already inconsistent, and the guarantee depends on it.
- **Action:** fix
- **Solutions:**
  - **F1.1** Have `_computeFrameTimes` obtain on/off edge indices from one shared helper (for example a function over the int32 exposure samples plus `startsHigh`), used by both it and `_ExposureEdges`. Settle the `< 0.5` versus `< -0.5` question once.
  - **F1.2** If the two are deliberately different (settled pulses versus all off-edges), fix the docstring and name the difference in the code.

### F2. "Precise timing applies" condition is kept in two places

- **Where:** acq4/devices/Camera/Camera.py:830-837 (`_preciseTimingApplies`), :1052-1060 (the `triggerMode == "Normal" and not triggerProtocol` check in `_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` is documented as "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel", but it is a hand-copied negation of the condition inside `frameTimes` (`triggerMode`, `triggerProtocol`, and an exposure channel present). `settleSpecs` and `_settledFrameCount` rely on it to decide when frames settle. If `frameTimes` changes, for example another trigger mode or a different exposure-channel requirement, frames could be marked settled before their times are final, or held back forever, with no failure. Also, `frameTimes` checks `"exposure"` in the DAQ result, while this helper checks `bufferedChannels`.
- **Importance:** 3: two places must agree, and the failure is silent.
- **Action:** fix
- **Solutions:**
  - **F2.1** Make `_computeFrameTimes` call a single predicate (on the task, or a module-level function of `camCmd`) that `_preciseTimingApplies` also uses.

### F3. Per-result state reset is spelled out twice

- **Where:** acq4/devices/Camera/Camera.py:917-922 (`__init__`), :924-928 (`_clearCaches`)
- **Scope:** in-diff
- **Problem:** `__init__` sets `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` by hand, and `_clearCaches` repeats the same four assignments. A new cached field has to be added to both.
- **Importance:** 1: small and local.
- **Action:** ignore
- **Solutions:**
  - **F3.1** Call `self._clearCaches()` from `__init__`.

### F4. Frame count kept as a stored settlement value beside the frame list

- **Where:** acq4/devices/Camera/Camera.py:919-923, :935-945, :953-960 (`_setSettled("frames", ...)` calls); `info()` `validFrames`
- **Scope:** in-diff
- **Problem:** `settlement()['frames']` and `info()['validFrames']` are both copies of `len(self._frames)`. Each place that assigns `_frames` must also call `_setSettled`. `_updatePartial` and `_finish` do, but any later assignment will drift. `info()` correctly derives `validFrames` on demand.
- **Importance:** 1: currently kept in step in all paths.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Wrap "assign frames and settle" in one small method used by `_updatePartial` and `_finish`.
