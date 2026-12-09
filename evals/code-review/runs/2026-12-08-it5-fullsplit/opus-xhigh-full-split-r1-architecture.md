# Architecture review: acq4/devices/Camera/Camera.py

Range reviewed: `175c16bf4865ef90eb7ad8f97aedd5739e20091d..8fe76c61063b6a874f7cd31ecf585bdf91723002`. I used the commit given for the base. The local `mini-rig` branch has since moved on to 0aac326b. 175c16bf is both the merge-base and the head's second parent, so the range is unambiguous. Lens: architecture. Line numbers refer to the head.

### F1. Frame settlement restates frameTimes()' timing rules in separate copies, and nothing checks that they agree

- **Where:** acq4/devices/Camera/Camera.py:818–829, 831–851, 865–903, 1008–1092 (off-edge at 1047–1049, precise-mode condition at 1057–1065); acq4/devices/Camera/tests/test_camera_partial_results.py:31–43
- **Scope:** in-diff
- **Problem:** Two different places own the camera's timing. `CameraTask` decides which frame times are final, through `_preciseTimingApplies`, `_settledFrameCount`, `settleSpecs` and the scanner `_ExposureEdges`. `CameraTaskResult._computeFrameTimes` produces the times themselves. Both halves need the precise-mode predicate (triggered or `triggerProtocol`, with exposure recorded) and the on-edge rule (int32 diff > 0.5, plus sample 0 when `triggerProtocol` and the trace starts high). The settlement code restates them instead of sharing them. The test helper `completePulses` is a third copy, and the frozen oracle in `legacy_camera_result.py` is a fourth. `_ExposureEdges`' docstring says it uses frameTimes' edge rule, including "an off-edge, less by more than 0.5". frameTimes actually uses `exd < 0.5`, which counts every sample that doesn't rise. Its `offTimes` feed only `txLen` and `expLen`, and neither is used. So "on-edge followed by an off-edge" is a new rule, and the docstring sends a maintainer to the wrong code. The DAQ side enforces its guarantee: `ResultAccumulator._finish` refuses to complete when a published settled value differs. `CameraTask.getResult` checks only that the frames are the same objects. It never checks frame times. Cost: anyone who edits frameTimes, for example to fill in the `pass` branch at 1057–1063 that the comment invites (Normal-mode frame time guessing), has to know about three other places. If they miss them, partial frame times silently stop matching the final ones. That breaks the PR's "settled means final" guarantee for cameras, and nothing raises.
- **Importance:** 4. The camera's part of the PR's central guarantee rests on copies kept in step by hand, a docstring that points to the wrong rule, and no runtime check.
- **Action:** fix
- **Solutions:**
  - **F1.1** Put on `CameraTaskResult`, next to frameTimes, one function that finds exposure on-edges and decides precise mode. Make both frameTimes and the settled-frame count use it. `CameraTask` keeps only the incremental scan position.
  - **F1.2** At minimum, correct `_ExposureEdges`' docstring to say the off-edge test is its own. Then make `getResult` check that the final `frameTimes()` is precise and has an on-edge for every frame that was published as settled in precise mode, and fail the way `ResultAccumulator` does when it isn't.

### F2. Only the NI-DAQ reader drives partial updates, so the camera declares updates it cannot deliver

- **Where:** acq4/devices/Camera/Camera.py:793–816 (docstring 794–797), 818–829 (line 828); acq4/devices/NiDAQ/nidaq.py:253–292; acq4/drivers/nidaq/SuperTask.py:346; acq4/modules/TaskRunner/TaskRunner.py:33–63
- **Scope:** in-diff (the NiDAQ, SuperTask and TaskRunner parts are outside the paths in scope)
- **Problem:** A partial update happens only when an NI-DAQ device task's chunk handler calls `parentTask().emitPartialResults()`. The reader thread runs only when the SuperTask has input channels (`self._chunkHandler is not None and self.raw`). The camera cannot publish when its frames arrive. Its `settleSpecs` also cannot tell whether anything will drive it: with no exposure channel recorded, it declares `frames: SettleSpec(0.0, "camera timestamps")`. Take a DAQ-triggered camera in a Task that records no DAQ inputs (only the trigger output). It gets no partials. Yet every declared spec "updates", so `partialUpdateReport` returns `''` and the red `!` stays hidden. The user sees no live image and no explanation. The partialResult docstring ("unless the task records buffered DAQ channels") is also misleading. What drives updates is recorded inputs on any device in the parent Task, not this camera task's channels. Cost: the camera's live behaviour depends on what else is in the protocol. Anyone adding a producer that isn't a DAQ (camera-only live view, Laser, stages) has to piggyback on DAQ chunks and reason about another device's reader thread.
- **Importance:** 3. Updates fail silently in a plausible configuration, and the status report contradicts the stated limit. The coupling crosses device boundaries.
- **Action:** log_friction
- **Solutions:**
  - **F2.1** Log the friction: `NiDAQTask._onChunk` owns the emission cadence, so producers that aren't DAQs can only piggyback.
  - **F2.2** Smallest fix outside Camera.py: when no device in the Task will run a chunk reader, have `Manager.Task.settleSpecs` (or the NiDAQ task) add a non-updating `''` spec, so the `!` report explains why nothing arrives.
  - **F2.3** Longer term: let `Manager.Task` own the cadence, calling `partialResult()` every `updateInterval` or when a device signals new data, so the camera can publish when frames arrive.

