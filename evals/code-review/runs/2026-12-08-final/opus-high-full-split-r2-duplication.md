# Duplication review: acq4/devices/Camera/Camera.py

Change: mini-rig 175c16bf..claude/partial-task-results 8fe76c61. Lens: duplication. Line numbers refer to the head commit.

### F1. Exposure-edge detection is written twice, and the two copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:865–903 (`_ExposureEdges`), acq4/devices/Camera/Camera.py:1036–1049 (`CameraTaskResult._computeFrameTimes`); a third copy is in acq4/devices/Camera/tests/test_camera_partial_results.py:36–40
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements, incrementally, the edge rule that `_computeFrameTimes` uses to turn the exposure trace into frame times: an int32 cast, a rising edge when the difference is > 0.5, and the `triggerProtocol`/`ex[0] > 0.5` rule for sample 0. Its docstring says it "uses CameraTaskResult.frameTimes()' edge rule". The copies already drift on off-edges. `_ExposureEdges` counts an off-edge where the difference is `< -0.5`, while `_computeFrameTimes` uses `exd < 0.5`, which matches every sample that is not rising. So the docstring's claim of a shared rule is false today. In `_computeFrameTimes` the off-edges only feed `txLen`/`expLen`, which nothing reads, so this gap changes no output yet. But the PR's "settled means final" guarantee for camera frames depends on the two on-edge rules matching exactly. The number of frames a partial calls settled comes from `_ExposureEdges.completePulses()`, and their final times come from `_computeFrameTimes`. Suppose someone changes the threshold, the int cast, or the sample-0 rule in one place only, for example to handle an analog exposure line. Then partials will either call frames settled whose times later change, or hold back frames that are already final, and nothing will flag it. The test helper is a third hand-written copy that follows `_ExposureEdges` (`< -0.5`), so the tests check the new copy against itself and not against `frameTimes`.
- **Importance:** 4: two copies of a rule that must agree for the PR's core guarantee, already drifted, with a false comment saying they agree.
- **Action:** fix
- **Solutions:**
  - **F1.1** Pull the per-sample edge classification (int cast, rising/falling thresholds, sample-0 rule) into one module-level helper. Have both `_computeFrameTimes` and `_ExposureEdges.update` call it, and have the test compare against `frameTimes()` output instead of its own copy.
  - **F1.2** At minimum, fix the `_ExposureEdges` docstring so it states its own off-edge rule. Add a test that checks `completePulses()`-settled frame times against the final `frameTimes()` on a trace whose samples sit at the threshold.

### F2. The "precise timing applies" condition is restated by hand instead of shared with frameTimes

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), acq4/devices/Camera/Camera.py:1030–1031 and 1057–1065 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` is documented as "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel", but it re-derives that decision rather than sharing it. It writes the trigger test as `triggerMode != "Normal" or triggerProtocol`. `_computeFrameTimes` writes the negation, `triggerMode == "Normal" and not triggerProtocol`. The two copies also test whether an exposure channel exists differently: `"exposure" in self.bufferedChannels` versus `daqResult.hasColumn("Channel", "exposure")`. Each `triggerProtocol` read also repeats the `.get("triggerProtocol", False)` default (lines 835, 847, 1045, 1059). If the frameTimes branch changes (a new trigger mode, or a condition added to the `pass` branch at 1057–1063 that infers times in Normal mode), `_settledFrameCount` and `settleSpecs` will go on using the old rule. Frames would then be published as settled from camera timestamps while the final result rewrites them from the exposure trace, or the TaskRunner `!` report would show the wrong lag.
- **Importance:** 3: a rule kept in two places that must agree; the copies match today, but nothing ties them together.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` branch on `self._task._preciseTimingApplies()` (or a shared `_triggeredTiming(camCmd)` helper) so the trigger decision is written once.

### F3. `CameraTask._resultComplete` duplicates `CameraTaskResult.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 783–785, 799, 804; acq4/devices/Camera/Camera.py:923–925, 954–961
- **Scope:** in-diff
- **Problem:** The task keeps its own completion flag next to the result object's settlement status (`SettlementMixin._complete`, read through `isComplete()`). `getResult` keeps them in step by hand: both the `_finish` path and the `CameraTaskResult(..., complete=True)` path mark the result complete, and the flag is then set on the next line under `_partialLock`. Today `_resultComplete` always equals `self.resultObj is not None and self.resultObj.isComplete()`. Suppose a later change completes or replaces `resultObj` somewhere else (an abort path, or a reset for a re-run) and does not update the flag. Then `partialResult` keeps rebuilding partials on a completed result, or `getResult` returns an incomplete one.
- **Importance:** 2: a flag beside a status; in step today and only a few lines apart, but it can be derived.
- **Action:** fix
- **Solutions:**
  - **F3.1** Replace `_resultComplete` with a small `_isResultComplete()` that returns `self.resultObj is not None and self.resultObj.isComplete()`.

### F4. `CameraTaskResult.__init__` repeats `_clearCaches()` and `_finish()` inline

- **Where:** acq4/devices/Camera/Camera.py:918–925, 927–931, 954–961
- **Scope:** in-diff
- **Problem:** `_clearCaches` resets the same four cache fields (`_marr`, `_arr`, `_frameTimes`, `_frameTimesPrecise`) that `__init__` sets one by one. The `complete=True` branch of `__init__` also repeats the end of `_finish` (`_setSettled("frames", len(frames))`, then `_setComplete()`). If a new cache field is added to one place and not the other, a partial result could serve stale derived data after `_updatePartial`/`_finish`.
- **Importance:** 2: small, nearby repetition with an easy, obvious fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Have `__init__` call `self._clearCaches()` instead of setting the four fields inline.
