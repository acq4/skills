# Architecture review: acq4/devices/Camera/Camera.py

Change: `mini-rig` 175c16bf..`claude/partial-task-results` 8fe76c61 (head is a merge of mini-rig; `git merge-base` = base, so `base..head` is the branch's own change). Lens: architecture. Path in scope: `acq4/devices/Camera/Camera.py`. I also read its callers and callees: DAQGeneric `ResultAccumulator`, `Manager.Task`, `Device`/`TaskGui`, the Camera task GUI, and the `MockCameraTask`/`PVCamTask` subclasses.

### F1. A second copy of the frame-time rule, in a different class, decides when a frame's time is final

- **Where:** acq4/devices/Camera/Camera.py:831–837, 839–850, 865–903 (`CameraTask._preciseTimingApplies`, `_settledFrameCount`, `_ExposureEdges`) vs 1012–1092 (`CameraTaskResult._computeFrameTimes`: on-edges 1041, triggerProtocol first edge 1045–1046, off-edges 1048, Normal-mode branch 1057–1063); also `settleSpecs` 818–829
- **Scope:** in-diff
- **Problem:** `CameraTaskResult` owns how frame times are computed, and it reads the timing mode back from `self._task.camCmd`. The change has `CameraTask` decide which frames' times are final by writing that rule a second time. `_preciseTimingApplies` restates the mode branch of `_computeFrameTimes`, but tests `bufferedChannels` where the original tests `daqResult.hasColumn`. `_ExposureEdges` reimplements its edge detection incrementally. A docstring is the only link between the two copies ("Uses CameraTaskResult.frameTimes()' edge rule"), and it is already wrong. frameTimes counts an off-edge as `exd < 0.5` (line 1048: any sample that is not rising). `_ExposureEdges` uses `< -0.5` (line 895). This does no harm today only because frameTimes' off-edges feed `txLen`/`expLen`, which nothing reads. "Settled means final" for cameras depends on the two copies agreeing, and nothing checks that they do: `getResult`'s `_isPrefixOf` compares frame identity, not times. The cost lands on whoever next edits frameTimes. That could mean filling in the Normal-mode branch (its comment already plans to guess times from exposure pulses), starting to use offTimes or txLen, or changing the triggerProtocol first-edge rule. That person has to know that two methods on another class, plus the reason text in `settleSpecs`, must change too. Otherwise camera partials publish frame times that the final result silently replaces.
- **Importance:** 4. The camera guarantee in the stated intent rests on two copies kept in step by hand, and their description has already drifted apart.
- **Action:** fix
- **Solutions:**
  - **F1.1** Put exposure-onset detection in one place, such as a module function or an incremental detector that returns onset indices and the last complete pulse. Have both `_computeFrameTimes` and the settled-frame count use it. Move the settled-frame count onto `CameraTaskResult` next to `frameTimes`, so the object that computes times is also the one that says which are final.
  - **F1.2** At least make the timing-mode decision a single function of (camCmd, recorded channels), called by `_computeFrameTimes`, `settleSpecs` and `_settledFrameCount`. Also correct the `_ExposureEdges` docstring.
  - **F1.3** In `getResult`, take `frameTimes()` for the settled frames before `_finish` and check that the final `frameTimes()[:settled]` matches. Drift would then fail loudly, as it does on the DAQ path.

### F2. Camera `getResult` replaces the result object with only a warning, unlike the shared contract

- **Where:** acq4/devices/Camera/Camera.py:775–785; compare acq4/devices/DAQGeneric/resultAccumulator.py:173–175, 200–207 and acq4/devices/Device.py:454 (`TaskGui.handlePartialResult`: "*result* is the live object that handleResult() will later receive")
- **Scope:** in-diff
- **Problem:** The contract (the Device/TaskGui docstrings and the stated intent's "Loud failures") says the final result *is* the published partial object, and that if they disagree `getResult` logs and raises. `ResultAccumulator` enforces this for every DAQ device. `CameraTask.getResult` has its own check with a different policy: if the final frames do not extend the published ones, it logs a *warning* and builds a new `CameraTaskResult`. Anyone holding the abandoned partial sees `isComplete() == False` forever. Docks keyed on result identity (`CameraTaskGui` keys on `id(result)`) and analysis modules get a different object from the one they were streamed. Nothing is recorded in `Task.partialResultErrors`. Each device type now enforces the invariant itself, under two different policies. The next device author has two conflicting examples to copy, and consumers cannot rely on the contract for cameras.
- **Importance:** 3. The path is rare, but it is exactly the case the contract exists to handle.
- **Action:** fix
- **Solutions:**
  - **F2.1** Do what `ResultAccumulator._fail` does: log an error and raise `RuntimeError` instead of building a replacement.
  - **F2.2** Enforce "the final result is the last published partial" once, in `Manager.Task`, which sees every device's `partialResult()` and `getResult()`. Devices would then only produce the objects. This touches Manager.py, outside the scoped path.

### F3. The camera's partial-result lifecycle is hand-built across two classes, with its own locking model

- **Where:** acq4/devices/Camera/Camera.py:629–632 (`resultObj`, `_resultComplete`, `_partialLock`, `_exposureEdges`), 764–816 (`getResult`/`partialResult`), 913–961 (the `complete=` flag, `_updatePartial`, `_isPrefixOf`, `_finish`); compare acq4/devices/DAQGeneric/resultAccumulator.py:25–217
- **Scope:** in-diff
- **Problem:** For DAQ devices the change puts the whole partial-result lifecycle in `ResultAccumulator`: allocate, fill settled values, finish, verify, and time out on the lock. Tasks and the result array stay passive. For cameras the same lifecycle is split in two:
  - `CameraTask` holds the completion state, a non-blocking `_partialLock` and the edge detector. It drives `CameraTaskResult` through private methods (`_updatePartial`, `_isPrefixOf`, `_finish`) and a `complete=` constructor flag that gives the class two modes.
  - `getResult` now mixes frame collection, partial finishing and camera restart in one method.
  - `CameraTaskResult.lock` used to be the readers' cache lock (`asArray`/`asMetaArray`/`frameTimes`). It now also keeps readers out while the writer updates. `_updatePartial` try-locks it and silently drops the update if a consumer is mid-read, which the TaskGui contract allows on the GUI thread. `_finish` waits on it with no limit, where the DAQ side gives up after 2 s and raises.
  - Three locks of two kinds now guard a race that `Manager.Task.stop` (stop every device, then collect results) normally rules out: `CameraTask.lock` (Mutex), `_partialLock` (threading.Lock) and the result's recursive Mutex.

  The cost falls on anyone who changes CameraTask's acquire/stop/restart flow, adds partials to another device that produces frames, or overrides `getResult` in a subclass (`PVCamTask` and `MockCameraTask` already subclass `CameraTask`). They all have to understand and keep the `_resultComplete`/`_partialLock` protocol, which is written down only in the code.
- **Importance:** 3. A reviewer should notice this, though it can wait.
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Extract a small frame-result accumulator that mirrors `ResultAccumulator` and owns `resultObj`, completion state, its lock, the exposure-edge state, the prefix check and finish/verify. `CameraTask.getResult` would then only manage the camera, and `CameraTaskResult` would offer a public settle/finish interface.
  - **F3.2** A smaller step: stop readers and the writer sharing `CameraTaskResult.lock`. Readers can take a snapshot of `_frames`, which is already replaced rather than mutated. Give `_finish` the same time-limited wait and raise as `ResultAccumulator`.

### F4. `partialResult` tells fixed-count from continuous acquisition by checking the future's type

- **Where:** acq4/devices/Camera/Camera.py:809–811; compare 821 (`settleSpecs`), 711–712 and 730–731 (`configure`/`start`)
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` stands in for "is this a fixed-count acquisition". `configure`, `start` and `settleSpecs` already express that as `self.fixedFrameCount is not None`. The partial path therefore depends on which future class `asynch(driverSupportedFixedFrameAcquisition)` happens to return. If a driver's fixed-count path ever returns a `FrameAcquisitionFuture`, or the generic future gains a peek method, partials and `settleSpecs` (which says 'frames' never updates) will disagree. The test fakes (`camera_fakes.py`) rely on the same type check.
- **Importance:** 2. Minor, and the fix is easy and obvious.
- **Action:** fix
- **Solutions:**
  - **F4.1** Branch on `self.fixedFrameCount is not None` (no frames until the end). Otherwise call `self._future.peekAtResult()` directly.

### F5. A camera's `settleSpecs()` components don't match its result's `settlement()` components

- **Where:** acq4/devices/Camera/Camera.py:818–829, 906–925; acq4/util/partial_results.py:36; acq4/devices/Device.py:332
- **Scope:** in-diff
- **Problem:** `CameraTask.settleSpecs()` returns one flat map: the DAQ channel names plus 'frames'. `CameraTaskResult.settlement()` has only 'frames'. The channels' settlement lives on `result.daqResult().settlement()`. `Device.settleSpecs` says it describes "this task's partial-result components", and `SettlementMixin` says a camera's components are 'frames'. TaskRunner's report reads only the specs, so nothing breaks yet. But a programmatic consumer, one of the stated audiences, that matches a device's specs against its result's settlement has to special-case cameras.
- **Importance:** 2. Minor; worth fixing only with an easy, obvious fix.
- **Action:** ask_human
- **Solutions:**
  - **F5.1** Say in `Device.settleSpecs` and `SettlementMixin` that a camera's channel components settle on its nested `daqResult()`.
  - **F5.2** Have `CameraTaskResult.settlement()` merge in `daqResult().settlement()`, so specs and settlement use the same keys.
