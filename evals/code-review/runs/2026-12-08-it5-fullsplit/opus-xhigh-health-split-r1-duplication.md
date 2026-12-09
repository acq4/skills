# Duplication review: acq4/devices/Camera/Camera.py

Change: `175c16bf4` (mini-rig) .. `8fe76c610` (claude/partial-task-results), restricted to `acq4/devices/Camera/Camera.py`. Lens: duplication. I assumed the code works and looked only for repeated logic and for facts that are stored twice.

In outline: to decide which frames are settled, the camera's partial-result path copies the timing rules out of `CameraTaskResult._computeFrameTimes()` instead of sharing them, and one of the copied rules has already drifted. Separately, the camera re-implements the partial-to-final lifecycle that `ResultAccumulator` owns for DAQ devices, and its failure policy differs from the one the PR states.

### F1. The exposure edge rule is copied into `_ExposureEdges`, and the copy has already drifted from `frameTimes()`

- **Where:** acq4/devices/Camera/Camera.py:865–903 (`_ExposureEdges`, docstring 868–870, thresholds 894–895, start-high rule 887–888); acq4/devices/Camera/Camera.py:1036–1049 (`_computeFrameTimes` edge detection, start-high rule 1044–1046); acq4/devices/Camera/Camera.py:847 (the `triggerProtocol` to `startsHigh` mapping is restated)
- **Scope:** in-diff
- **Problem:** The number of settled frames comes from `_ExposureEdges.completePulses()`. The frame times come from a separate copy of the same on-edge and off-edge detection in `_computeFrameTimes()`. The docstring says `_ExposureEdges` "Uses CameraTaskResult.frameTimes()' edge rule … an off-edge, less by more than 0.5", but the two copies do not match:
  - `_ExposureEdges` detects off-edges with `exd < -0.5`.
  - `frameTimes()` uses `exd < 0.5` (line 1048, unchanged from base), which flags every sample that is not rising.

  This does no harm today only because `frameTimes()` feeds its off-times into `txLen` and `expLen`, and neither is ever used. The copies still have to agree on on-edges, the `+1` index offset and the start-high special case. If someone edits one copy, for example by thresholding an analog exposure trace instead of truncating it with `astype(np.int32)`, or by building out the `pass` placeholder at 1060–1063, settled frames will be published with times that `getResult()` later changes. That breaks the PR's central "settled means final" promise without any warning, because the finish path compares frames by identity only and never compares their times. Agreement is tested only in PRECISE mode (`test_partial_frame_times_are_final_times`). The test oracle `completePulses()` in test_camera_partial_results.py:31–43 is a third copy of the incremental rule, not something derived from `frameTimes()`.
- **Importance:** 3 — two copies of a safety-critical rule, an equivalence claim in the docstring that is already false, and only partial test coverage.
- **Action:** fix
- **Solutions:**
  - **F1.1** Pull the edge detection into one module-level function, e.g. `_exposureEdgeIndices(ex, prev=None, startsHigh=False) -> (onInds, offInds)`. Call it from `_computeFrameTimes()` on the whole trace and from `_ExposureEdges.update()` on `[last] + chunk`. Fix or delete the docstring's equivalence claim. Decide deliberately whether `frameTimes()`'s `< 0.5` should become `< -0.5`; it has no effect on times today.
  - **F1.2** Have `CameraTaskResult` own the question "how many leading frames have final times", next to `_computeFrameTimes()`, so the task-side counter cannot drift away from the code it is predicting.

### F2. The rule for when frame times come from the exposure channel is written twice, as negations of each other

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`); acq4/devices/Camera/Camera.py:1028–1031, 1057–1065 (`_computeFrameTimes`); acq4/devices/Camera/Camera.py:823, 841 (callers); acq4/devices/Camera/Camera.py:651–654 (configure's `triggerMode` default, now the third `"Normal"` default)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies()` claims to answer "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". It does this by restating the condition from `frameTimes()` rather than asking `frameTimes()`:
  - `_preciseTimingApplies()` tests `triggerMode != "Normal" or triggerProtocol` and `"exposure" in self.bufferedChannels`.
  - `frameTimes()` tests the De Morgan opposite, `== "Normal" and not triggerProtocol` meaning "pass", and checks `daqResult.hasColumn("Channel", "exposure")`.

  If the two drift apart, for example when someone fills in the placeholder at 1060–1063 so that free-running cameras also get exposure-corrected times, `_settledFrameCount()` still returns every arrived frame. Frames would then be published as settled with camera timestamps that the final result replaces with exposure times. `settleSpecs()` would also keep reporting "camera timestamps", delay 0, in TaskRunner's `!` popup. No test covers NORMAL mode with partial times.
