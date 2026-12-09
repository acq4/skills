# Architecture review: acq4/devices/Camera/Camera.py

Change: `mini-rig` 175c16bf4865 .. `claude/partial-task-results` 8fe76c61063b. Lens: architecture. Line numbers refer to the head commit.

### F1. Two classes each hold a copy of frameTimes' timing rule, and they must agree for settled frames to be final

- **Where:** acq4/devices/Camera/Camera.py:831–837, 839–850, 865–903 (the settle rule); 1028–1092 (`_computeFrameTimes`, the rule it copies); 775–785, 949–952 (the check at the end); acq4/devices/Camera/tests/camera_fakes.py:146–157
- **Scope:** in-diff
- **Problem:** The camera's main promise, that a settled frame's time is already its final time, depends on two pieces of code in two classes agreeing. `CameraTask._preciseTimingApplies`, `_settledFrameCount` and `_ExposureEdges` decide how many frames are settled. `CameraTaskResult._computeFrameTimes` decides what their times are. Two parts of the rule are written twice:
  - the trigger predicate (831–837, and its inverse at 1057–1059);
  - the edge rule (885–897 against 1037–1049).

  The copies already differ:
  - `_ExposureEdges`' docstring says it uses frameTimes' off-edge rule ("less by more than 0.5"), but frameTimes uses `exd < 0.5` (1048). This is harmless today only because frameTimes' off-times feed `txLen`/`expLen`, and nothing reads those.
  - `_preciseTimingApplies` predicts which branch frameTimes will take by looking at the command. frameTimes actually picks the branch from the data (`elif len(onTimes) > 0`, 1065). So a triggered camera whose exposure row has no pulses holds back every frame until the end, even though its final times are plain camera timestamps. Meanwhile settleSpecs reports a finite delay for those frames.

  Nothing checks that the copies agree. `getResult` compares frame identity only (`_isPrefixOf`), never frame times. The DAQ side's `ResultAccumulator._finish` does compare settled values with the final data. frameTimes also has a stub branch that invites future work (1057–1063: Normal mode using the exposure trace). If someone fills it in, Normal-mode frames, which settle as soon as they arrive (841–842), would publish times that change at the end. Nothing would raise an error. The only test that compares partial and final times (`test_partial_frame_times_are_final_times`) covers PRECISE mode only.

  Cost: anyone who changes camera frame timing has to know that a second copy of the rule lives in CameraTask. The tests show the rule sits in the wrong class: to reach it they overwrite CameraTask's private fields (`_resultAcc`, `_future`, `bufferedChannels`, `_dev_was_running`).
- **Importance:** 4 — the camera's half of the PR's main guarantee (settled values are final) depends on two copies of one rule agreeing, and nothing checks that they do.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the edge scan onto `CameraTaskResult`. Keep one incremental `_ExposureEdges` there, fed from `daqResult.settlement()['exposure']`. Build frameTimes' `onTimes` from its on-edges, and take the settled-frame count from the same object. Use one predicate that both share for "times come from the exposure trace". The final set of on-edges is unchanged, so final times stay bit-identical to the legacy result.
  - **F1.2** If the split stays: have both sides call one shared trigger predicate, extend `test_partial_frame_times_are_final_times` to NORMAL and TRIGGER_PROTOCOL, and correct the off-edge claim in `_ExposureEdges`' docstring.

### F2. The camera handles a partial/final mismatch the opposite way from the DAQ side: it warns and returns a new object instead of raising

- **Where:** acq4/devices/Camera/Camera.py:775–785, 954–961; acq4/devices/DAQGeneric/resultAccumulator.py:190–207; acq4/devices/Device.py:454–460; acq4/Manager.py:1341–1350; acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** Suppose the final frames do not extend the frames already published. `CameraTask.getResult` then logs a warning and returns a new `CameraTaskResult`. `ResultAccumulator` logs an error and raises in the same situation, and the PR description states that as the rule ("raises instead of returning a different object"). `TaskGui.handlePartialResult`, `Task.addPartialResultHandler` and `AnalysisModule.newPartialFrame` all promise consumers that the partial object is the object they will receive at the end. A consumer that keeps the partial, as those docs invite, ends up holding an object whose `settlement()` says N frames are final, while different data was stored.

  The two sides also wait differently. `ResultAccumulator` bounds its wait on a busy result (2 s, then raise). `CameraTaskResult._finish` waits on `self.lock` with no limit while holding `_partialLock`, and Manager.Task holds `taskLock` around the whole call.

  So the partial-to-final protocol is written twice: once in `ResultAccumulator`, and once inline in `CameraTask`/`CameraTaskResult` (same object, settled values never rewritten, prefix check, completion flag, its own lock). The two copies have opposite failure policies, and the test at 310–318 locks the difference in. Any change to that policy has to be made in both places. That includes the early-stop-on-partial feature the PR anticipates.
- **Importance:** 3 — two producers in one framework have opposite contracts for the same failure, which contradicts the stated intent and the docs consumers read.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Do what `ResultAccumulator` does: log an error and raise `RuntimeError`, and give `_finish` a bounded lock wait.
  - **F2.2** If returning the data is the intended camera policy, write the exception into the `DeviceTask.partialResult` and `addPartialResultHandler` contracts, and mark the abandoned partial (for example, stop it reporting frames as settled) so consumers can tell.

### F3. The camera promises frame updates that depend on a DAQ chunk driver it does not control

