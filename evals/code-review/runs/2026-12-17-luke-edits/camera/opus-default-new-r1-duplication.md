# Duplication review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: duplication. Line numbers are from the head revision of `acq4/devices/Camera/Camera.py` unless another file is named.

### F1. `_ExposureEdges` is a second copy of `frameTimes()`'s exposure-edge rule, and the two copies already differ

- **Where:** Camera.py:865–903 (`_ExposureEdges.update` / `completePulses`), Camera.py:1036–1049 (`_computeFrameTimes` edge detection); a third copy is in acq4/devices/Camera/tests/test_camera_partial_results.py:31–43 (`completePulses`)
- **Scope:** in-diff
- **Problem:** Which frames get published as settled depends on `_ExposureEdges` finding the same exposure pulses that `frameTimes()` later uses to set the final frame times. The rule is written out twice: cast to int32, an on-edge where the diff is `> 0.5`, sample 0 counts as an on-edge when `triggerProtocol` is set and `ex[0] > 0.5`. The test adds a third copy. The docstring at 868–871 says `_ExposureEdges` "uses CameraTaskResult.frameTimes()' edge rule", but the copies already differ. `_ExposureEdges` treats an off-edge as `exd < -0.5`, while `frameTimes()` uses `exd < 0.5` at line 1048, which counts every flat sample as an off-edge. Right now this has no effect, because `offTimes` only feeds `txLen`/`expLen` (1052, 1055), and nothing reads those. But it shows how easily the copies drift. If anyone changes `frameTimes()`'s detection (threshold, the sample-0 rule, glitch rejection), partials will mark frames as settled using edges that the final computation no longer uses. Then the published settled frame times will not match the final ones. Nothing catches this: `getResult()` only checks that the frame objects form a prefix (`_isPrefixOf`, 949–952), not that their times agree. That breaks the stated promise that settled means final.
- **Importance:** 3 — a rule that has to agree between two places has already diverged in one part, and a later drift would silently break the settled-means-final contract.
- **Action:** fix
- **Solutions:**
  - **F1.1** Keep one edge detector. Have `_computeFrameTimes` get its on-edges from `_ExposureEdges`: run `update(ex, len(ex))` over the whole trace and index `timeVals` by its on-edge list. Or move the rule into one pure function `_exposureEdges(ex, startsHigh) -> (on, off)` and have both callers use it. Then the partial and final paths cannot disagree.
  - **F1.2** Delete the unused `txLen`/`expLen` lines (1051–1055) and the `offTimes` computation that feeds only them (1048–1049). This removes the copy that already disagrees, and with it the false claim in the `_ExposureEdges` docstring. It is worth doing even with F1.1.

### F2. `_preciseTimingApplies()` repeats, inverted, the branch condition in `frameTimes()`

