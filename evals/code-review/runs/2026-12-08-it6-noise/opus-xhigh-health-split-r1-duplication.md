# Duplication review: acq4/devices/Camera/Camera.py

Lens: duplication. Change: `mini-rig` 175c16bf4865ef90eb7ad8f97aedd5739e20091d .. `claude/partial-task-results` 8fe76c61063b6a874f7cd31ecf585bdf91723002. Paths in scope: acq4/devices/Camera/Camera.py. Line numbers are at head.

### F1. Frame settling copies frameTimes()' exposure edge rule by hand, and the two copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:865–903 (`_ExposureEdges`), 847 (startsHigh flag), 1036–1049 (`_computeFrameTimes` edge detection, startsHigh rule at 1045–1046, off-edge rule at 1048)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` does the same exposure-pulse edge detection, incrementally, that `_computeFrameTimes()` does over the whole record: an on-edge is an int32 step up of more than 0.5, stored at index + 1, and sample 0 counts as an on-edge when `triggerProtocol` is set and `ex[0] > 0.5` (847 against 1045). The settled frame count (`completePulses()`) is only right while the on-edges it counts are the same ones that frameTimes() later turns into frame times, and nothing but care keeps the two copies in step. They already disagree. The docstring says the class "Uses CameraTaskResult.frameTimes()' edge rule" and defines an off-edge as a step down of more than 0.5, but frameTimes() uses `exd < 0.5` (1048), which matches every sample that is not rising. Today that does no harm only because `offTimes` feeds just `txLen`/`expLen`, and nothing reads those. If either copy's on-edge rule changes (say a threshold for an analog exposure line, or a change to the first-sample rule), frames get published as settled and then the final frameTimes() gives them different times. That breaks "settled means final" without a sound: the camera's getResult() checks only frame identity (`_isPrefixOf`), never times. `test_partial_frame_times_are_final_times` catches drift only for PRECISE mode on one synthetic trace. It does not cover triggerProtocol.
- **Importance:** 3: the camera's settled-equals-final guarantee rests on two copies of a numeric rule that are kept in step by hand, they already differ in part, and the docstring says they match.
- **Action:** fix
- **Solutions:**
  - **F1.1** Have `_computeFrameTimes()` get its on-edge indices from `_ExposureEdges`, with one `update()` over the whole exposure row (`onTimes = timeVals[edges._onEdges]`). That leaves one edge rule. The on-edge indices it produces are identical to today's.
  - **F1.2** Move the edge classification into a module-level helper (e.g. `_exposureOnEdges(ex, startsHigh)`) that both callers use, and change the `_ExposureEdges` docstring to say which rule is shared and that its off-edge rule is its own.

### F2. `_preciseTimingApplies()` repeats frameTimes()' rule for when exposure timing replaces camera timestamps