- **Where:** acq4/devices/Camera/Camera.py:818–829 (`settleSpecs`), 794–798 (the docstring that admits the limit); acq4/Manager.py:1366–1380; acq4/devices/NiDAQ/nidaq.py:255–268, 292; acq4/modules/TaskRunner/TaskRunner.py:45–47
- **Scope:** in-diff
- **Problem:** Camera partials exist only when a NiDAQ task in the same run calls `Task.emitPartialResults` from its reader thread. A camera task with no buffered DAQ inputs, in a protocol with no other DAQ device, never gets one. Its `settleSpecs` still declares `frames: SettleSpec(0.0, "camera timestamps")`. TaskRunner's report therefore sees every component as updating and keeps the `!` button hidden. The user turns on "Update every" and gets no live image and no explanation. The camera cannot fix this alone, because whether its frames update depends on the other devices in the task. Only `Manager.Task` can know whether any device will drive emissions, and it just concatenates the device specs. NiDAQ declares `''` only when *it* cannot chunk, so nothing reports the case where no driver exists at all. Every future non-DAQ producer will have to guess the same way.
- **Importance:** 3 — the warning UI exists to report exactly this case, and here it says nothing.
- **Action:** fix
- **Solutions:**
  - **F3.1** Have `Manager.Task.settleSpecs` add a task-level `''` entry, `SettleSpec(math.inf, "no buffered DAQ input drives partial results")`, when no device task will emit. One way: a `DeviceTask` hook that returns true for NiDAQ tasks with a chunk handler.

### F4. Camera `settleSpecs` names components that its result's `settlement()` does not have

- **Where:** acq4/devices/Camera/Camera.py:818–829 against 906–925; acq4/util/partial_results.py:36; acq4/devices/Device.py:331–336; acq4/devices/Camera/taskGUI.py:117–125
- **Scope:** in-diff
- **Problem:** `CameraTask.settleSpecs` returns the DAQ channel components (for example `exposure`, `trigger`) plus `frames`. `CameraTaskResult.settlement()` has only `frames`; the channel counts live on `result.daqResult().settlement()`. Any consumer that matches spec components to settled counts has to special-case cameras, as the camera dock already does. No generic consumer does this matching today, so the cost falls on the next one.
- **Importance:** 2 — a mismatched interface with an easy fix and no current victim.
- **Action:** fix
- **Solutions:**
  - **F4.1** Override `settlement()` on `CameraTaskResult` to merge `daqResult().settlement()` with `frames`, or document in `DeviceTask.settleSpecs` that a component may be settled on a nested result.

### F5. CameraTask's per-run partial state is not reset along with its DAQ half

- **Where:** acq4/devices/Camera/Camera.py:629–633, 646–717, 799–808, 845–847; acq4/devices/DAQGeneric/DAQGeneric.py:297
- **Scope:** in-diff
- **Problem:** `DAQGenericTask.configure` now resets its `ResultAccumulator` at the start of each run. This is needed because TestPulse re-executes a cached Task. `CameraTask` keeps `resultObj`, `_resultComplete` and `_exposureEdges` for the life of the object. If a camera task were re-executed, `partialResult()` and `getResult()` would return the previous run's completed result. `_exposureEdges` would also keep scanning a newly allocated DAQ array from the previous run's row and offset. The stale `resultObj` predates the change. What is new is extra per-object state, and one task's lifecycle split in two. No caller re-executes camera tasks today.
- **Importance:** 2 — a latent lifecycle split with an obvious fix.
- **Action:** fix
- **Solutions:**
  - **F5.1** Reset `resultObj`, `_resultComplete` and `_exposureEdges` in `CameraTask.configure` while holding `_partialLock`, next to the inherited accumulator reset.

### F6. partialResult works out the acquisition mode by probing the future for `peekAtResult`

- **Where:** acq4/devices/Camera/Camera.py:809–811 against 821–822
- **Scope:** in-diff
- **Problem:** `partialResult` decides "fixed frame count, no frames until the end" with `getattr(self._future, "peekAtResult", None)`. `settleSpecs` decides the same thing from `self.fixedFrameCount`. If the fixed-count future ever gains `peekAtResult` (for example, a driver that streams frames), partials would publish frames while the report still says "no updates until the task ends".
- **Importance:** 2 — one decision is made from two different signals, and the fix is one line.
- **Action:** fix
- **Solutions:**
  - **F6.1** `arrived = self._future.peekAtResult() if self.fixedFrameCount is None else []`.

### F7. The camera is only restarted if result assembly succeeds

- **Where:** acq4/devices/Camera/Camera.py:766–790; acq4/devices/DAQGeneric/resultAccumulator.py:190–207; acq4/Manager.py:1301–1312
- **Scope:** in-diff
- **Problem:** `CameraTask.getResult` puts the camera back in its previous run state (786–790) only after `DAQGenericTask.getResult` and frame collection succeed. `ResultAccumulator` now raises on purpose when the result is inconsistent. `Manager.Task.stop` logs that error and stores `None`, and the camera is left stopped (live view off) with `_dev_needs_restart` still set. So the DAQ layer's consistency policy now decides whether the camera device gets restored. Other `getData` errors already had this effect; the change adds new deliberate raise paths.
- **Importance:** 2 — a rare path, but device-state cleanup should not depend on result checks succeeding.
- **Action:** fix
- **Solutions:**
  - **F7.1** Move the camera stop/restart block into a `finally` around result assembly in `getResult`.
