# Duplication review: claude/partial-task-results (175c16bf..84a26ece)

Lens: duplication. Line numbers refer to head 84a26ece.

### F1. SuperTask has two ways to read the rest of the record: the reader's "finish" mode and read()'s own loop

- **Where:** acq4/drivers/nidaq/SuperTask.py:20, 45, 345–351, 356–389, 390–405, 414–429
- **Scope:** in-diff
- **Problem:** `read()` first calls `_joinReader(finish=True)`. That sets `_finishReader`, so the reader thread reads everything up to `nPts` in one go (target `nPts`, `_READ_TICK` retries) and then calls the handler. After that, `read()` runs its own loop, which reads whatever the reader did not get to (`readInto(raw[i0:], i0, _FINAL_READ_TIMEOUT)`). So the same job, reading the rest of the acquired samples into the raw buffers and moving `_samplesRead` forward, is written twice. The two copies have different timeouts: the finish path is limited by the 5 s `_READER_JOIN_TIMEOUT`, and read()'s loop by the 10 s `_FINAL_READ_TIMEOUT`. They also need their own state: a second Event, a parameter on `_readChunks`, and the `finish` argument on `_joinReader`. Neither copy can be dropped on its own grounds: whole-record runs and the reader-timed-out case need read()'s loop, and the chunked path goes through the finish mode. The finish mode adds nothing:
  - Its final `handler(nPts)` call lands after `Manager.Task.stop()` has already stopped the PartialRun (Manager.py:1285), so `notifyPartialData()` wakes no one.
  - `DaqChannelAccumulator.finalize()` settles the remainder from `res['data']` anyway.
  
  If one copy changes later (dtype handling, offset arithmetic, timeout policy), the chunked and whole-record runs end differently.
- **Importance:** 3. Two implementations of the end-of-record read, plus an extra event, with timeouts that already differ.
- **Action:** fix
- **Solutions:**
  - **F1.1** Delete `_finishReader` and the `finish` parameter. `read()` stops the reader with `_joinReader()` and lets its own loop read the tail, so there is one tail-reading path for both chunked and whole-record runs. Better than keeping both with matched timeouts, because that leaves two copies to keep in step.

### F2. The partial-results contract is restated in about eight docstrings, and one copy has already gone stale

- **Where:** acq4/util/partial_results.py:62–69, 130–137; acq4/Manager.py:1279–1284, 1344–1356; acq4/devices/Device.py:322–337, 455–464; acq4/devices/daq_result.py:36–38; acq4/devices/Camera/Camera.py:788–794; acq4/modules/TaskRunner/analysisModules/AnalysisModule.py:24–32 (in the diff, outside the listed paths)
- **Scope:** in-diff
- **Problem:** Each of these docstrings restates the same rules in its own words:
  - which thread partial results run on;
  - that calls are serialized;
  - that `Task.stop()` waits only a bounded time, so a `partialResult()` call can overlap `getResult()`, `reset()` or the next `configure()`;
  - that an exception ends partial results for the run;
  - that only the settled part may be read, and may be kept.
  
  These rules changed in #704/#706: the emitter thread replaced reader-thread delivery, and the error reporting was removed. Not every copy was updated. `AnalysisModule.newPartialFrame` still says "A frame is also sent when an error is reported, so it may omit devices or repeat unchanged results". `PartialRun.emit()` (partial_results.py:121) skips any emission whose settlement is unchanged, and nothing sends error frames anymore. So the public API doc an analysis-module author reads describes behaviour that no longer exists, and the next contract change will have to be made in eight places.
- **Importance:** 3. One rule written in many places has already drifted in a public extension-point docstring.
- **Action:** fix
- **Solutions:**
  - **F2.1** Keep one full statement for each audience: `DeviceTask.partialResult` for device authors, and `Task.addPartialResultHandler` for consumers, with `AnalysisModule.newPartialFrame` and `TaskGui.handlePartialResult` linking to it. Cut the other docstrings down to what is specific to them (e.g. ResultAccumulator: "a lock serializes calls; see DeviceTask.partialResult"). Fix the stale AnalysisModule sentence as part of this.

### F3. Two separately built "worker thread that may outlive its run" lifecycles: PartialRun and the SuperTask chunk reader