- **Where:** Camera.py:831–837 (`_preciseTimingApplies`), Camera.py:1028–1031 and 1057–1065 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` is documented as "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". But it does not call into `frameTimes()`; it repeats the condition. Each side has its own copy of `triggerMode != "Normal" or triggerProtocol`, and they test for the exposure channel differently: `"exposure" in self.bufferedChannels` on one side, `daqResult.hasColumn("Channel", "exposure")` on the other. `settleSpecs()` (818–829) and `_settledFrameCount()` (839–852) decide from this copy whether frames settle as soon as they arrive (camera timestamps) or wait for the exposure channel. The Normal-mode branch of `frameTimes()` is an explicit `pass`, and its comment (1060–1063) suggests guessing exposure-based times in that mode later. If someone does that, `_preciseTimingApplies` will keep returning False. Normal-mode frames would then be published as settled with camera timestamps that `getResult()` replaces, and the TaskRunner report would still say "camera timestamps", 0 s lag.
- **Importance:** 3 — two copies of the same decision, with a planned edit to one side, and the result of drift is wrong published values that no check catches.
- **Action:** fix
- **Solutions:**
  - **F2.1** Make `_computeFrameTimes` use `self._task._preciseTimingApplies()` (together with the exposure-column check it already does) to choose between the exposure-based branch and the camera-timestamp branch. One predicate then drives both the settling decision and the final times. Combine this with F1.1 so the whole exposure path lives in one place.

### F3. The camera result's lifecycle is a second, hand-written copy of `ResultAccumulator`'s, and it breaks the stated "loud failures" rule

- **Where:** Camera.py:764–791 (`getResult`), 793–816 (`partialResult`), 949–961 (`_isPrefixOf`, `_finish`); compare acq4/devices/DAQGeneric/resultAccumulator.py:84–89, 158–217
- **Scope:** in-diff
- **Problem:** Both classes implement the same lifecycle: create the result at the first partial, fill it while the task runs, complete the same object in `getResult()`, check that the final data extends what was already settled, and keep a completion flag beside the result (`resultObj`/`_resultComplete`/`_partialLock` here; `_result`/`_complete`/`_lock`/`_finishLock` there). The stated intent sets one rule for both: if settled values disagree with the final data, or a listener holds the result too long, `getResult()` logs and raises instead of returning a different object. `ResultAccumulator` follows it (`_fail` at 173–175 calls `logger.error` and raises `RuntimeError`, and the lock is taken with `_FINISH_LOCK_TIMEOUT`). The camera copy does not:
  - When the frames don't match it logs a *warning* and returns a new `CameraTaskResult` (776–783). A consumer that kept the partial object holds one that never completes (`isComplete()` stays False), and only a warning tells anyone. AGENTS.md also forbids replacing a failure with a plausible-looking result.
  - `_finish` takes `result.lock` with no timeout (955), while `_partialLock` is held. A consumer that holds the result's `lock` blocks `getResult()` indefinitely instead of failing.

  The test `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` (tests/test_camera_partial_results.py:309–318) pins the camera's behaviour, so the difference looks deliberate. Still, it contradicts the rule the PR description states for all results. [INFERENCE] The mismatch branch is probably unreachable today, because `FrameAcquisitionFuture._frames` is only ever appended to. So the cost is mostly two policies that must be kept in step by hand, plus one that is wrong.
- **Importance:** 3 — the same rule is implemented twice, and one copy goes against the stated contract and a written project rule (AGENTS.md error handling).
- **Action:** fix
- **Solutions:**
  - **F3.1** Make the camera follow the same rule as the DAQ side. Put the shared failure step in one place (e.g. a helper in `acq4/util/partial_results.py` that both `ResultAccumulator._fail` and `CameraTask.getResult` call). Replace the warning-and-new-object branch with that helper, and take `result.lock` with the same timeout. Update the pinning test so it expects the raise.
  - **F3.2** Weaker: keep the camera behaviour and state the exception in the intent/docstrings. This is worse: two lifecycles with different policies stay in the code, and someone holding a camera partial still cannot tell that it will never complete.

### F4. `CameraTask._resultComplete` duplicates `resultObj.isComplete()`

- **Where:** Camera.py:630, 766, 783–785, 799, 804; `SettlementMixin.isComplete` in acq4/util/partial_results.py
- **Scope:** in-diff
- **Problem:** The task stores whether the result is complete in its own flag, and the result already stores the same fact (`_setComplete()`, called by the `CameraTaskResult(..., complete=True)` constructor or by `_finish`). `getResult()` updates the two by hand, one line apart. Any future path that completes or replaces `resultObj` (for example the F3 branch) has to remember both. If they drift, `partialResult()` either keeps writing into a completed result or returns a result that isn't complete as if it were.
- **Importance:** 2 — the same fact is stored twice; it is easy to remove.
- **Action:** fix
- **Solutions:**
  - **F4.1** Delete `_resultComplete` and test `self.resultObj is not None and self.resultObj.isComplete()` (a small `_complete()` helper keeps the three call sites short).

### F5. The cache-reset field list and the "replace frames" step are each written more than once in `CameraTaskResult`

- **Where:** Camera.py:918–921 vs 927–931 (`__init__` vs `_clearCaches`); 922–925, 938–945, 956–961 (setting frames, clearing caches and the `frames` settled count in `__init__`, `_updatePartial`, `_finish`)
- **Scope:** in-diff
- **Problem:** `__init__` resets `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` itself instead of calling `_clearCaches()`, so the list of derived caches is written twice. The step "assign `_frames`/`_daqResult`, clear caches, `_setSettled('frames', len(frames))`" is written three times. If someone adds a cache and updates only one list, a partial result keeps serving a stale array or stale times after its frames change. If the settled count is not updated next to `_frames`, `settlement()['frames']` stops matching `frames()` and `info()['validFrames']`.
- **Importance:** 2 — the copies are short, but they guard the values that get published.
- **Action:** fix
- **Solutions:**
  - **F5.1** Have `__init__` call `self._clearCaches()`. Add one `_setFrames(frames, daqResult)` that assigns both, clears the caches and sets the settled count, and call it from `__init__`, `_updatePartial` and `_finish`.

### F6. "Fixed-count acquisitions have no frames until the end" is encoded two different ways

- **Where:** Camera.py:809–811 (`getattr(self._future, "peekAtResult", None)` in `partialResult`), Camera.py:821–822 (`self.fixedFrameCount is not None` in `settleSpecs`); acq4/devices/MockCamera/mock_camera.py:602–603 also branches on `fixedFrameCount`
- **Scope:** in-diff
- **Problem:** `settleSpecs()` reports from the command that frames never settle in fixed-count mode. `partialResult()` decides the same thing from whether the future happens to have a `peekAtResult` attribute. The two agree today only because `asynch(driverSupportedFixedFrameAcquisition)` returns a future without that method. If a fixed-count acquisition's future ever gets one (`FrameAcquisitionFuture(frameCount=n)` already has it), partials will publish frames while the TaskRunner `!` report says frames won't update during the run. The reverse can happen too.
- **Importance:** 2 — two encodings of one rule that agree by coincidence; easy to unify.
- **Action:** fix
- **Solutions:**
  - **F6.1** In `partialResult()`, branch on `self.fixedFrameCount is None` and call `self._future.peekAtResult()` directly, the same way `settleSpecs()` and `MockCameraTask` decide.

### F7. `info()['validFrames']` stores the same count as `settlement()['frames']`

- **Where:** Camera.py:967–977, 924, 945, 960
- **Scope:** in-diff
- **Problem:** Both are the number of frames held. `validFrames` is computed from `len(frames)`, and the settled count is set by hand next to every assignment to `_frames`. They agree as long as F5's copies stay in step. The metadata is intended to be permanent, so keeping it is reasonable.
- **Importance:** 1 — derived and consistent today; F5.1 covers the risk.
- **Action:** ignore
- **Solutions:**
  - **F7.1** None needed beyond F5.1.