- **Importance:** 3 — a rule that must stay in step by hand, with an obvious next edit that would break it unnoticed.
- **Action:** fix
- **Solutions:**
  - **F2.1** Define one predicate, e.g. a static `_usesExposureTiming(camCmd)` that reads the trigger configuration. Use it in `_computeFrameTimes()` (together with the presence of the exposure column) and in `_preciseTimingApplies()`.
  - **F2.2** Fold it into F1.2: `CameraTaskResult` exposes both the predicate and the settled-frame count, and `CameraTask` only feeds it data.

### F3. Camera re-implements `ResultAccumulator`'s completion rules with a different failure policy

- **Where:** acq4/devices/Camera/Camera.py:775–785 (getResult mismatch path), 954–961 (`_finish` takes `self.lock` with no timeout), 933–947 (`_updatePartial` checks only that the frame count grew); acq4/devices/DAQGeneric/resultAccumulator.py:173–175, 190–191, 200–207 (the shared DAQ policy)
- **Scope:** in-diff
- **Problem:** The PR states one rule: "If settled values, layout or dtype disagree with the final data, or a chunk listener holds the result too long, `getResult()` logs and raises instead of returning a different object." `ResultAccumulator` implements that rule with `_fail()`, a 2 s lock timeout and a comparison of settled values. `CameraTask.getResult()` repeats the check in its own code and does the opposite:
  - When the final frames do not extend the partial frames, it logs a warning and returns a new `CameraTaskResult` (asserted by `test_final_frames_that_do_not_extend_the_partial_give_a_new_object`).
  - `_finish()` blocks on `CameraTaskResult.lock` with no time limit.
  - It never checks that the settled frames' times still match.

  So within one `CameraTask`, a mismatch in the DAQ half (via `DAQGenericTask.getResult`) raises, while a mismatch in the frames half silently swaps the object that docks and `AnalysisModule.newPartialFrame` are holding. That breaks `DeviceTask.partialResult()`'s contract ("Return the object getResult() will return"). The "frames extend the previous frames" invariant is also stated twice: checked by identity at finish, but only assumed (by length) in `_updatePartial`. Anyone who learns the policy from the PR text or from `ResultAccumulator` will get the camera wrong.
- **Importance:** 3 — one policy with two implementations that already disagree, and the camera's version contradicts the stated intent.
- **Action:** fix
- **Solutions:**
  - **F3.1** Match `ResultAccumulator`: on a prefix mismatch, log an error and raise `RuntimeError`, and acquire `self.lock` with a timeout in `_finish()`. A small shared helper in `acq4/util/partial_results.py` (e.g. a `failCompletion(logger, msg)` and the timeout constant) would keep the two in step.
  - **F3.2** If cameras really should fall back to a new object, say so in the PR description and in `DeviceTask.partialResult()`'s docstring, so the exception is written down once rather than discovered.

### F4. `CameraTask._resultComplete` duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 783–785, 799, 804
- **Scope:** in-diff
- **Problem:** The task keeps its own completion flag next to the result's settlement status (`SettlementMixin._complete`, set by `_finish()` or by the constructor's `complete=True` branch). Today the two are set together, under `_partialLock`. Any future path that completes the result without also setting the flag will drift. Examples are completing on abort, or building a complete result somewhere else. If the flag lags behind, `getResult()` runs again: it waits up to 1 s, calls `_future.stop()` again, and stops and restarts the camera again. If the flag runs ahead, partials short-circuit to an incomplete object. (`ResultAccumulator._complete` has the same pattern on the DAQ side.)
- **Importance:** 2 — a minor second copy of a fact, with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Replace the flag with `self.resultObj is not None and self.resultObj.isComplete()`. `isComplete()` is documented as safe to read from any thread, so the lock-free fast paths at 766 and 799 still work.

### F5. "Fixed frame count" is detected by duck typing in `partialResult()` but by `fixedFrameCount` everywhere else

