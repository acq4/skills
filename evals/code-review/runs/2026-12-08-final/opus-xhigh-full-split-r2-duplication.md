# Duplication review: acq4/devices/Camera/Camera.py

Range: `mini-rig` 175c16bf4865 .. `claude/partial-task-results` 8fe76c61063b (the base is the merge-base). Line numbers are for the head commit.

### F1. `_ExposureEdges` re-implements `frameTimes()`' exposure edge rule, and its docstring already misstates it

- **Where:** acq4/devices/Camera/Camera.py:865–903 (`_ExposureEdges`; docstring 868–870, on-edges 885–894, off-edges 895–897), 847 (startsHigh argument); acq4/devices/Camera/Camera.py:1037–1049 (`_computeFrameTimes` edge detection, startsHigh rule 1045–1046); a third copy serves as test oracle in acq4/devices/Camera/tests/test_camera_partial_results.py:31–43 (`completePulses`)
- **Scope:** in-diff
- **Problem:** The rule that decides how many frames have final times now exists twice. `_ExposureEdges.update` (incremental) and `_computeFrameTimes` (batch) each cast the exposure row to int32, diff it, use `> 0.5` for a rising edge, and apply the triggerProtocol "sample 0 high counts as an on-edge" rule. The camera's guarantee that a settled frame time equals the stored time depends on the two agreeing. If they drift, frames get published as settled with times that the final result changes, or frames get held back for no reason. Nothing at runtime catches that: `getResult()` checks the partial only with `_isPrefixOf`, which compares frame identity and not times. The only guard is `test_partial_frame_times_are_final_times`, which covers PRECISE mode on a clean synthetic trace. It does not cover the triggerProtocol first-sample rule, and it would miss a change such as debouncing, which does not alter clean traces. The two copies have already drifted, at least on paper. The docstring says the class "Uses CameraTaskResult.frameTimes()' edge rule", including an off-edge being "less by more than 0.5". `frameTimes()` actually uses `exd < 0.5` (line 1048), so it counts every non-rising sample as an off-edge. `_ExposureEdges` and the test oracle use `< -0.5`. That gap is harmless today only because `frameTimes()` feeds its off-edges into `txLen`/`expLen`, which are never used. Still, the docstring sends readers to the wrong source of truth.
- **Importance:** 3: a load-bearing rule kept in step by hand, with no runtime check and only partial test coverage.
- **Action:** fix
- **Solutions:**
  - **F1.1** Let `_computeFrameTimes` take its on-edge indices from one `_ExposureEdges` run over the whole exposure row (expose the on-edge list), so the incremental scanner is the only edge rule. The frozen `legacy_camera_result` oracle shows that final times are unchanged.
  - **F1.2** Or extract a single rising-edge helper, e.g. `_risingEdges(ex, prev=None)`, and call it from both places. Correct the docstring: the off-edge rule belongs to `_ExposureEdges`, not to `frameTimes()`.
  - **F1.3** At minimum, fix the docstring and extend the partial-equals-final frame-times test to triggerProtocol mode so drift in the startsHigh rule fails a test.

### F2. Two methods each spell out "which modes take frame times from the exposure channel"

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 1057–1059 (`_computeFrameTimes` Normal/not-triggerProtocol branch), 1028–1031 (exposure-column gate); `camCmd.get("triggerProtocol", False)` is now read at 670, 690, 835, 847, 1045 and 1059
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies()` re-derives the condition by hand, as its docstring admits ("True if CameraTaskResult.frameTimes() will take frame times from the exposure channel"). It negates `frameTimes()`' `triggerMode == "Normal" and not triggerProtocol` test and swaps `daqResult.hasColumn("Channel", "exposure")` for `"exposure" in self.bufferedChannels`. These agree today only because `_resultColumns` builds the DAQ result's columns from `bufferedChannels`. Both `settleSpecs()` and `_settledFrameCount()` depend on this predicate. The Normal-mode branch of `frameTimes()` is an open `pass` with a comment inviting someone to estimate times from exposure. If that branch gets implemented, `_preciseTimingApplies()` would still return False for Normal mode. Partials would then publish frames as settled at camera timestamps, the final result would rewrite those times, and `_isPrefixOf` would not notice. `settleSpecs()` would also keep reporting "camera timestamps" with zero lag. No test compares partial and final frame times in NORMAL mode.
- **Importance:** 3: a rule kept in two places with a known extension point on only one side, and drift would silently break settled-means-final.
- **Action:** fix
- **Solutions:**
  - **F2.1** Define the predicate once on `CameraTask`, e.g. `_framesTimedByExposure()` for the trigger part, and have `_computeFrameTimes` branch on `self._task.<predicate>()` instead of its own `triggerMode`/`triggerProtocol` expression.
  - **F2.2** Add a partial-equals-final frame-times test for NORMAL mode, so a change on one side fails a test.

### F3. Cameras and DAQ devices follow different policies when the final result does not extend the partial

- **Where:** acq4/devices/Camera/Camera.py:775–785 (`getResult`: `_isPrefixOf` failure logs a warning and builds a new object); acq4/devices/DAQGeneric/resultAccumulator.py:190–207 (`_finish`: mismatch calls `_fail`, which logs an error and raises)
- **Scope:** in-diff
- **Problem:** The rule "getResult() completes the object partialResult() returned, or fails loudly" is written separately per device, and the copies disagree. The PR's "Loud failures" section states the ResultAccumulator behaviour, logging and raising "instead of returning a different object". `CameraTask.getResult()` does the opposite: it logs a warning and returns a different object (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object` expects this). Any consumer that kept the partial camera result, such as a TaskRunner dock, `AnalysisModule.newPartialFrame` or an `addPartialResultHandler` callback, ends up with an object that never becomes complete. For DAQ devices that cannot happen. A later change to one policy will not reach the other.
- **Importance:** 3: one cross-device contract with two diverging implementations, contradicting the stated intent.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Have the camera follow the shared policy: log at error level and raise, as `ResultAccumulator._fail` does, and update the test.
  - **F3.2** If cameras are meant to be lenient, document the exception next to the "Loud failures" rule and log at error level, so there is still one written policy with a stated carve-out.

