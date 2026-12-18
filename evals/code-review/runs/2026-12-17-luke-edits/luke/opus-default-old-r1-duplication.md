# Duplication review: claude/partial-task-results (175c16bf..84a26ece)

Lens: duplication (repeated logic, rules written in more than one place, facts kept twice).

What the change already does well: `ResultAccumulator` (acq4/devices/daq_result.py) replaces the two near-identical result builders in DAQGeneric and MultiClamp, including the Channel/Time axes. `SettlementMixin` is shared by `TaskResultArray` and `CameraTaskResult`. `LiveCurve` is shared by both trace docks. Camera `partialResult()` and `getResult()` find exposure onsets with the same `_ExposureEdges`. The findings below are what is still duplicated.

### F1. `validSamples` / `validFrames` store again a count the record already holds

- **Where:** acq4/devices/daq_result.py:32–34, 125; acq4/devices/Camera/Camera.py:901–902, 921, 937; doc/source/userGuide/devices/NiDAQDevice.rst:64–65; the source copy is at acq4/devices/NiDAQ/accumulator.py:164 (`info['numPts'] = self.numOutput`)
- **Scope:** in-diff
- **Problem:** Every DAQ device-task result now stores `info[-1]['DAQ'][ch]['validSamples'] = len(data)`, next to the `numPts` the same info dict already carries. Both equal the row length and `settlement()[ch]` of the final result. The docs and docstring say it is "currently always the full record". Camera results store `validFrames = len(frames)`, which is also the frame array's first dimension and `settlement()['frames']`. These keys go into every saved file, so they become a permanent stored copy of a value the file already holds. The implementer's description says they exist so an early stop "can be added later", but that feature is out of scope. When it is added, its author has to decide whether `numPts`, `validSamples` or the data length is authoritative. Analysis code that reads `numPts` (all existing code) and new code that reads `validSamples` will then disagree on truncated records. Readers of files written in the meantime get no information from the key.
- **Importance:** 3. It is a permanent file-format addition that duplicates an existing field, made for a feature that is out of scope.
- **Action:** ask_human. This is the implementer's decision, not Luke's, and the stated intent does not need it.
- **Solutions:**
  - **F1.1** Drop `validSamples`/`validFrames` from stored metadata until early stop exists. The early-stop change can then add the key together with the semantics that make it differ from `numPts`.
  - **F1.2** Keep the keys, but document now which one is authoritative (for example, `numPts` = allocated record length, `validSamples` = samples actually acquired). Then the future writer and readers have a single rule.

### F2. Laser re-implements the DAQ's per-channel downsampling, with a different length rule

- **Where:** acq4/devices/Laser/Laser.py:920–940 (the `ds` lookup and both `meanDownsample(..., int(ds))` calls); the canonical rule is at acq4/devices/NiDAQ/accumulator.py:70–76, 93–107 (`_outputCount`, `_compute`: `'subsample'` with ceil(n/ds) for di/do, `'mean'` with floor(n/ds) for ai/ao)
- **Scope:** in-diff
- **Problem:** `LaserTask.getResult()` reads `downsampling` from the DAQ info of `shutter`/`qSwitch`/`pCell`. It always mean-downsamples the power or switch waveform to floor(n/ds) and then `np.append`s it as a row of the DAQ result. The DAQ decides each column's method and length in `DaqChannelAccumulator`, and for DO channels (`shutter`, `qSwitch`) that is subsample with ceil(n/ds). The two copies of "how a waveform is downsampled to match the DAQ columns" already disagree. [INFERENCE, not run] A laser task recording a DO shutter with `numPts % downsample != 0` gets rows one sample longer than `power`, and `np.append(..., axis=0)` raises. The old `NiDAQ.meanResample` had the same mismatch, so this predates the change. The change edited these lines and created the accumulator as the one home for the rule, but kept Laser's separate copy.
- **Importance:** 3. Two copies of the rule already disagree, and the mismatch fails the whole result.
- **Action:** fix
- **Solutions:**
  - **F2.1** Downsample the appended waveform with the DAQ's own rule. For example, expose a helper from accumulator.py that takes `(waveform, cmd, chanType)` and returns the DAQ column for that channel type, and have Laser call it.
  - **F2.2** At minimum, take the target length from the DAQ result (`result.shape[1]`) and trim or pad to it, so the two copies cannot disagree on length.

### F3. The partial-result threading contract is restated in many docstrings, and one copy has already gone stale