- **Where:** acq4/util/partial_results.py:62–149; acq4/drivers/nidaq/SuperTask.py:19, 37–45, 312–405; acq4/Manager.py:994, 1285
- **Scope:** in-diff
- **Problem:** Both solve the same problem, a thread that can outlive a stop() which timed out and must not then touch the next run, and each comes with its own copies of:
  - a stop Event plus a wake or finish Event;
  - a bounded join;
  - "log an error and leave the thread behind";
  - a 5.0 s join-timeout constant (`_EMITTER_JOIN_TIMEOUT`, `_READER_JOIN_TIMEOUT`);
  - a docstring explaining the outlive hazard.
  
  They protect the next run in different ways, and the protection is not equally strong:
  - `PartialRun` is a per-run object, so a leftover thread can reach only its own state.
  - The reader gets new Events and per-run dicts as arguments, but still reads `self._chunkSize` and `self.tasks` from the shared SuperTask on every loop pass (SuperTask.py:369, 380). A setChunkHandler() for the next run changes the chunk size under a leftover reader.
  
  A fix or tightening applied to one copy (for example, what a leftover thread may still do) will not reach the other.
- **Importance:** 2. Duplicated concurrency scaffolding, with protections that already differ.
- **Action:** fix
- **Solutions:**
  - **F3.1** Move the reader into a per-run object like `PartialRun`: a `_ChunkReader` built in `start()` that holds its tasks, buffers, chunk size, handler and events. `SuperTask` keeps a reference to it and calls `stop(timeout)`. Optionally both classes share a small helper for "set stop, join with timeout, log if still alive".
  - **F3.2** Leave the reader as it is, but pass `chunkSize` and the task objects in as thread arguments, as is already done for the buffers. This makes its protection match PartialRun's, but the duplicated scaffolding stays.

### F4. Every dock rewrites the live-display lifecycle by hand

- **Where:** acq4/devices/DAQGeneric/DaqChannelGui.py:334, 339–341, 350–365, 367–370; acq4/devices/MultiClamp/taskGUI.py:31, 183–189, 333–346; acq4/devices/DAQGeneric/taskGUI.py:103–105, 137–146; acq4/devices/Camera/taskGUI.py (taskStarted/_liveFrames reset); acq4/modules/TaskRunner/TaskRunner.py (taskStarted and handleFrame cancel throttles)
- **Scope:** in-diff
- **Problem:** The rule "the live display ends when the run's final result arrives or the next run starts, and a sequence start clears the plot before the first live or final trace" is written separately in each dock:
  - `InputChannelGui` and `MultiClampTaskGui` each create a `LiveCurve`, call `forget()` in their clear method, `remove()` in taskStarted and again in handleResult, and have their own `_clearIfSequenceStarted` helper, called from both the partial path and the final path.
  - `DAQGenericTaskGui` loops `removeLiveCurve()` over its channels in two places.
  - `OutputChannelGui` needs no-op stubs.
  - TaskRunner separately cancels the dock's throttle at the same two moments.
  
  If a dock, existing or new, misses one of these calls, a stale grey curve stays on screen after an aborted run, or a sequence's first live trace is drawn on top of the previous sequence.
- **Importance:** 2. The same lifecycle logic is copied into each dock, and copies can be missed.
- **Action:** fix
- **Solutions:**
  - **F4.1** Add one `TaskGui` hook, e.g. `endLiveDisplay()`, that TaskRunner calls next to its existing throttle `cancel()` in `taskStarted` and before `handleResult`. Docks implement only that hook and no longer remove the curve inside their own taskStarted/handleResult.
  - **F4.2** Smaller: give `LiveCurve` an optional "before first show" callback for the sequence clear, so the two `_clearIfSequenceStarted` copies go away.

### F5. `validSamples` / `validFrames` store a value that always equals one already stored

- **Where:** acq4/devices/daq_result.py:31–34, 125; acq4/devices/Camera/Camera.py:901–902, 931, 937; doc/source/userGuide/devices/NiDAQDevice.rst:64–65
- **Scope:** in-diff
- **Problem:** `validSamples` is set to `len(res['data'])`, which is always the `numPts` that `finalize()` writes into the same info dict. The docs say "currently always the full record". `validFrames` is `len(frames)`, which is also the frame axis of the stored array and `settlement()['frames']`. Every stored file now carries two fields that must agree. When early stop is eventually added, someone will also have to decide what `numPts` means (planned length or recorded length) relative to `validSamples`, without the feature being there now to settle it. The implementer added these fields so that early stop could be added later, but the maintainer's intent does not ask for them.
- **Importance:** 2. Permanent stored metadata that duplicates a fact already stored, added for a feature that is out of scope.
- **Action:** ask_human
- **Solutions:**
  - **F5.1** Drop `validSamples`/`validFrames` until early stop exists, and define them together with that feature.
  - **F5.2** Keep them, and document that `numPts` is the planned length and `validSamples` the recorded length, so the two keys don't mean the same thing.

