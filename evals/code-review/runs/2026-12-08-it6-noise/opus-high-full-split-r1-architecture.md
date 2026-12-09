# Architecture review: acq4/devices/Camera/Camera.py

Range: `mini-rig` 175c16bf..`claude/partial-task-results` 8fe76c61. Lens: architecture. The review read the camera changes against how they are called (`Manager.Task.emitPartialResults`, `TaskRunner`, `CameraTaskGui.handlePartialResult`) and against what they call (`DAQGenericTask.partialResult`/`getResult`, `ResultAccumulator`, `SettlementMixin`, `FrameAcquisitionFuture`).

### F1. Whether a frame's time is final is decided in CameraTask, but frame timing is computed in CameraTaskResult, so the two have to be kept in step by hand

- **Where:** acq4/devices/Camera/Camera.py:831–862 (`_preciseTimingApplies`, `_settledFrameCount`), 865–905 (`_ExposureEdges`), 1012–1090 (`CameraTaskResult._computeFrameTimes`, especially 1044–1060)
- **Scope:** in-diff
- **Problem:** "Settled means final" holds for camera frames only if `CameraTask` predicts exactly what `CameraTaskResult.frameTimes()` will do. The prediction is a second copy of logic that lives in another class:
  - `_preciseTimingApplies` copies the branch condition in `_computeFrameTimes` (the check at 1059 that trigger mode is `Normal` and there is no trigger protocol). Its docstring says outright that it mirrors that method.
  - `_ExposureEdges` is a second, incremental copy of the exposure-edge parsing. Its docstring says it "uses CameraTaskResult.frameTimes()' edge rule", but the two already disagree. `_ExposureEdges` treats a drop of more than 0.5 as an off-edge (`exd < -0.5`, line 895). `frameTimes` uses `exd < 0.5` (line 1048), which also counts every flat sample.

  Nothing links the copies. The only guard is the oracle test `test_partial_frame_times_are_final_times`, and it covers only the cases it enumerates. Two edits could each break the guarantee without any error:
  - Someone fills in the `pass` branch, whose comment invites a "good guess about frame times" in Normal mode.
  - Someone fixes the off-edge rule in `frameTimes`.

  In either case, frames that were published as settled would get different times in the final result. Today, whoever changes how camera frames are timed has to know that a separate class in the same file predicts that timing.
- **Importance:** 3. The settlement guarantee for camera frames rests on code duplicated across two classes, and the copies have already drifted apart.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the decision of how many frames have final times into `CameraTaskResult` (for example `result._settledFrameCount(daqResult, nArrived)`), next to `_computeFrameTimes`. Both should get the trigger-mode decision from one helper.
  - **F1.2** Share one edge-detection routine. Either `frameTimes` gets its on/off indices from an `_ExposureEdges` run over the whole row, or both call a common function. Then fix or delete the docstring claim that the rules are the same.

### F2. The camera has its own version of the rule that the partial result is the final result, and on a mismatch it quietly returns a different object instead of failing loudly

- **Where:** acq4/devices/Camera/Camera.py:764–791 (`getResult`), 933–961 (`_updatePartial`, `_isPrefixOf`, `_finish`)
- **Scope:** in-diff
- **Problem:** DAQ device tasks get this rule from `ResultAccumulator`:
  - getResult completes the same object.
  - It logs and raises `RuntimeError` if the layout or settled values disagree.
  - It gives up after a bounded wait (`_FINISH_LOCK_TIMEOUT`) if a listener holds the result.

  `CameraTask` builds its own version from `_partialLock`, a non-blocking acquire, a `tryLock` on `CameraTaskResult.lock`, and `_isPrefixOf`. Its policy differs:
  - If the final frames do not extend the published ones, it logs a warning and returns a new `CameraTaskResult` (tested by `test_final_frames_that_do_not_extend_the_partial_give_a_new_object`).
  - `_finish` waits on `result.lock` with no timeout.

  The stated intent says getResult "logs and raises instead of returning a different object". Consumers that held the live object get no error and are left holding a stale one with `isComplete() == False`. Examples are `Task.addPartialResultHandler` callers, analysis modules fed through `newPartialFrame`, and `CameraTaskGui`, which tracks partials by `id(result)`. The rule now lives in two places with two failure policies, so anyone changing it (for example the failure behaviour) has to find and change both.
