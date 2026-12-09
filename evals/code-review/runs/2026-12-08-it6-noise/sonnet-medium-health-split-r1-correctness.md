# Correctness review: acq4/devices/Camera/Camera.py (mini-rig..claude/partial-task-results)

I traced the partial-result path for the camera and found no defect that makes the final result differ from the old `getResult()`. I checked these points:
- The `_ExposureEdges` index arithmetic across chunk boundaries, including `startsHigh`.
- The on-edge rule against the old `frameTimes()` rule.
- Frame identity in the `_isPrefixOf` check between partial and final frames.
- Lock use between `partialResult()`, `getResult()` and `_updatePartial()`.
- The fixed-count path. It uses `driverSupportedFixedFrameAcquisition`, which has no `peekAtResult`, so no frames are published early and this matches the `settleSpecs` entry of `inf`.

The off-edge rule differs from the old one (`< -0.5` in the new code, `< 0.5` in the old). The old `offTimes` only fed `txLen` and `expLen`, which are never used, so this has no effect on frame times.

### F1. Camera `frames` settle one pulse late and the declared lag ignores it

- **Where:** acq4/devices/Camera/Camera.py:841-850 (`settleSpecs`), 864-905 (`_ExposureEdges.completePulses`, `_settledFrameCount`)
- **Scope:** in-diff
- **Problem:** In precise-timing mode a frame's final time is `onTimes[k]`, which is known as soon as the on-edge is settled. The code also waits for the following off-edge, so every frame is held until its exposure pulse ends. The `SettleSpec` for `'frames'` copies the exposure channel's delay and does not include the pulse length. With long exposures, or a record that is one long pulse, the dock shows no frames until the end. The "expected lag" report in the TaskRunner is then too small.
- **Importance:** 2 — this only delays or hides updates and cannot make data wrong; it is conservative but harmless.
- **Action:** ignore
- **Solutions:**
  - **F1.1** Count on-edges instead of completed pulses, and keep the off-edge wait only if it is intentional (add a comment saying why).
  - **F1.2** Add the exposure pulse length to the `SettleSpec` delay if the off-edge wait is kept.

### F2. Per-partial cost of cache invalidation grows with record length

- **Where:** acq4/devices/Camera/Camera.py:`_updatePartial`, `_clearCaches`, `asArray`, `_computeFrameTimes`
- **Scope:** in-diff
- **Problem:** Every time the settled frame count grows, `_arr`, `_marr` and `_frameTimes` are dropped. A consumer that calls `asMetaArray()` on each partial re-concatenates every settled frame and recomputes frame times with a Python loop. At 20 Hz over a 10 s run with large frames (for example a few MB each at tens of fps), this is quadratic copying of hundreds of MB. The built-in camera dock only shows the newest frame, so the default path is not affected; the cost falls on custom consumers.
- **Importance:** 2 — it only matters for consumers that rebuild the whole array on each partial, which is not the shipped use.
- **Action:** ignore
- **Solutions:**
  - **F2.1** Document that `asMetaArray()` is expensive during a run and that `frames()[-1]` should be used for live display.