- **Where:** acq4/devices/Camera/Camera.py:831–837, 1057–1063, 1028–1031, 841–844
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies()` restates, in negated form, the condition under which `_computeFrameTimes()` swaps camera timestamps for exposure on-times. frameTimes() keeps camera times when `triggerMode == "Normal" and not triggerProtocol` (1057–1059), and `_preciseTimingApplies()` builds `triggered` as the De Morgan negation of that. It also asks "was exposure recorded?" in another way: `"exposure" in self.bufferedChannels`, where frameTimes() and `_settledFrameCount()` use `daqResult.hasColumn("Channel", "exposure")`. Its own docstring says it must agree with frameTimes(), and `settleSpecs()` and `_settledFrameCount()` both rely on it. The Normal-mode branch of frameTimes() is a `pass` placeholder (1060–1063), and its comment asks for a "good guess" from the exposure trace. Whoever fills that in has to know to change `_preciseTimingApplies()` as well. If they don't, free-running frames settle on camera timestamps (`SettleSpec(0.0, "camera timestamps")`) and the final frameTimes() then gives them different times. That goes unnoticed, and the TaskRunner `!` report shows the wrong lag. No test compares partial and final frame times in NORMAL mode.
- **Importance:** 3: one rule in two places that must agree, no test to catch drift, and the code invites the very edit that would cause it.
- **Action:** fix
- **Solutions:**
  - **F2.1** Put the trigger-mode rule in one CameraTask method (e.g. `_framesTimedByTrigger()`). `_computeFrameTimes()` can call it through `self._task`, which it already reads at 1045 and 1057, and `_preciseTimingApplies()` becomes that method plus the exposure check.
  - **F2.2** Extend `test_partial_frame_times_are_final_times` to NORMAL and TRIGGER_PROTOCOL so that drift fails a test. This guards the copy but does not remove it.

### F3. CameraTask repeats ResultAccumulator's partial-to-final completion steps, and the two follow different failure rules

- **Where:** acq4/devices/Camera/Camera.py:766, 775–785, 793–816, 933–961; acq4/devices/DAQGeneric/resultAccumulator.py:12, 84–90, 158–215
- **Scope:** in-diff
- **Problem:** CameraTask/CameraTaskResult and ResultAccumulator each implement "the partial result is the final result" on their own. Each keeps a completion flag next to the result object, has a partial path that never waits, and finishes under a lock: it checks the published partial against the final data, then calls `_setSettled`/`_setComplete`. They differ on the rules the PR says apply to every device. When final data disagrees with what was published, ResultAccumulator logs an error and raises (`_fail`), and it raises if a listener holds its lock longer than `_FINISH_LOCK_TIMEOUT`. CameraTask logs a warning and returns a new object instead (777–781, tested by `test_final_frames_that_do_not_extend_the_partial_give_a_new_object`). It waits with no timeout on `_partialLock` and `CameraTaskResult.lock` (775, 956). It also checks frame identity but not the frame times it has already published as settled. So the stated "Loud failures" rule ("getResult() logs and raises instead of returning a different object") holds for DAQ tasks only. Consumers holding a partial, such as the TaskRunner camera dock (which keys on `id(result)`) and analysis modules, have to cope with both behaviours, and any change to the shared contract has to be made in two places. The mismatch path is rare today, because the frame future's list only grows.
- **Importance:** 3: the same contract is implemented twice and the copies have already split, contrary to the PR description, though the camera's mismatch path seldom runs.
- **Action:** ask_human. The camera's behaviour is deliberate and tested, so the author has to decide which rule holds.
- **Solutions:**
  - **F3.1** Make the camera's mismatch path log an error and raise, as `ResultAccumulator._fail` does, and take the result lock with the same timeout.
  - **F3.2** Keep replace-on-mismatch for cameras, and state the exception in `DeviceTask.partialResult()`'s docstring and in the PR, so consumers know a camera's final object may not be the partial they hold.
  - **F3.3** Move the shared parts (completion flag, finish-lock timeout, fail-and-raise helper) into acq4/util/partial_results.py and have both producers use them.

### F4. `_resultComplete` stores a second copy of `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 784–785, 799, 804; 923–925, 961
- **Scope:** in-diff
- **Problem:** CameraTask keeps a `_resultComplete` flag next to the SettlementMixin status on `self.resultObj`. The flag is True exactly when `resultObj` exists and `_setComplete()` has run on it, both inside `_finish()` and through `CameraTaskResult(..., complete=True)`. The two are set together by hand in getResult() (784–785). Any later code that creates, completes or throws away a result (for example a reset on reconfigure, which `ResultAccumulator.reset()` does for DAQ channels and CameraTask does not) has to update both. If it misses one, partialResult() keeps updating a completed result, or getResult() finishes one twice.
- **Importance:** 2: a flag kept next to a status it duplicates; easy to remove.
- **Action:** fix
- **Solutions:**
  - **F4.1** Drop the flag and read the status: a small helper that returns `self.resultObj is not None and self.resultObj.isComplete()`. In partialResult(), read `self.resultObj` once into a local before the check.

### F5. `_clearCaches()` repeats the cache fields that `__init__` sets up

- **Where:** acq4/devices/Camera/Camera.py:918–921, 927–931 (callers 944, 959)
- **Scope:** in-diff
- **Problem:** The four cache attributes (`_marr`, `_arr`, `_frameTimes`, `_frameTimesPrecise`) are set in `__init__` and listed again in `_clearCaches()`. If a cache is added to `__init__` and not to `_clearCaches()`, it survives `_updatePartial()` and `_finish()`. A value computed from a partial (a stale `asMetaArray()` or stale frame times) would then show up in the final result, the very settled-versus-final mismatch the PR checks for elsewhere. `_updatePartial()` and `_finish()` also both repeat "swap frames and daqResult, clear caches, set the settled count".
- **Importance:** 2: two lists that must stay identical; the fix is one line.
- **Action:** fix
- **Solutions:**
  - **F5.1** Call `self._clearCaches()` from `__init__` instead of setting the four fields there.

### F6. "Fixed-count acquisitions publish no frames" is decided in two different ways

- **Where:** acq4/devices/Camera/Camera.py:821–822, 809–811 (relies on 711–712, 730–731)
- **Scope:** in-diff
- **Problem:** `settleSpecs()` decides that frames don't update from `self.fixedFrameCount`. `partialResult()` decides it by checking whether the future happens to have `peekAtResult` (duck typing), and its comment restates the fact. The two agree only because `start()` uses `asynch(driverSupportedFixedFrameAcquisition)`, which has no `peekAtResult`, for fixed counts, and `configure()` uses `acquireFrames()` (a FrameAcquisitionFuture) otherwise. If the fixed-count path ever gets a FrameAcquisitionFuture, partials will publish frames while the TaskRunner `!` report still says frames arrive only when acquisition ends. The data stays correct; the report is wrong.
- **Importance:** 2: one fact stored twice, and drift only misleads the report.
- **Action:** fix
- **Solutions:**
  - **F6.1** In `partialResult()`, use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`.
