# Architecture review: acq4/devices/Camera/Camera.py

Change: `mini-rig` 175c16bf4865 .. `claude/partial-task-results` 8fe76c61063b. Paths in scope: `acq4/devices/Camera/Camera.py`. To see how the camera code is called and what it calls, I also read `acq4/util/partial_results.py`, `acq4/devices/DAQGeneric/resultAccumulator.py`, `acq4/Manager.py` (`Task.emitPartialResults` / `settleSpecs`), `acq4/devices/NiDAQ/nidaq.py`, `acq4/drivers/nidaq/SuperTask.py`, `acq4/devices/Camera/taskGUI.py`, `acq4/modules/TaskRunner/TaskRunner.py` and `acq4/devices/Camera/tests/test_camera_partial_results.py`.

### F1. The settled-frame rule is a hand-kept second copy of frameTimes()' timing rule, in another class

- **Where:** acq4/devices/Camera/Camera.py:831–851 (`CameraTask._preciseTimingApplies`, `_settledFrameCount`), 865–903 (`_ExposureEdges`), checked against 1012–1085 (`CameraTaskResult._computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `CameraTask` decides when a frame's time is final by restating what `CameraTaskResult._computeFrameTimes()` does:
  - `_preciseTimingApplies` repeats the branch condition that makes times precise: trigger mode or `triggerProtocol`, plus an exposure channel. It even asks the second half differently: `"exposure" in self.bufferedChannels` here, `daqResult.hasColumn("Channel", "exposure")` in `_computeFrameTimes`.
  - `_ExposureEdges` re-implements the on-edge rule, including the `triggerProtocol` case where sample 0 counts as an edge.
  
  Its docstring says it "Uses CameraTaskResult.frameTimes()' edge rule", but the two have already drifted. `_ExposureEdges` takes an off-edge as `exd < -0.5` (line 895); frameTimes uses `exd < 0.5` (line 1048). This does no harm yet, because frameTimes' off-times only feed `txLen`/`expLen`, which nothing uses. It does show that the two copies stay in step only by hand.
  
  Nothing in `getResult()` would notice a divergence. `_isPrefixOf` checks only that the frame objects are the same, not that their published times survived.
  
  The cost lands on whoever next changes frameTimes(). The code itself invites one such change: the empty Normal-mode branch at 1058–1064, which asks whether frame times can be guessed without a trigger. That person has to find and mirror two places in `CameraTask`. If they miss them, camera partials publish "settled" frame times that the final result then rewrites. That silently breaks the PR's "settled means final" promise for docks and `AnalysisModule.newPartialFrame` consumers. The tests hold a third copy of the rule (`completePulses` in test_camera_partial_results.py), which would drift along with it.
- **Importance:** 4 — the feature's central promise depends on two classes being kept in sync by hand, and the next obvious edit to frameTimes() breaks it without any error.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the settle rule onto `CameraTaskResult`, next to frameTimes(). Use one predicate ("times come from the exposure channel") and one on-edge helper. `_computeFrameTimes` applies the helper to the whole row; `_ExposureEdges` applies it chunk by chunk, carrying the last sample over. Then a change to the rule changes both paths.
  - **F1.2** Also make drift loud. In `getResult()`, compare the times of the settled frames, taken from `_ExposureEdges`' on-edge sample indices, with the final `frameTimes()[:n]`. On a mismatch, log and raise, as `ResultAccumulator` does for DAQ values.

### F2. Camera re-implements the live-result lifecycle with a different lock protocol and the opposite failure policy

- **Where:** acq4/devices/Camera/Camera.py:764–816 (`getResult`, `partialResult`), 933–961 (`_updatePartial`, `_isPrefixOf`, `_finish`); compare acq4/devices/DAQGeneric/resultAccumulator.py:84–215
- **Scope:** in-diff
- **Problem:** The rule "partialResult() returns the object getResult() will return, and a mismatch fails loudly" is enforced by two unrelated implementations.
  
  `ResultAccumulator` (DAQ devices):
  - a private `_lock`;
  - finishing waits at most `_FINISH_LOCK_TIMEOUT`, then raises;
  - a mismatch calls `logger.error` and raises `RuntimeError`. This matches the stated intent: "logs and raises instead of returning a different object".
  
  `CameraTask`:
  - `_partialLock`, which readers take without blocking and `getResult()` takes blocking;
  - a double-checked `_resultComplete` flag;
  - producer updates that `tryLock` the result's public `lock` and skip the update if it is held. Consumers take that same lock in `asArray`, `asMetaArray` and `frameTimes`;
  - `_finish` waits on that lock with no time limit;
  - when the final frames do not extend the partial ones, it logs a *warning* and returns a *new* object. `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` pins this behaviour.
  
  Anyone holding the partial then has an object that never completes. The camera dock keys on `id(result)`, and `Task.addPartialResultHandler` tells handlers it is the live object `getResult()` will return.
  
  Costs:
  - Anyone changing the partial-result contract (timeouts, raise or warn, what completion means) has to change and test two designs.
  - Consumers get different failure behaviour depending on the device.
  - The camera result's lock now serves both as the producer's back-off signal and as the consumers' consistency lock, so any consumer holding it delays `getResult()` for as long as it holds it.
- **Importance:** 3 — the policies diverge, against the PR's stated contract, but the mismatch path is unlikely to trigger, since partial and final frames come from the same future.
- **Action:** fix
- **Solutions:**
  - **F2.1** Bring the camera in line with the documented policy. When the final frames do not extend the partial ones, log an error and raise `RuntimeError`, as `ResultAccumulator._fail` does. Guard `_updatePartial`/`_finish` with a private producer lock and give the finish a bounded wait, instead of using the consumer-facing `CameraTaskResult.lock`.
  - **F2.2** If a third device needs live results, extract the allocate-once / complete-once / fail-loudly core of `ResultAccumulator` into a small helper that all of them use. With two users that is premature; log it as friction for now.

### F3. Camera says its frames update during the run, but whether any partial arrives depends on other devices' DAQ readers

- **Where:** acq4/devices/Camera/Camera.py:818–829 (`settleSpecs`, especially line 828), 793–797 (`partialResult` docstring); acq4/drivers/nidaq/SuperTask.py:346 (the reader thread starts only when there are input channels); acq4/Manager.py `Task.settleSpecs`; acq4/modules/TaskRunner/TaskRunner.py:33–64 (`partialUpdateReport`)
- **Scope:** in-diff
- **Problem:** Only `Task.emitPartialResults()` ever pulls `CameraTask.partialResult()`. That runs only on a NI-DAQ reader thread, and the thread exists only when some device in the task records a buffered input (`self.raw` holds input tasks only). The camera's docstring says this, but its `settleSpecs()` cannot express it. In Normal trigger mode, or without an exposure channel, it reports `frames: SettleSpec(0.0, "camera timestamps")`.
  
  Take a task with `updateInterval` set whose DAQ only drives outputs (LED or stimulus waveforms), or that has no DAQ device at all. No partial ever arrives, and the camera dock never updates live. Yet the NiDAQ task reports `{}`, and `partialUpdateReport()` shows no red `!`, because every declared spec says it updates.
  
  Whether partials arrive at all is a property of the whole task, not of one device's spec. As it stands, the camera (and any future device that is not DAQ-backed) states a promise that another part of the system decides. The cost falls on users who trust the TaskRunner report, and on whoever adds a producer that DAQ chunks do not drive.
- **Importance:** 3 — the user-facing report that this PR adds is wrong for a realistic configuration (imaging with output-only stimulus).
- **Action:** fix
- **Solutions:**
  - **F3.1** Decide "will anything drive updates" at the task level. Have a NiDAQ device task report `{'': SettleSpec(inf, 'no input channels recorded')}` when it installs no reader. Have `Task.settleSpecs()` (or TaskRunner when it builds the report) mark every component as not updating when no device task drives chunks.
  - **F3.2** Or let the camera drive emission itself in timestamp mode: the frame-acquisition thread calls `parentTask().emitPartialResults()` when new frames arrive. This is a larger change to the pull model, so ask first.

### F4. Fixed-frame-count mode is detected by duck-typing the future in one place and by `fixedFrameCount` in another

- **Where:** acq4/devices/Camera/Camera.py:809–811 (`getattr(self._future, "peekAtResult", None)`), 820–821 (`settleSpecs`)
- **Scope:** in-diff
- **Problem:** `partialResult()` treats "the future has no `peekAtResult`" as "frames arrive only at the end". This holds only because the fixed-count path happens to wrap `driverSupportedFixedFrameAcquisition` in a generic `asynch` future. `settleSpecs()` encodes the same fact as `self.fixedFrameCount is not None`. If the fixed-count path ever returns a `FrameAcquisitionFuture`, or the generic future gains a peek method, partials will start publishing frames while `settleSpecs()` still says `inf`. Whoever changes the camera's acquisition futures pays for that.
- **Importance:** 2 — a small, easy-to-remove coupling to the concrete future type.
- **Action:** fix
- **Solutions:**
  - **F4.1** Branch on `self.fixedFrameCount is not None` in `partialResult()`, the same predicate `settleSpecs()` uses, and call `self._future.peekAtResult()` directly otherwise.

### F5. frameTimes() on a live result reads the DAQ exposure row past its settled count

- **Where:** acq4/devices/Camera/Camera.py:1028–1048 (`_computeFrameTimes`), relying on acq4/devices/DAQGeneric/resultAccumulator.py:139 (`np.zeros` allocation)
- **Scope:** in-diff
- **Problem:** On a partial result, `_computeFrameTimes` takes the whole `daqResult["Channel":"exposure"]` row, including samples that have not settled yet. `Device.TaskGui.handlePartialResult` and `Task.addPartialResultHandler` tell every *consumer* to read only the settled part, but the camera result does not follow that rule on its own DAQ result. Settled frame times come out right today because `n <= completePulses`, so `times[:n]` only takes on-edges from settled samples. Even so, the code now depends on `ResultAccumulator`'s choice to zero-fill. Switching that to `np.empty` or NaN would feed garbage or invalid casts into `onTimes`, `framePeriod` and `txLen` during partials. The cost falls on whoever changes how DAQ results are allocated.
- **Importance:** 2 — a latent dependency on another component's internals, with no wrong output today; the fix is simple.
- **Action:** fix
- **Solutions:**
  - **F5.1** In `_computeFrameTimes`, cut the exposure row (and `timeVals`) to `daqResult.settlement().get('exposure', len)` samples. On a complete result this is the full length, so final output does not change.
