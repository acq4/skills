# Architecture review: acq4/devices/Camera/Camera.py

Range: mini-rig 175c16bf..claude/partial-task-results 8fe76c61. Lens: architecture. Callers and callees read for context: `acq4/util/partial_results.py`, `acq4/devices/DAQGeneric/resultAccumulator.py`, `DAQGeneric.py` (`getResult`/`partialResult`), `Manager.Task.emitPartialResults`, `Device.partialResult`, `Camera/taskGUI.py`, and the camera partial-result tests.

### F1. Frame-timing rules now live in three places that must change together

- **Where:** acq4/devices/Camera/Camera.py:831–851 (`_preciseTimingApplies`, `_settledFrameCount` on `CameraTask`), 865–903 (`_ExposureEdges`), 1012–1092 (`CameraTaskResult._computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** A frame counts as "settled" only if its time is final. Which frames those are depends on how `frameTimes()` derives times, but that rule is now written three times:
  - `_computeFrameTimes` works out the edges and the precise/approximate decision from the whole exposure row.
  - `_ExposureEdges` re-implements the edge rule incrementally. Its docstring says it "Uses CameraTaskResult.frameTimes()' edge rule".
  - `_preciseTimingApplies` re-states when `frameTimes()` uses the exposure channel. It checks `bufferedChannels` where `frameTimes()` checks `daqResult.hasColumn`, and it leaves out the `len(onTimes) > 0` branch.

  The copies already differ. `frameTimes()` finds off-edges with `exd < 0.5` (line 1048), but `_ExposureEdges` uses `exd < -0.5` (line 895). Today that does no harm, because `frameTimes()` only uses off-edges for `txLen`/`expLen`, which nothing reads. But the "same rule" claim is false, and that shows the risk. Anyone who changes how frame times are computed (fixes that off-edge rule, changes the trigger conditions, adds a frame-drop correction) must update the task-side settle logic in step. Otherwise frames get published as settled with times that the final computation then changes. That quietly breaks "settled means final" for the camera. Nothing at run time catches it: `getResult()` only checks that frames are identical (`_isPrefixOf`) and never compares times. The only guards are the from-scratch oracle tests (`test_settled_frames_follow_complete_pulses_across_chunks`, `test_partial_frame_times_are_final_times`). The rule is also split between two classes: settledness is decided on `CameraTask`, but the times it vouches for belong to `CameraTaskResult`.
- **Importance:** 3 — the copies already disagree, and only tests keep them in step. A timing change is likely, and the camera has not been run on hardware.
- **Action:** fix
- **Solutions:**
  - **F1.1** Make `_computeFrameTimes` take its on-edges from one `_ExposureEdges` pass over the full settled row, and let `_settledFrameCount` read the same object. Then one edge rule serves both the partial and the final path.
  - **F1.2** Move `_preciseTimingApplies` onto `CameraTaskResult` (or a module-level function that takes `camCmd`) and call it from both `settleSpecs`/`_settledFrameCount` and `_computeFrameTimes`. Then the precise/approximate decision has one owner.
  - **F1.3** At the least, correct the `_ExposureEdges` docstring to name the off-edge difference.

### F2. CameraTask hand-builds its own copy of the result lifecycle, and its failure policy differs from the DAQ one

- **Where:** acq4/devices/Camera/Camera.py:629–632, 764–791 (`getResult`), 793–816 (`partialResult`), 933–960 (`_updatePartial`, `_isPrefixOf`, `_finish`)
- **Scope:** in-diff
- **Problem:** `ResultAccumulator` owns the "partial result is the final result" lifecycle for DAQ tasks: a completion flag, a partial lock, a lock timeout, and a final check that raises. `CameraTask` writes the same lifecycle again with its own `_resultComplete`, `_partialLock`, and a try-lock on the result's `Mutex` in `_updatePartial`. The policies differ:
  - If the final frames don't extend the partial, `getResult()` logs a warning and returns a new object (line 778). The DAQ accumulator, and the PR's own "Loud failures" contract, say `getResult()` "logs and raises instead of returning a different object". Consumers that kept the partial object (the camera dock keys on `id(result)`, TaskRunner handlers, analysis modules) are left with an orphaned object that never completes.
  - `getResult()` waits on the result lock with no limit (`_finish` takes `with self.lock`). The accumulator gives up after `_FINISH_LOCK_TIMEOUT` and raises.
  - `_updatePartial` quietly skips an update whenever any consumer holds the result lock (`asArray`/`asMetaArray`/`frameTimes`). The skip is not reported in `partialResultErrors`, so a busy analysis module can stall `settlement()['frames']` and nobody sees why.

  The cost goes to whoever adds the next device that publishes partials, or changes the contract: the invariant is enforced device by device, so it has to be re-derived and kept matching by hand. The camera warns where the DAQ path raises, and is tested to do so (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`). So the split looks deliberate, but the stated intent does not record it.