- **Where:** acq4/devices/Camera/Camera.py:809–811 (`getattr(self._future, "peekAtResult", None)`); acq4/devices/Camera/Camera.py:701, 711, 721, 730, 754, 821 (`self.fixedFrameCount`); acq4/devices/MockCamera/mock_camera.py:602 (the mock uses `fixedFrameCount` to decide whether `peekAtResult` exists)
- **Scope:** in-diff
- **Problem:** `settleSpecs()` says fixed-count frames never settle (`fixedFrameCount is not None`, delay inf). `partialResult()` reaches the same answer only because the future returned by `asynch(...)` happens to lack `peekAtResult`. If the fixed-count path ever returns a future with `peekAtResult`, partials will publish frames that `settleSpecs()` and the `!` report say arrive only at the end. That could happen through a gentletask change, or through switching to `acquireFrames(n=...)` (configure line 712 already passes `n=self.fixedFrameCount`).
- **Importance:** 2 — one condition decided in two ways, and the fix is a one-line change.
- **Action:** fix
- **Solutions:**
  - **F5.1** `arrived = self._future.peekAtResult() if self.fixedFrameCount is None else []`, and drop the comment.

### F6. `CameraTaskResult` writes its state-reset and completion steps in several places

- **Where:** acq4/devices/Camera/Camera.py:918–921 vs 927–931 (`__init__` cache fields vs `_clearCaches`); acq4/devices/Camera/Camera.py:923–925 vs 954–961 (constructor `complete=True` branch vs `_finish`); acq4/devices/Camera/Camera.py:780–783 (getResult picks between the two completion routes); `_setSettled("frames", len(...))` at 924, 945, 960
- **Scope:** in-diff
- **Problem:** Adding a new cache means editing both `__init__` and `_clearCaches()`; if only `_clearCaches()` is edited, a fresh object raises `AttributeError`. A complete result is produced either by the constructor or by `_finish()`. Both set the frames, the DAQ result, the settled count and the complete flag, so any change to what "complete" means must be made twice. `settlement()['frames']` is also always `len(self._frames)`, kept by hand at three call sites.
- **Importance:** 2 — small, easy de-duplication.
- **Action:** fix
- **Solutions:**
  - **F6.1** Have `__init__` call `self._clearCaches()`. When `complete`, have it call `self._finish(frames, daqResult)`. In `getResult()`, always create an incomplete result if there is none and then call `_finish()`, so there is only one completion route.

### F7. Per-run result state is reset per run for the DAQ half but only per object for the camera half

- **Where:** acq4/devices/Camera/Camera.py:629–632 (`resultObj`, `_resultComplete`, `_exposureEdges`, set only in `__init__`); acq4/devices/DAQGeneric/DAQGeneric.py:297 (`self._resultAcc.reset()` in `configure()`); acq4/Manager.py:1128 (`Task.execute()` resets partial state on every run)
- **Scope:** in-diff
- **Problem:** One camera result has two halves with two lifetimes. The DAQ half is discarded at every `configure()`, and `Manager.Task.execute()` resets its own partial state on every run (re-execution is supported; TestPulse reuses `Task` objects). The camera half, including the new `_exposureEdges` scan position and the completion flag, lives as long as the `CameraTask` object. If a camera task is executed twice, the second run's partials and `getResult()` return the first run's completed object. The stale final result predates this change, but the new partial state follows the old lifetime instead of the `ResultAccumulator.reset()` lifetime it has to stay in step with.
- **Importance:** 2 — matters only if `CameraTask` objects are re-executed, which I could not confirm for any caller.
- **Action:** ask_human
- **Solutions:**
  - **F7.1** Reset `resultObj`, `_resultComplete` and `_exposureEdges` at the top of `CameraTask.configure()`, next to the `DAQGenericTask.configure()` call that resets the DAQ half.

### F8. `info()['preciseTiming']` reads a cache that every partial update clears

- **Where:** acq4/devices/Camera/Camera.py:976 (`info()` reads `self._frameTimesPrecise`), 927–931, 943–945 (cleared whenever frames settle)
- **Scope:** in-diff
- **Problem:** `_frameTimesPrecise` is a cached copy of the second value returned by `frameTimes()`. `info()` reports the cache rather than its source, so on a live result `preciseTiming` flips back to `False` after each partial update until someone calls `frameTimes()` again. Stored data is unaffected, because `asMetaArray()` computes times before calling `info()`. The behaviour predates the change for fresh objects, and the frozen-oracle tests deliberately keep the legacy call-order semantics.
- **Importance:** 1 — visible only to live consumers that call `info()` before `frameTimes()`.
- **Action:** ignore
- **Solutions:**
  - **F8.1** Have `info()` take the flag from `self.frameTimes()[1]` under `self.lock`, if live consumers start reading `info()`.