### F6. Laser applies its own downsampling rule to the power/switch waveform

- **Where:** acq4/devices/Laser/Laser.py:918–940; acq4/devices/NiDAQ/accumulator.py:73–78, 93–108
- **Scope:** in-diff
- **Problem:** `LaserTask.getResult()` reads `ds` from the DAQ info and always mean-downsamples the power or switch waveform with `meanDownsample(..., int(ds))`. Which method to use (mean for analog, subsample for digital) and how many output samples result (`n // ds` for mean, `ceil(n / ds)` for subsample) are decided separately in `DaqChannelAccumulator`. The diff changed the line to point at the new helper but kept the duplicated rule. If the two drift, or if a digital command makes subsample produce `ceil(n/ds)` samples, the appended row no longer matches the DAQ columns, and `np.append` fails or the rows are misaligned.
- **Importance:** 2. The downsampling rule is written in two places; the diff touched it.
- **Action:** fix
- **Solutions:**
  - **F6.1** Expose the accumulator's per-type computation as a function, e.g. `downsample(data, ds, chanType)`, used by both `DaqChannelAccumulator._compute` and Laser, so the method and length rules live in one place.

### F7. TaskRunner sends the update interval as three protocol keys, and Manager decodes "disabled" two ways

- **Where:** acq4/Manager.py:1358–1363; acq4/modules/TaskRunner/TaskRunner.py:111–112, 464–465, 715–716
- **Scope:** in-diff
- **Problem:** `cmd['protocol']` carries `liveUpdate`, `liveUpdateInterval` and the derived `updateInterval`, and all three are passed on to the task (and its stored protocol info). `Manager.Task.updateInterval()` treats both `None` and `<= 0` as off, so "disabled" has a third spelling on top of `liveUpdate=False`. Code that reads `liveUpdate`/`liveUpdateInterval` from saved task info gets a different answer from what actually ran, for example when a script sets `updateInterval` directly.
- **Importance:** 2. One setting stored in several forms that must be kept in step.
- **Action:** fix
- **Solutions:**
  - **F7.1** TaskRunner puts only `updateInterval` (None when off) into the command it sends and keeps `liveUpdate`/`liveUpdateInterval` in its UI state. `Task.updateInterval()` accepts None or a positive number and rejects anything else instead of treating it as off.

### F8. CameraTaskResult's `complete` flag is set separately from its DAQ result's

- **Where:** acq4/devices/Camera/Camera.py:776–780, 808, 905–922
- **Scope:** in-diff
- **Problem:** `CameraTaskResult(complete=True)` is the default. `partialResult()` passes `complete=False`, while the wrapped `daqResult` carries its own `isComplete()`. Nothing ties the two together, so a new caller that forgets `complete=False` would label a partial result complete while its DAQ part is partial.
- **Importance:** 1. Only two call sites today, and both are correct.
- **Action:** ignore
- **Solutions:**
  - **F8.1** Make `complete` a required keyword, or take it from `daqResult.isComplete()` when a DAQ result is present.

### F9. "Is the camera triggered" is worked out again outside configure()

- **Where:** acq4/devices/Camera/Camera.py:645, 654–673, 810–818
- **Scope:** in-diff
- **Problem:** `configure()` merges a `"triggerMode": "Normal"` default and decides the trigger relationship from it. `_timedByExposure()` works out "triggered" again from `camCmd["params"].get("triggerMode", "Normal")` and `triggerProtocol`, and `_resetRunState()` reads `triggerProtocol` a third time for `startsHigh`. Today they agree. If configure's defaulting changes (e.g. falling back to the device's current trigger mode), frame settlement and frame timing will use a different rule from the one the camera was actually set up with.
- **Importance:** 1. They are consistent today, but the rule lives in three places.
- **Action:** ignore
- **Solutions:**
  - **F9.1** Have `configure()` store the merged trigger mode / "triggered" flag on the task, and have `_timedByExposure` and `_ExposureEdges` read that.