### F3. Requiring the partial and final camera results to be the same object forces locking and reconciliation that gain the camera nothing

- **Where:** acq4/devices/Camera/Camera.py:629–631, 764–791, 793–816, 913–961, 1008–1010; acq4/devices/Device.py (`DeviceTask.partialResult`, `TaskGui.handlePartialResult` docstrings)
- **Scope:** in-diff
- **Problem:** "The partial result is the final result" makes sense for `TaskResultArray`: a preallocated buffer filled in place, with no copy. For the camera, frames are references, and `peekAtResult()` already copies the frame list on every emit. `_updatePartial` then swaps that copy in and clears every cache. So the in-place object already costs what a snapshot would, and it adds all of this on top:
  - a non-blocking `_partialLock`
  - `_resultComplete`
  - `tryLock` on the public `result.lock`. A consumer holding that lock, such as `asMetaArray()` concatenating every frame, silently stalls settlement.
  - `_isPrefixOf` and `_finish`
  - a `complete=` constructor flag
  - frameTimes split into a locked wrapper and `_computeFrameTimes`
  - a reconcile block where getResult used to construct the result in one line

  No consumer relies on identity: I checked the TaskRunner, `AnalysisModule.newPartialFrame` and the device docks. The camera dock keys on `(id(result), settled count)` and resets in `handleResult`. Cost: every later change to `CameraTaskResult` has to reason about the reader thread mutating it in place while GUI-thread consumers read it.
- **Importance:** 3. A real chunk of machinery comes from a contract that helps the DAQ results but not the camera.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Ask whether the camera may return a fresh incomplete `CameraTaskResult(settled frames, live daqResult)` on each emit. That means relaxing "same object" to "same settled values" for this device in the `DeviceTask.partialResult` and `TaskGui.handlePartialResult` docstrings. It deletes `_updatePartial`, `_isPrefixOf`, `_finish` and the lock split, and restores getResult's one-line construction.
  - **F3.2** Keep identity for consistency across devices, and document on `CameraTaskResult.lock` that a consumer holding it defers settlement.

### F4. When the final frames don't extend the partial, the camera warns and returns a different object; the DAQ path raises

- **Where:** acq4/devices/Camera/Camera.py:775–785, 949–952, 1368–1369; acq4/devices/DAQGeneric/resultAccumulator.py:173–175, 201–207; acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** The stated intent ("logs and raises instead of returning a different object") describes what `ResultAccumulator` does. `CameraTask.getResult` instead logs a warning and returns a new object. Anyone holding the published partial is left with an object whose `isComplete()` stays False forever. Two device tasks implement the same `DeviceTask.partialResult` contract with opposite failure policies, so a consumer cannot count on either. The check itself (`a is b` on every frame) assumes that `peekAtResult()` and `wait()` hand out the same Frame objects in the same order. That holds for today's append-only `FrameAcquisitionFuture._frames`, but its interface doesn't promise it. With the current futures the branch is unreachable: the test reaches it only by reassigning `future._frames`.
- **Importance:** 3. This contradicts the PR's stated failure policy and lets the contract vary from one device to the next.
- **Action:** fix
- **Solutions:**
  - **F4.1** Fail the way `ResultAccumulator` does: log an error and raise `RuntimeError`. Also state on `FrameAcquisitionFuture.peekAtResult` that it returns a prefix of `wait()`'s frames, so the identity check rests on a promise the interface makes.
  - **F4.2** If F3.1 is adopted, drop the branch.

### F5. Camera cleanup in getResult is skipped when the DAQ result's new loud-failure checks raise

- **Where:** acq4/devices/Camera/Camera.py:764–791 (line 767 runs before 772 and 786–790); acq4/Manager.py:1306–1312
- **Scope:** in-diff
- **Problem:** `getResult` assembles the DAQ result first. Only after that does it stop the frame future and restore the camera's run state. This PR makes `DAQGenericTask.getResult` raise by design: `ResultAccumulator._fail` fires on a settled-value or layout mismatch, or after a 2 s lock timeout. `Manager.Task.stop` catches the exception per device. When it does, `_future.stop()` has been skipped, and the camera stays in whatever state the task put it in. If the task needed a restart, the camera is left stopped. If the camera wasn't running before the task, it is left running. Cost: the DAQ layer's consistency policy now decides whether the camera device is put back, which couples two responsibilities that used to be independent.
- **Importance:** 2. This only happens on a failure path the PR treats as should-never-happen, but the camera's wrong state lasts beyond the task.
- **Action:** fix
- **Solutions:**
  - **F5.1** Stop the frame future and restore the camera in a `finally` around the result assembly.

### F6. partialResult detects fixed-count acquisition by probing the future for a method

- **Where:** acq4/devices/Camera/Camera.py:809–811, 820–821
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` tells the `asynch(driverSupportedFixedFrameAcquisition)` task apart from a `FrameAcquisitionFuture`. `settleSpecs` expresses the same fact as `self.fixedFrameCount is not None`. That is two encodings of one fact. If the future types change, for example a fixed count acquired through `FrameAcquisitionFuture`, `partialResult` and `settleSpecs` disagree about whether frames settle during the run.
- **Importance:** 2. The fix is easy and obvious.
- **Action:** fix
- **Solutions:**
  - **F6.1** Branch on `self.fixedFrameCount is not None`, as `settleSpecs` does, and call `self._future.peekAtResult()` directly.