### F4. CameraTaskResult's frame-state transition is written three times, and the cache fields are listed twice

- **Where:** acq4/devices/Camera/Camera.py:918–921 vs 927–931 (`__init__` cache fields vs `_clearCaches`); 916–925 (`__init__`), 938–945 (`_updatePartial`), 956–961 (`_finish`); 780–783 (`getResult` chooses between constructing a complete result and calling `_finish`)
- **Scope:** in-diff
- **Problem:** `__init__` sets `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` by hand, and `_clearCaches()` resets the same four fields. A cache added to `__init__` but not to `_clearCaches` would survive `_updatePartial`/`_finish` and serve partial-era data from the final result. Three places also assign `_frames`/`_daqResult`, clear the caches and call `_setSettled("frames", len(...))` by hand. Two of them (`__init__(complete=True)` and `_finish`) also call `_setComplete()`. The settled count is a recorded copy of `len(self._frames)`, and each of these sites must keep it in step.
- **Importance:** 2: small, local, and easy to collapse.
- **Action:** fix
- **Solutions:**
  - **F4.1** Have `__init__` call `self._clearCaches()` instead of listing the fields.
  - **F4.2** Route all three transitions through one helper (assign frames and daqResult, clear caches, set the settled count). Implement `complete=True` as a `_finish` call so `getResult` has a single completion path.

### F5. The fixed-frame-count case is detected two different ways

- **Where:** acq4/devices/Camera/Camera.py:821 (`settleSpecs`: `self.fixedFrameCount is not None`), 809–811 (`partialResult`: `getattr(self._future, "peekAtResult", None)`), 730–731 and 711–712 (where the future type is chosen)
- **Scope:** in-diff
- **Problem:** `settleSpecs()` (the advertised "won't update during the run") and `partialResult()` (the actual behaviour) need to agree on whether frames arrive only at the end. They agree today only because `start()` happens to pick a future type without `peekAtResult` for fixed counts. Suppose the fixed-count path someday returns a `FrameAcquisitionFuture`, for example as a fallback for drivers without native support. Partials would then deliver frames while TaskRunner's `!` report still says they won't update. The reverse change would cause the opposite error.
- **Importance:** 2: an easy, obvious fix.
- **Action:** fix
- **Solutions:**
  - **F5.1** In `partialResult()`, branch on `self.fixedFrameCount is not None`, the same signal `settleSpecs()`, `configure()` and `start()` use, instead of probing for `peekAtResult`.

### F6. `CameraTask._resultComplete` mirrors `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804; set alongside `_setComplete()` at 781/783 (via `__init__`/`_finish`)
- **Scope:** in-diff
- **Problem:** The task keeps a completion flag next to the result's own completion status. `getResult` sets the flag after either completion branch. Any future completion path, such as abort handling or a change for F3, has to update both, or `partialResult()`'s fast path will disagree with the object it returns. `ResultAccumulator` uses the same pattern (`_complete` beside `_result.isComplete()`), so this is consistent with the design next to it, but it is still two facts kept in step by hand.
- **Importance:** 2: minor, with an easy replacement.
- **Action:** fix
- **Solutions:**
  - **F6.1** Replace the flag with a check of `self.resultObj is not None and self.resultObj.isComplete()`. Both completion branches already finish the object before assigning `resultObj`.
