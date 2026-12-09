### F1. Exposure-edge detection is written twice (batch in `frameTimes`, incremental in `_ExposureEdges`) and the new copy's docstring misdescribes the original

- **Where:** acq4/devices/Camera/Camera.py:865–905 (`_ExposureEdges`), acq4/devices/Camera/Camera.py:1020–1056 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements the on-edge rule from `_computeFrameTimes` (int32 cast, diff > 0.5, sample 0 counted as an on-edge when `triggerProtocol` and value > 0.5). Its docstring says it "uses `CameraTaskResult.frameTimes()`' edge rule", including "an off-edge, less by more than 0.5". The original does not do that: it takes `offTimes` from `exd < 0.5`, which is every non-rising sample. The two copies already differ on the off rule, and the docstring claims otherwise. `completePulses()` decides how many frames are called settled. `_computeFrameTimes` decides what time those frames get. If the on-edge rule changes in one place (a different threshold, a changed first-sample rule, a changed column lookup), the frames reported as settled stop matching the frames that have exposure-derived times. Settled frames would then take times from camera timestamps or extrapolation in the partial, and from exposure pulses in the final. The row is also looked up two ways: `listColumns("Channel").index("exposure")` here, `daqResult["Channel":"exposure"]` there.
- **Importance:** 4 — the settled-means-final guarantee depends on two hand-synchronised copies of one detection rule, and the comment asserts a sameness that is not true.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move on-edge detection into one helper that both `_computeFrameTimes` and `_ExposureEdges` call, taking the previous sample and the starts-high flag. `_computeFrameTimes` would call it on the whole array and `_ExposureEdges` on each new slice.
  - **F1.2** If keeping two implementations, add a test that runs both over the same exposure traces, chunked at several boundaries, and asserts they agree on on-edges. Correct the docstring about the off-edge rule.

### F2. "Does exposure-derived timing apply" is decided in three places that must agree

- **Where:** acq4/devices/Camera/Camera.py:830–837 (`_preciseTimingApplies`), acq4/devices/Camera/Camera.py:1056–1061 (`_computeFrameTimes` Normal/no-protocol branch), acq4/devices/Camera/Camera.py:818–829 (`settleSpecs`), plus `triggerProtocol` read separately at 847 and 1045
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies()` states, in positive form, the condition that `_computeFrameTimes` states in negative form, as `triggerMode == "Normal" and not triggerProtocol` followed by `pass`. Its docstring says it tells whether `frameTimes()` will take times from the exposure channel. It cannot check the other part of that decision, `len(onTimes) > 0`. `settleSpecs()` re-derives the delay from the same predicate, and `partialResult` has a separate `fixedFrameCount` rule. If the trigger conditions change in `_computeFrameTimes`, the settle count and the advertised `SettleSpec` silently diverge from the real timing. Frames would then be published as settled with times that change later, or held back for no reason. `camCmd.get("triggerProtocol", False)` is also spelled out four times.
- **Importance:** 3 — the copies are close together and currently agree, but nothing enforces it.
- **Action:** fix
- **Solutions:**
  - **F2.1** Make `_computeFrameTimes` call `self._task._preciseTimingApplies()` for its branch, so there is one definition. Add a small `_triggerProtocol` accessor for the repeated `camCmd` lookup.
  - **F2.2** Add a test that sweeps `triggerMode` and `triggerProtocol` and asserts the `settleSpecs()['frames']` delay, `_settledFrameCount` behaviour and `precise` from `frameTimes()` all agree.

### F3. Task keeps its own `_resultComplete` flag beside the result's `isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804 (task flag); acq4/devices/Camera/Camera.py:913–925 and `_finish` (result completion)
- **Scope:** in-diff
- **Problem:** The result object now records completion itself through `SettlementMixin`, and `CameraTask` separately tracks `_resultComplete`. Both are set in the same `getResult` critical section. They are kept in step by hand, and `partialResult` and `getResult` read the task copy without the lock. A future path that completes the result elsewhere, or a raise inside `_finish` after part of the update, would leave the two disagreeing.
- **Importance:** 2 — small and currently consistent; derive it to remove the drift risk.
- **Action:** fix
- **Solutions:**
  - **F3.1** Replace `_resultComplete` with `self.resultObj is not None and self.resultObj.isComplete()` in a small helper.

### F4. Settled-frame count is stored in three forms: `_frames`, `_settled["frames"]` and `info()["validFrames"]`

- **Where:** acq4/devices/Camera/Camera.py:922–925, 936–946 (`_updatePartial`), 957–964 (`_finish`), 976 (`info`)
- **Scope:** in-diff
- **Problem:** For the camera, `settlement()["frames"]` and `validFrames` always equal `len(self._frames)`. The mixin counter is set by hand in `__init__`, `_updatePartial` and `_finish`, and `validFrames` is computed again in `info()`. `_updatePartial` also guards on `changed` before calling `_setSettled`, so a missed update path would leave the count stale. This is derivable state kept twice.
- **Importance:** 2 — the mixin's per-component counters are a shared design, so this may be intended. It is cheap to centralise.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Route all three through one private `_setFrames(frames)` method that assigns `_frames`, clears caches and sets the count.

### F5. Cache reset repeated in `__init__` and `_clearCaches`

- **Where:** acq4/devices/Camera/Camera.py:919–922 and 929–933
- **Scope:** in-diff
- **Problem:** `__init__` assigns `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` to their empty values, and the new `_clearCaches` assigns the same four. If a cache field is added, one list can be missed.
- **Importance:** 1 — trivial.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Call `self._clearCaches()` from `__init__`.