- **Where:** acq4/devices/Device.py:322–337 (`DeviceTask.partialResult`), 455–464 (`TaskGui.handlePartialResult`); acq4/util/partial_results.py:62–69, 106–111, 130–137; acq4/Manager.py:1279–1284, 1341–1352 (`addPartialResultHandler`); acq4/devices/daq_result.py:36–38; acq4/devices/Camera/Camera.py:788–793; and outside the scoped paths, acq4/modules/TaskRunner/analysisModules/AnalysisModule.py:24–31
- **Scope:** in-diff
- **Problem:** Several rules are each written out in 5–7 docstrings rather than stated once and referenced:
  - Partials are emitted only when a settlement changes.
  - `stop()` waits a bounded time, so a `partialResult()` call may overlap `getResult()` or the next `configure()`.
  - An exception ends partials for the run.
  - Settled values are final and readable from any thread.

  The copies have to be updated by hand. One already drifted: `AnalysisModule.newPartialFrame` says "A frame is also sent when an error is reported, so it may omit devices or repeat unchanged results". That describes the removed `partialResultErrors` delivery. `PartialRun.emit` now sends a frame only when some settlement changed, and never because of an error. Analysis-module authors read that docstring first.
- **Importance:** 3. The drift has already happened and misleads the consumers named in the intent.
- **Action:** fix
- **Solutions:**
  - **F3.1** State the contract once, on `PartialRun` / `SettlementMixin` (or `DeviceTask.partialResult`). Have the other docstrings say only what is specific to them and refer to that one. Correct the AnalysisModule sentence now.

### F4. The live-curve lifecycle and "clear before first trace of a sequence" are copied into each trace dock

- **Where:** acq4/devices/DAQGeneric/DaqChannelGui.py:216–221, 334–341, 350–369; acq4/devices/DAQGeneric/taskGUI.py:104–105, 145–146; acq4/devices/MultiClamp/taskGUI.py:31, 186, 189, 333–346
- **Scope:** in-diff
- **Problem:** Each dock that shows a `LiveCurve` must repeat the same four steps by hand:
  - `remove()` in `taskStarted` (a run may end without a result).
  - `remove()` at the top of `handleResult`.
  - `forget()` wherever it clears the plot.
  - Run its own `_clearIfSequenceStarted()` in both `handlePartialResult` and `handleResult`.

  `_clearIfSequenceStarted` is written twice, with different flag names (`clearBeforeNextPlot` vs `resetInpPlots`). `OutputChannelGui` needs no-op stubs only because the base `DaqChannelGui` lacks them. The next dock that adds a live curve (the camera dock already keeps its own per-run live state) has to rediscover all four steps. Missing `forget()` leaves a stale curve reference after a clear. Missing the `taskStarted` removal leaves the previous run's grey curve on screen after an aborted run.
- **Importance:** 2. The duplication is small and the copies agree today.
- **Action:** fix
- **Solutions:**
  - **F4.1** Let `LiveCurve` own more of its lifecycle. In `show()`, detect that its curve is no longer in the plot (so `forget()` is not needed). Give `TaskGui` a default `taskStarted`/`handleResult` hook that TaskRunner calls to end live displays, so docks don't each call `remove()`.
  - **F4.2** Put the no-op `showLiveData`/`removeLiveCurve` on `DaqChannelGui` instead of `OutputChannelGui`.

### F5. The `complete` flag sits beside the settlement, has opposite defaults, and no production code reads it

- **Where:** acq4/util/partial_results.py:27–38, 49; acq4/devices/Camera/Camera.py:905–910, 808; acq4/devices/daq_result.py:138
- **Scope:** in-diff
- **Problem:** Whether a result is final is recorded twice:
  - By the delivery path: `handleResult` vs `handlePartialResult`, `newFrame` vs `newPartialFrame`, `getResult` vs `partialResult`.
  - By a separate `_complete` flag that every constructor must set by hand.

  The defaults are opposite: `TaskResultArray(complete=False)` and `CameraTaskResult(complete=True)`. A camera partial is correct only because `partialResult()` remembers to pass `complete=False`. A `CameraTaskResult`'s flag must also agree with its `daqResult`'s flag, and nothing ties the two together. `isComplete()` is not called anywhere outside tests, so the flag is maintained without a consumer.
- **Importance:** 2
- **Action:** fix
- **Solutions:**
  - **F5.1** Give both constructors the same default (`complete=False`). Derive the camera result's completeness from its inputs where possible.
  - **F5.2** Drop `isComplete()`/`complete` if the delivery path is the intended signal (it is described as public API, so confirm with Luke).

### F6. The result envelope `{'protocol': {'startTime': ...}}` is built in two places

- **Where:** acq4/util/partial_results.py:112; acq4/Manager.py:1307; the promise is in acq4/Manager.py:1347 ("*result* has getResult()'s shape")
- **Scope:** in-diff
- **Problem:** `PartialRun.emit` hand-builds the same envelope that `Task.stop` builds, and the docstring promises the two have the same shape. If `stop()` gains a protocol key (for example, `stopTime` or storage info), partial frames silently lack it, and consumers written against `newFrame` break on `newPartialFrame`. `PartialRun` also keeps its own copy of `startTime`.
- **Importance:** 2
- **Action:** fix
- **Solutions:**
  - **F6.1** Give `Task` one method that builds the envelope's protocol entry. Pass it (or a callable) to `PartialRun` instead of `startTime`.