- **Importance:** 3 — the cross-device contract has two inconsistent enforcers, and one quietly hands consumers a different object.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Make the camera raise like the accumulator does (log, raise, and apply the same lock timeout in `getResult`), and record skipped partial updates instead of dropping them silently.
  - **F2.2** If a new object is intended for the camera, write it into the `Device.partialResult` docstring and the PR's "Loud failures" section as a per-device exception.
  - **F2.3** Longer term, pull the shared lifecycle (complete flag, partial/finish locking, final check, failure reporting) into `acq4/util/partial_results.py` so both owners use it. Log it as friction if that is out of scope here.

### F3. Fixed-count acquisition is detected two different ways

- **Where:** acq4/devices/Camera/Camera.py:809–811 (`getattr(self._future, "peekAtResult", None)`), 820–821 (`self.fixedFrameCount is not None`)
- **Scope:** in-diff
- **Problem:** `settleSpecs()` declares frames will never update (`math.inf`) when `fixedFrameCount` is set. `partialResult()` reaches the same conclusion by guessing the future's concrete class from whether it has `peekAtResult`. That ties partial publishing to the implementation of `asynch(...)` futures versus `FrameAcquisitionFuture`. If `driverSupportedFixedFrameAcquisition` ever returns a peekable future, or the generic future gains a `peekAtResult`, partials would publish frames the declared `SettleSpec` says cannot settle. The TaskRunner "won't update" report would then contradict the live display.
- **Importance:** 2 — easy, obvious fix: one fact should have one source.
- **Action:** fix
- **Solutions:**
  - **F3.1** In `partialResult`, branch on `self.fixedFrameCount is not None`, as `settleSpecs` does, and call `self._future.peekAtResult()` directly otherwise.

### F4. CameraTaskResult's cache invalidation assumes a new DAQ object each update, but the DAQ result is filled in place

- **Where:** acq4/devices/Camera/Camera.py:938–945 (`changed = daqResult is not self._daqResult`), 1028–1031
- **Scope:** in-diff
- **Problem:** `_updatePartial` clears `_frameTimes`/`_marr`/`_arr` only when the DAQ result's identity changes or frames grow. In this design the DAQ result is the same `TaskResultArray` throughout the run, filled in place under the accumulator's own lock. So the identity test almost never fires. The cached frame times and MetaArray (including `info()`'s `preciseTiming`/`validFrames`) stay valid only because of F1's coupling: settled frames' times never depend on samples that settle later. The cache rule depends on the accumulator's in-place filling and on the settle rule, and says neither.
- **Importance:** 2 — correct today, but it couples the cache to two distant invariants without stating them.
- **Action:** fix
- **Solutions:**
  - **F4.1** Drop the identity test and invalidate only on frame growth, with a one-line comment naming the invariant that makes that enough (settled frame times depend only on settled exposure samples).
