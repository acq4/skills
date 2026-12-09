# Duplication review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

Line numbers refer to the head version of the file.

### F1. The "precise timing" rule is written twice, and `_preciseTimingApplies` is documented as the single source but is not used by `frameTimes()`

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 1056–1060 (inline condition in `_computeFrameTimes`), 1063 (`elif len(onTimes) > 0`), 823 (`settleSpecs`), 841 (`_settledFrameCount`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies()` says it is "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". It re-derives the rule `(triggerMode != "Normal" or triggerProtocol) and "exposure" in bufferedChannels`. `_computeFrameTimes` still holds its own inline copy of that rule (`triggerMode == "Normal" and not triggerProtocol` selects the "pass" branch), and has the extra condition `len(onTimes) > 0`. The two are separate expressions that must agree, and nothing links them. If someone changes the trigger conditions in `frameTimes()` (a new trigger mode, or a different rule for when the exposure row is used), `settleSpecs()` and `_settledFrameCount()` keep the old rule. The result is that frames are counted as settled while their times can still change, or are held back for the whole run. That breaks the "settled means final" guarantee for camera frames, and the failure only shows on triggered hardware, which the PR says was not verified. The docstring also states a coupling that does not exist in code. The `len(onTimes) > 0` branch is a third condition that `_preciseTimingApplies` omits, so for a triggered run with no pulses yet the two already differ.
- **Importance:** 4 — it guards the settledness invariant the PR is built on, and the copies can drift unnoticed.
- **Action:** fix
- **Solutions:**
  - **F1.1** Make `_computeFrameTimes` call `self._task._preciseTimingApplies()` (or a shared helper on the task) in place of its inline `triggerMode`/`triggerProtocol` test, so one definition drives both the timing computation and the settle logic.
  - **F1.2** If the result class should not reach into the task, compute a single boolean once from `camCmd` and `bufferedChannels` and pass it to the result at construction.

### F2. Exposure edge detection is reimplemented in `_ExposureEdges`, and its docstring claims it matches `frameTimes()` when the off-edge rule differs

- **Where:** acq4/devices/Camera/Camera.py:865–905 (`_ExposureEdges`, notably 894–895), 1036–1050 (`_computeFrameTimes` edge extraction)
- **Scope:** in-diff
- **Problem:** The docstring says `_ExposureEdges` "Uses CameraTaskResult.frameTimes()' edge rule". `frameTimes()` finds on-edges with `exd > 0.5`, off-edges with `exd < 0.5` (every sample that is not a rising edge), and handles the `triggerProtocol and ex[0] > 0.5` first-sample case. `_ExposureEdges` re-implements this with `exd < -0.5` for off-edges, so the two copies already disagree on what an off-edge is. The `exd < 0.5` form is probably a latent bug in the original (it is true for nearly every sample), but the copy silently fixed it, and now "complete pulse" in the settle logic and the pulse list used for the final times are computed by different rules. The `int32` cast and the sample-0 rule are also copied by hand. If the true edge definition is changed (say, for a camera with a different exposure signal polarity), only one copy gets the change. Either the settle count is then wrong relative to the times (frames published as settled that later get different times, which `getResult()` is meant to reject loudly), or the final times are computed on a different pulse set from the one the settle count was based on.
- **Importance:** 3 — the drift already exists and the guarantee depends on the two agreeing, but the visible effect depends on exposure-signal details.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` obtain `onTimes` from `_ExposureEdges` (run over the whole settled array), so there is one edge detector. This forces a decision on the `< 0.5` versus `< -0.5` off-edge rule in one place.
  - **F2.2** Extract a small module-level function `exposureEdges(ex, startsHigh)` used by both, with a test that checks both consumers against the same exposure trace.
  - **F2.3** At minimum, correct the docstring to say where the rule differs, and add a test comparing `_ExposureEdges.completePulses()` with the pulse count `frameTimes()` derives from the same data.

### F3. The "fixed frame count means no partial frames" fact is encoded in two unconnected ways

- **Where:** acq4/devices/Camera/Camera.py:810–812 (`getattr(self._future, "peekAtResult", None)`), 821–822 (`settleSpecs`: `fixedFrameCount is not None` gives `SettleSpec(math.inf, ...)`)
- **Scope:** in-diff
- **Problem:** `settleSpecs()` tells the TaskRunner that frames will not update during a fixed-count run because it checks `self.fixedFrameCount`. `partialResult()` produces no frames in that case only because the fixed-count future happens not to have a `peekAtResult` method (duck typing, confirmed by the test fake "no peekAtResult(), frames only at the end"). The same fact is in two places and nothing ties them together. If a driver future for fixed-count acquisition gains `peekAtResult` (the mock camera already uses it on its own future), `partialResult()` starts delivering frames while `settleSpecs()` still reports an infinite delay and the red `!` report says the frames will not update. The reverse also holds: a non-fixed future that lacks `peekAtResult` would get a `SettleSpec(0.0, ...)` yet never publish anything.
- **Importance:** 2 — the mismatch needs a future change to show up, and it affects the report and not the data.
- **Action:** fix
- **Solutions:**
  - **F3.1** In `partialResult()`, branch on `self.fixedFrameCount is not None` (the same test `settleSpecs` uses) instead of probing the future for an attribute.

### F4. The settled-frame count is stored beside `len(self._frames)` and updated by hand in three places, with `validFrames` as a third copy

- **Where:** acq4/devices/Camera/Camera.py:924, 945, 960 (`_setSettled("frames", len(...))`), 976 (`"validFrames": len(frames)`)
- **Scope:** in-diff
- **Problem:** For a camera result, "frames settled" is by construction `len(self._frames)`, because `_frames` is replaced only with settled frames. The settlement counter is kept as a separate stored value and re-set beside each mutation of `_frames` (constructor, `_updatePartial`, `_finish`), and `info()` publishes the length again as `validFrames`. `_updatePartial` assigns `_frames` under a `changed` flag and calls `_setSettled` inside the same branch, so today they agree. A new mutation point that skips the `_setSettled` call, or an early return like the `tryLock` skip, would leave `settlement()['frames']` stale against `frames()`. A stale count would be read by docks and by the "settled values match final data" check. The `_clearCaches` method has the same shape: it repeats the four cache assignments from `__init__` (lines 915–921 versus 927–931), so a new cache field has to be added in two places.
- **Importance:** 2 — the copies agree now, and one setter funnel would remove the hand-sync.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Route every change to `_frames` through one method that assigns the list and calls `_setSettled`, and have `__init__` call `_clearCaches()` instead of listing the fields again.
  - **F4.2** Derive `validFrames` from `settlement()['frames']` (or the reverse) so there is one source.
