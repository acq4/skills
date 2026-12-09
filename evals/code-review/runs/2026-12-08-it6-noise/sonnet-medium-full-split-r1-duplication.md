### F1. Exposure-edge rule is written twice (`_ExposureEdges` and `_computeFrameTimes`), and the two copies already disagree on off-edges

- **Where:** acq4/devices/Camera/Camera.py:865–905 (`_ExposureEdges.update`, `completePulses`), acq4/devices/Camera/Camera.py:1033–1048 (`_computeFrameTimes`: `exd > 0.5`, `exd < 0.5`, `triggerProtocol and ex[0] > 0.5`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements the pulse detection that `_computeFrameTimes` does. Its docstring says it "uses frameTimes()' edge rule", but the off-edge test differs. `_computeFrameTimes` takes off-edges as `exd < 0.5`, which also counts every flat sample. `_ExposureEdges` takes them as `exd < -0.5`, which counts only true falling edges. The settled-frame count comes from the new copy (`completePulses`), while the times come from the old one. Frames can therefore be declared settled against a pulse set different from the one that later fixes their times. Two things then follow: the "settled means final" guarantee rests on two code paths agreeing by hand, and any later change to the edge rule in one place silently breaks it in the other. The on-edge start rule (`startsHigh`) is also written twice.
- **Importance:** 4 — a safety property (settled values are final) depends on two hand-synced copies that already differ.
- **Action:** fix
- **Solutions:**
  - **F1.1** Have `_computeFrameTimes` use one shared edge-detection helper, either `_ExposureEdges` run over the whole row or a module function, so settlement and final times use the same rule. Then decide deliberately between `< 0.5` and `< -0.5` in that one place.
  - **F1.2** If the two rules are intentionally different, correct the `_ExposureEdges` docstring and add a test that feeds the same exposure row to both and checks that the settled count never exceeds the pulses `_computeFrameTimes` uses.

### F2. The "does precise timing apply" condition is duplicated

- **Where:** acq4/devices/Camera/Camera.py:834–840 (`_preciseTimingApplies`), acq4/devices/Camera/Camera.py:1040–1060 (`_computeFrameTimes`: `triggerMode == "Normal" and not triggerProtocol` branch, `expose is not None`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` states that it mirrors what `CameraTaskResult.frameTimes()` does, but `_computeFrameTimes` re-derives the same condition inline: the triggerMode/triggerProtocol test, plus the presence of an exposure channel. The method's docstring is the only link between them. If the rule in `frameTimes` changes, `settleSpecs` and `_settledFrameCount` keep holding frames back, or release them early, according to the old rule, with no error.
- **Importance:** 3 — the copies are small but must agree, and they are tied together only by a docstring.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` call `self._task._preciseTimingApplies()` for its branch, so there is one definition.

### F3. Count of valid frames is kept in `info()['validFrames']` as well as in `settlement()['frames']`

- **Where:** acq4/devices/Camera/Camera.py:966–976 (`info`), acq4/devices/Camera/Camera.py:917–950 (`_setSettled("frames", ...)` called at construction, `_updatePartial` and `_finish`)
- **Scope:** in-diff
- **Problem:** `info()` reports `validFrames` as `len(self._frames)`, and `settlement()['frames']` is a separately stored count, set at three call sites next to every assignment of `_frames`. Today they agree because each site updates both. A fourth place that assigns `_frames` could update one and not the other. The partial path also skips an update when `tryLock` fails, so the gap between the two could widen unnoticed.
- **Importance:** 2 — a minor fact kept twice; an easy fix.
- **Action:** fix
- **Solutions:**
  - **F3.1** Replace the three `_setSettled("frames", len(...))` sites with a single `_setFrames(frames)` helper that assigns `_frames`, clears the caches and settles the count together. `info()` can then read the settled count.

### F4. Prefix test and arrived-frame slicing repeat the same "settled frames are a prefix" idea

- **Where:** acq4/devices/Camera/Camera.py:792–815 (`partialResult`), acq4/devices/Camera/Camera.py:947–950 (`_isPrefixOf`)
- **Scope:** in-diff
- **Problem:** `partialResult` builds partial frames as `arrived[:n]`, and `getResult` later re-checks with `_isPrefixOf` that the final frames extend them. This is a deliberate guard rather than accidental repetition, but the invariant is stated once as construction and once as an identity check on frame objects. It will break if `peekAtResult` ever returns copies.
- **Importance:** 1 — a low-risk guard.
- **Action:** ignore
- **Solutions:**
  - **F4.1** No change needed.
