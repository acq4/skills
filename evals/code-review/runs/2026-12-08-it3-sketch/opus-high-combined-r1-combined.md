# Review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: combined (correctness + code health). Scope: acq4/devices/Camera/Camera.py only.

I walked the precise-timing, triggerProtocol, Normal (camera timestamps), no-DAQ and fixed-frame-count cases through partialResult(), _settledFrameCount()/_ExposureEdges, _updatePartial(), getResult() and _computeFrameTimes(). For every case I traced, the settled frames and their times match the final result. Frame i's time is onTimes[i], and n <= completePulses keeps every settled frame inside the settled exposure prefix. The unsettled tail of the result buffer is np.zeros, so it adds no spurious rising edges. FrameAcquisitionFuture is append-only. The findings below are about the contract, failure handling and how the code is built.

### F1. The non-prefix fallback in getResult() hands back a different object with only a warning

- **Where:** acq4/devices/Camera/Camera.py:775-781
- **Scope:** in-diff
- **Problem:** If the final frames do not extend the partial result, getResult() logs a warning, builds a new CameraTaskResult and returns it. The stated intent says getResult() "logs and raises instead of returning a different object", and ResultAccumulator._finish does exactly that for DAQ channels. Here the camera does the opposite. Docks, handlers and analysis modules that kept the partial object end up holding one that never becomes complete (isComplete() stays False, settlement()['frames'] stops at its last value). Meanwhile handleResult() gets an unrelated object. The branch also looks unreachable with the real FrameAcquisitionFuture, which only appends to `_frames` and resolves with that same list. So it is speculative code, and it is pinned in place by a test (test_final_frames_that_do_not_extend_the_partial_give_a_new_object) that asserts the silent behavior.
- **Importance:** 3. It contradicts the stated loud-failure contract. Real impact is limited because the branch is probably unreachable.
- **Action:** fix
- **Solutions:**
  - **F1.1** Log an error and raise RuntimeError when the partial is not a prefix, matching ResultAccumulator._fail, and change the test to expect the raise.
  - **F1.2** Treat the prefix property as an invariant of FrameAcquisitionFuture: drop the fallback and the test, and keep only `_finish()`.

### F2. Settled frame times depend on a second copy of frameTimes()' rules, and nothing checks that the two agree

- **Where:** acq4/devices/Camera/Camera.py:831-849 (_preciseTimingApplies, _settledFrameCount), 865-903 (_ExposureEdges), 949-952 (_isPrefixOf), 1036-1090 (_computeFrameTimes)
- **Scope:** in-diff
- **Problem:** Whether a settled frame's time is final depends on two pieces matching `_computeFrameTimes()`: `_ExposureEdges`, which redoes the on-edge rule, the >0.5 threshold and the triggerProtocol sample-0 special case, and `_preciseTimingApplies()`, which redoes the precise-branch condition. These are separate code paths. At run time `_isPrefixOf()` compares frame identity only, not times. If someone later changes how frameTimes() maps pulses to frames, partial times will quietly differ from stored times, which is the one thing "settled means final" forbids. The docstring makes this worse. It says `_ExposureEdges` "Uses CameraTaskResult.frameTimes()' edge rule ... (an off-edge, less by more than 0.5)", but frameTimes() uses `exd < 0.5` for off-edges (line 1048), which matches every non-rising sample. So the comment's claim is false. The off-edge requirement itself is not needed for final times: frame i's time is onTimes[i], and an on-edge at sample k is final once samples k-1 and k have settled. Waiting for the falling edge adds the incremental last-off state and delays every frame by one exposure length. settleSpecs() (line 826) also leaves that delay out of the lag it reports. The simplest version that meets the intent would pull the on-edge detection out of `_computeFrameTimes()` into one helper, and then settle `min(nArrived, number of on-edges in the settled prefix)` with that same helper.
- **Importance:** 3. A drift hazard in the property the feature promises, plus an inaccurate comment and avoidable lag. Today's behavior is correct.
- **Action:** fix
- **Solutions:**
  - **F2.1** Move the on-edge detection (int32 cast, `exd > 0.5`, triggerProtocol sample 0) into one function. Call it from `_computeFrameTimes()` and from the settled-frame count, and count settled on-edges only (no off-edge state). Rescanning `ex[:nSettled]` on each partial is cheap at these sizes. Otherwise keep only an incremental on-edge list.
  - **F2.2** At minimum, correct the `_ExposureEdges` docstring so it no longer claims to use frameTimes()' off-edge rule. Make settleSpecs' frames delay include the exposure length that the off-edge wait adds.

### F3. A DAQ getResult() failure now leaves the camera acquiring and unrestored

- **Where:** acq4/devices/Camera/Camera.py:766-790
- **Scope:** in-diff
- **Problem:** CameraTask.getResult() calls DAQGenericTask.getResult() first. That call now raises RuntimeError on purpose when settled values or layout disagree, or when a chunk listener holds the result for more than 2 s. When it raises, `_future.stop()` never runs, so the frame monitor keeps collecting until its 10 s timeout fails it. The `_dev_needs_restart` / `_dev_was_running` stop-and-restart is skipped too, so a camera that stop() halted for the task stays stopped, and `_resultComplete` stays False. The DAQ-first ordering existed before this change, but the change adds new raise paths through it that are meant to fire.
- **Importance:** 3. The loud-failure paths are meant to fire, and when they do, the camera is left in a wrong state on top of the reported error.
- **Action:** fix
- **Solutions:**
  - **F3.1** Run the future stop and the camera stop/restart in a `finally` (or before calling DAQGenericTask.getResult()), so the device is restored whether or not the DAQ result can be completed.

### F4. The partialResult() docstring misstates when partials happen, and settleSpecs promises updates that may never come

- **Where:** acq4/devices/Camera/Camera.py:793-798, 827-828
- **Scope:** in-diff
- **Problem:** The docstring says "there are no partials unless the task records buffered DAQ channels". But Manager.Task.emitPartialResults() calls partialResult() on every device task whenever any DAQ device task emits a chunk. So a camera with no DAQ channels of its own does get partials (test_no_daq_channels_settles_every_arrived_frame relies on this). The opposite case is the real gap: when no device in the task produces chunks, settleSpecs still reports `frames` as SettleSpec(0.0, "camera timestamps"). The TaskRunner `!` report then says frames update with no lag, yet none ever arrive.
- **Importance:** 2. A misleading comment, plus a wrong "will update" claim in one edge case.
- **Action:** fix
- **Solutions:**
  - **F4.1** Rewrite the docstring to say partials are polled whenever any DAQ device in the task delivers a chunk.
  - **F4.2** Optionally report frames as not updating (math.inf, with a reason) when the camera knows the task has no buffered DAQ channels, or leave that to the Manager-level report.

### F5. Fixed-count acquisitions are detected by duck-typing the future

- **Where:** acq4/devices/Camera/Camera.py:809-811
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` decides "fixed-count, no frames until the end" by whether the future happens to have a method. `self.fixedFrameCount is not None` is the explicit signal, and settleSpecs() already uses it for the same decision. The indirect check needs a comment to explain it, and it breaks quietly if the asynch future ever gains a peekAtResult.
- **Importance:** 2. Easy simplification.
- **Action:** fix
- **Solutions:**
  - **F5.1** Use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()` and drop the comment.