- **Importance:** 3. A device breaks the shared contract that its consumers rely on, and the break is hidden behind a warning.
- **Action:** fix
- **Solutions:**
  - **F2.1** When the prefix check fails, log an error and raise, as `ResultAccumulator._fail` does, and put the same kind of timeout on `result.lock` in `_finish`. Update the test to expect the raise.
  - **F2.2** If a fallback object really is wanted for cameras, write that exception into the contract (`DeviceTask.partialResult` docstring and the PR description) so consumers know identity can break.

### F3. Fixed-count mode is detected by checking whether the future has `peekAtResult`, while `settleSpecs` checks `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:808–812 (`partialResult`), 818–829 (`settleSpecs`)
- **Scope:** in-diff
- **Problem:** Whether frames can arrive mid-run is one fact, but the code records it twice:
  - `settleSpecs` checks `self.fixedFrameCount is not None`.
  - `partialResult` calls `getattr(self._future, "peekAtResult", None)`, which depends on `start()` happening to store an `asynch(...)` future without that method in fixed-count mode.

  If someone renames `FrameAcquisitionFuture.peekAtResult`, wraps the future, or gives the asynch future a `peekAtResult`, camera partials change without any error. The likely result is that frames silently stop updating, while `settleSpecs` still says they update. `MockCamera` also calls `peekAtResult`, so the method name is now an informal interface that nothing declares.
- **Importance:** 2. The fix is small and removes coupling to the concrete type of the future.
- **Action:** fix
- **Solutions:**
  - **F3.1** Branch on `self.fixedFrameCount is None`, the same test `settleSpecs` uses, and call `self._future.peekAtResult()` directly in that branch.

### F4. The camera's partial-result state is created once in `__init__`, while the DAQ state it builds on is reset on every `configure()`

- **Where:** acq4/devices/Camera/Camera.py:629–632 (`__init__`), 646–729 (`configure`)
- **Scope:** in-diff
- **Problem:** `DAQGenericTask.configure()` calls `self._resultAcc.reset()`, so a `Manager.Task` that is executed again starts with a clean DAQ result. `Task.execute` reconfigures the same device tasks and also resets its own partial-result state each run.

  `CameraTask` adds `_resultComplete` and `_exposureEdges` as per-object state and never resets them. On a re-execution:
  - `partialResult()` returns the previous run's completed object.
  - `getResult()` skips building a new result.
  - `_ExposureEdges` keeps its scan position from the old run.

  The caching of `resultObj` was already there before this change, but the change adds more per-run state in the same place. Within one object, the camera half now has a different reset lifecycle from the DAQ half, so future additions of per-run state have to work out which convention applies.
- **Importance:** 2. It is a lifecycle mismatch inside one class, and re-executing a camera Task is probably rare.
- **Action:** fix
- **Solutions:**
  - **F4.1** In `CameraTask.configure()`, next to the `DAQGenericTask.configure(self)` call, reset `resultObj`, `_resultComplete` and `_exposureEdges` under `_partialLock`.

### F5. Camera partials are only delivered when a DAQ chunk arrives, but the camera's `settleSpecs` advertises frames that settle immediately

- **Where:** acq4/devices/Camera/Camera.py:793–829 (`partialResult` docstring, `settleSpecs`)
- **Scope:** in-diff
- **Problem:** The only thing that triggers partial emission is the DAQ reader thread (`Manager.Task.emitPartialResults`, called from DAQ chunk listeners). The camera produces frames on its own thread, but it can only publish them when some DAQ task in the same Task reads a chunk.

  In camera-timestamp mode, `settleSpecs` returns `SettleSpec(0.0, "camera timestamps")` (`updates == True`). If no device in the Task buffers DAQ channels, no partial ever arrives, and the TaskRunner `!` report says nothing because it trusts the spec. The `partialResult` docstring admits the dependency, but the spec does not reflect it. Since emission belongs to the DAQ side, a frame-driven device cannot drive its own updates and cannot honestly describe when they will come.
- **Importance:** 2. This is a known limit in the stated intent, but the camera's own declaration hides it from the user-facing report.
- **Action:** log_friction
- **Solutions:**
  - **F5.1** At the Task level (outside this file), mark specs as not updating when the Task has no buffered DAQ channels, or record the dependency in the `SettleSpec` reason so the report shows it.
  - **F5.2** Longer term, let non-DAQ producers request an emission (for example a `Task.requestPartialEmit()` the camera calls when a frame settles) so emission is no longer tied to the DAQ reader.