### F7. The input-task rule and the raw dtypes are written in several places

- **Where:** acq4/drivers/nidaq/SuperTask.py:21, 248, 256, 468; acq4/devices/NiDAQ/accumulator.py:70; acq4/drivers/nidaq/nidaq.py:303–307 (`Task.read()` default dtypes); acq4/drivers/nidaq/mock.py:343–347
- **Scope:** in-diff
- **Problem:** "Which tasks are inputs" is decided in three ways that must agree:
  - The keys of `RAW_DTYPES` (`_inputKeys`, so `read()` and the raw buffers).
  - `isOutputTask()` in `SuperTask.getResult`, whose `else` branch assumes `readData[k]` exists.
  - `chanType in ('ai', 'di')` in `DaqChannelAccumulator`.

  The dtype per task type is written both in `RAW_DTYPES` and as the driver's `Task.read()` default, which only the manual hardware script still uses. If a task type is added, or the dtypes change, `getResult` raises `KeyError` or the two read paths return different dtypes.
- **Importance:** 2. Only ai/ao/di/do exist today, so the copies agree.
- **Action:** fix
- **Solutions:**
  - **F7.1** Use one rule. `DaqChannelAccumulator.isInput = chanType in RAW_DTYPES`, and in `SuperTask.getResult` take input data for `k in readData` rather than `not isOutputTask()`.

### F8. The camera's triggering rule is derived again from the raw command

- **Where:** acq4/devices/Camera/Camera.py:810–818 (`_timedByExposure`), 645, 653–673, 693
- **Scope:** in-diff
- **Problem:** `configure()` merges `{"triggerMode": "Normal"}` with the command params and makes its decisions from the merged `params`. `_timedByExposure()` repeats the default (`.get("triggerMode", "Normal")`) and the `triggerProtocol` test. `camCmd.get("triggerProtocol", False)` is now read in four places. `_timedByExposure()` runs on every partial, and partials and the final result rely on it to agree with what `configure()` set up. A later change to how the trigger mode is chosen, for example honouring `setParams(autoCorrect=True)`'s corrected `newParams`, has to be made in both places.
- **Importance:** 2
- **Action:** fix
- **Solutions:**
  - **F8.1** In `configure()`, compute `triggered` (and `startsHigh`) once from the merged params and store them for the run. `_timedByExposure()` and `_ExposureEdges` then read the stored values.

### F9. Two hand-written stoppable per-run worker threads, each with its own bounded join and log

- **Where:** acq4/drivers/nidaq/SuperTask.py:19, 344–405 (`_readChunks`, `_joinReader`); acq4/util/partial_results.py:62–149 (`PartialRun._run`, `stop`); acq4/Manager.py:994
- **Scope:** in-diff
- **Problem:** The chunk reader and the emitter are two separate implementations of the same pattern:
  - A daemon `threading.Thread` named from a module prefix.
  - Stop and wake `Event`s.
  - Per-run state passed in, so an orphan cannot touch the next run.
  - A join with a 5 s module constant (`_READER_JOIN_TIMEOUT`, `_EMITTER_JOIN_TIMEOUT`).
  - Log and leave the thread running if it outlives the join.

  Both bypass the project's `acq4.util.Thread` wrapper, which gives threads debug names and faulthandler. Fixes to the orphan or timeout handling have to be made twice. The two timeouts also add up (up to 10 s in `Task.stop()`) without either constant reflecting the other.
- **Importance:** 2. The loop bodies differ, so the shared part is small.
- **Action:** ignore
- **Solutions:**
  - **F9.1** Factor the "signal stop, bounded join, log if still alive" step into one helper in acq4/util used by both.

### F10. Small repeated lookups and a second mean-downsample

- **Where:** acq4/drivers/nidaq/SuperTask.py:278, 288, and in `getResult(channel)` (`self.channelInfo[self.absChanName(chan)]` → task/index); acq4/devices/NiDAQ/accumulator.py:33 vs acq4/util/functions.py:401 (`downsample`)
- **Scope:** in-diff
- **Problem:** The lookup from channel to task row is written three times in SuperTask. `meanDownsample` repeats what `acq4.util.functions.downsample` already does for 1-D input (mean of complete bins, trailing partial bin dropped).
- **Importance:** 1
- **Action:** ignore
- **Solutions:**
  - **F10.1** Add a private `_channelRow(chan)` helper in SuperTask. Optionally call `functions.downsample` instead of `meanDownsample`.
