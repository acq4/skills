# Duplication review: claude/partial-task-results (175c16bf..84a26ece)

Lens: duplication. This covers logic repeated nearby or elsewhere, rules written in more than one place that must agree, and facts kept twice.

Overall the change removes more duplication than it adds. `ResultAccumulator` (acq4/devices/daq_result.py) replaces the two hand-built `getResult()` bodies in DAQGeneric and MultiClamp. Each had its own concatenation, time axis and `axis(...)` info. One incremental computation now serves both partial and final results, and `_ExposureEdges` is likewise shared by `CameraTask.partialResult()` and `getResult()`. The findings below are what remains.

### F1. `validSamples` / `validFrames` record a count already stored, and permanently

- **Where:** acq4/devices/daq_result.py:31–34, 125; acq4/devices/NiDAQ/accumulator.py:164 (`info['numPts'] = self.numOutput`); acq4/devices/Camera/Camera.py:901–903, 931–937; doc/source/userGuide/devices/NiDAQDevice.rst:64–65
- **Scope:** in-diff
- **Problem:** Every stored DAQ channel info now holds `numPts` and `validSamples`. The docs and docstrings call `validSamples` "currently always the full record", so it is always equal to `numPts` and to the row length. The same holds for camera results: `validFrames` is always `len(frames)`, which is also the first axis of the stored frame array, and `settlement()['frames']` is a third copy at runtime. This means three copies of one count, written into data files that will outlive the code. The field exists for a feature that does not exist yet (early stop, per the implementer's description). That feature will have to decide what `numPts` means on a short record. Readers written in the meantime will have used either field, and old files will carry `validSamples == numPts` whatever the new meaning turns out to be. So the drift is built into the stored format before there is any behaviour to record.
- **Importance:** 3 — redundant permanent metadata in the file format, added for a speculative future use.
- **Action:** ask_human (implementer's decision; Luke's stated intent doesn't call for it)
- **Solutions:**
  - **F1.1** Drop `validSamples` and `validFrames` until early stop exists. The record length is the valid count, and the feature that makes them differ can define both fields then, together with what `numPts` means on a short record.
  - **F1.2** Keep them, but state now that `numPts` is the allocated length and `validSamples` the valid prefix. Compute both in one place (`DaqChannelAccumulator.finalize`, beside `numPts`) rather than in `ResultAccumulator.getResult` from `len(res['data'])`.

### F2. The shape of a task result is built in two places that the docs promise agree

- **Where:** acq4/Manager.py:1307–1317 (`result = {'protocol': {'startTime': self.startTime}}` …); acq4/util/partial_results.py:112–120 (`PartialRun.emit`); promise at acq4/Manager.py:1347 ("*result* has getResult()'s shape")
- **Scope:** in-diff
- **Problem:** `Task.stop()` builds `{'protocol': {'startTime': …}, devName: result}`. `PartialRun.emit()` rebuilds the same shape from its own copy of `startTime`, which `Task.execute()` passes into `PartialRun.start()`. If the final result's `'protocol'` entry gains fields, the partials silently stop matching the documented shape. That entry is what `storeData` writes to `setInfo()`, so it is a natural place for metadata to grow. Analysis modules written against one shape would then break on the other.
- **Importance:** 2 — small now, but it backs an explicit API promise.
- **Action:** fix
- **Solutions:**
  - **F2.1** Give `Task` one method that builds the result skeleton (`{'protocol': {...}}`), used by `stop()` and passed to `PartialRun` (as a callable, not a copied `startTime`), so there is one source for the shape.

### F3. "Which NI tasks are inputs and what dtype they read" is written in several places

- **Where:** acq4/drivers/nidaq/SuperTask.py:21 (`RAW_DTYPES`), 247–248 (`_inputKeys`: `k[1] in RAW_DTYPES`), 468 (`getResult` uses `isOutputTask()` and indexes `readData[k]` otherwise); acq4/drivers/nidaq/nidaq.py:302–307 (`Task.read` default dtype table: AI→float64, DI→uint32), 421–425 (`isInputTask` / `isOutputTask`); acq4/drivers/nidaq/mock.py:343–347; acq4/devices/NiDAQ/accumulator.py:83 (probes `RAW_DTYPES[chanType]`)
- **Scope:** in-diff
- **Problem:** SuperTask now decides input-ness from the keys of its own `RAW_DTYPES` map. `getResult()` in the same class still decides it from `isOutputTask()`, and the driver's `Task.read()` keeps its own task-type→dtype table, which is the same fact as `RAW_DTYPES`. SuperTask no longer calls `Task.read()`; only the manual `drivers/nidaq/test.py` and the mock still have it. These rules have to agree. Suppose one changes, for example a counter-input type is added (`_readFunctionName` already handles `Val_CI`) or the DI dtype changes. Then `read()` returns no entry for a task that `getResult()` treats as an input, which gives a `KeyError` at `readData[k]`, or the old and new read paths disagree on dtype.
- **Importance:** 2 — latent today; the copies sit in different files.
- **Action:** fix
- **Solutions:**
  - **F3.1** Keep one definition in the driver, for example a `Task.rawDtype()` (or a module table keyed by task type) used by both `Task.read()` and `SuperTask._allocateRaw()`. Have `_inputKeys()` use `isInputTask()`, as `getResult()` does.
  - **F3.2** If `Task.read()` (GroupByChannel, whole record) is no longer part of the acquisition path, delete it and its dtype table with the mock's counterpart, leaving `RAW_DTYPES` as the only copy.

### F4. `SuperTask.read()` repeats the reader thread's read-and-advance step

- **Where:** acq4/drivers/nidaq/SuperTask.py:374–383 (`_readChunks` inner loop) and 422–428 (`read()` final loop)
- **Scope:** in-diff
- **Problem:** Two loops each do "from `samplesRead[key]`, `readInto(raw[key][i0:target], i0, timeout)`, then set `samplesRead[key] = target`". The reader's copy retries on `DAQReadTimeout`; the final copy uses `_FINAL_READ_TIMEOUT` and does not retry. The final loop exists for runs without a reader, and for a reader that the join gave up on. Any change to how a chunk is read must be made in both loops, or the chunked and whole-record runs diverge. Examples are the offset semantics, a per-key validity check, or how a partially failed read updates the count. The PR's claim that chunked reads match whole-record reads bit for bit rests on these two loops agreeing.
- **Importance:** 2 — two short loops, but they guard a bit-exactness claim.
- **Action:** fix
- **Solutions:**
  - **F4.1** Factor a `_readUpTo(key, target, timeout)` helper used by both loops, or have `read()` call `_readChunks` with `finish` already set when no reader ran, so there is one read loop.

### F5. The live-curve lifecycle and "clear before the next plot" are copied per dock

- **Where:** acq4/devices/DAQGeneric/DaqChannelGui.py:334–369; acq4/devices/MultiClamp/taskGUI.py:31, 183–189, 333–346; acq4/devices/DAQGeneric/taskGUI.py:104–105, 144–146; acq4/util/live_curve.py:36–46
- **Scope:** in-diff
- **Problem:** Each dock has to follow the same protocol with `LiveCurve`: `remove()` in `taskStarted()`, `remove()` in `handleResult()`, `forget()` wherever it clears the plot, and `_clearIfSequenceStarted()` before both the live and final plots. `_clearIfSequenceStarted()` is written twice, with different flags (`clearBeforeNextPlot`, `resetInpPlots`). A dock that clears its plot without calling `forget()` leaves `LiveCurve.curve` pointing at an item no longer in the plot and `_holdsXRange` stuck on. Later `show()` calls then draw into that orphaned item and nothing appears. The next dock that adopts live curves (the Camera dock already routes its DAQ channels through DAQGeneric's path) has to copy the protocol again.
- **Importance:** 2 — the copies are short, but forgetting one call fails silently.
- **Action:** fix
- **Solutions:**
  - **F5.1** Make `LiveCurve` notice that its curve was removed, e.g. by checking whether it still belongs to `self._plot`, so `forget()` and the `clearPlots()` overrides disappear. Let it own the per-run reset (`LiveCurve.startRun()`), so docks only call `show()` and `remove()`.
  - **F5.2** At least move `_clearIfSequenceStarted` and the flag into a shared base or helper rather than writing it once per dock.

### F6. The "a partial-result call may outlive stop()" contract is restated in about seven docstrings

- **Where:** acq4/util/partial_results.py:62–69, 130–137; acq4/devices/Device.py:322–337; acq4/Manager.py:1281–1284, 1344–1353; acq4/devices/daq_result.py:36–38; acq4/devices/Camera/Camera.py:789–794; acq4/drivers/nidaq/SuperTask.py:362–366 (the analogous reader rule)
- **Scope:** in-diff
- **Problem:** The rule is that the emitter join is bounded, so a `partialResult()` or handler call may still run during `getResult()` or the next `configure()`, and an exception ends partials for the run. It is restated, in slightly different words, in the `PartialRun` class and `stop()`, `DeviceTask.partialResult`, `Task.stop`, `Task.addPartialResultHandler`, `ResultAccumulator`, and `CameraTask.partialResult`. The overlap rule is the one device authors must design around, and each copy has to change if the timeout policy changes. A copy left behind tells a device author the wrong thing about concurrency.
- **Importance:** 2 — documentation only, but it describes a concurrency contract.
- **Action:** fix
- **Solutions:**
  - **F6.1** Remove the cause: if `Task.stop()` waits for the emitter's call in progress without a bound, no call can overlap `getResult()` or `configure()`. The overlap clauses then go from every docstring, and `ResultAccumulator`'s lock no longer has to cover a stale run. The cost is that a hung handler hangs `stop()` instead of being logged; per AGENTS.md, a hang is a visible failure rather than a hidden one. Rewording or centralizing the docs instead leaves the overlap and every device's duty to tolerate it, which is why it comes second.
  - **F6.2** Keep the bounded join, but state the rule once (in `DeviceTask.partialResult`) and have the other docstrings refer to it.

### F7. LaserTask re-implements the DAQ's command-waveform downsampling

- **Where:** acq4/devices/Laser/Laser.py:917–940; acq4/devices/NiDAQ/accumulator.py:73–78, 93–108, 126–131
- **Scope:** in-diff (the lines were touched to switch helpers)
- **Problem:** `LaserTask.getResult()` finds the factor by scanning the shutter, qSwitch and pCell info for `'downsampling'`, then always mean-downsamples the power or switch waveform with floor length. `DaqChannelAccumulator` downsamples output waveforms by its own rule: `'subsample'` with ceiling length for `do`, `'mean'` for `ao`. The appended column has to match the DAQ columns in length and method, so this is one rule written twice. They already differ: `ds` is unbound if none of those three channels is recorded, and a `do`-only result with a factor that doesn't divide `numPts` makes `np.append` fail on a length mismatch. The change moved the copy from `NiDAQ.meanResample` to `meanDownsample`, but the second copy remains.
- **Importance:** 2 — the copy predates this branch, and the branch touched it.
- **Action:** fix
- **Solutions:**
  - **F7.1** Downsample the power or switch waveform through the accumulator's own rule, e.g. a `DaqChannelAccumulator(…, 'ao', cmd)` and `setOutputWaveform()`, or an exported `downsampleOutput(waveform, cmd, chanType)` in accumulator.py, with the factor from `binSize(cmd)` rather than scraped from channel info.

### F8. Camera trigger facts are re-derived in several places

- **Where:** acq4/devices/Camera/Camera.py:645 (`_ExposureEdges(bool(self.camCmd.get("triggerProtocol", False)))`), 654–657 (`params = {"triggerMode": "Normal"}; params.update(...)`), 673, 693, 815–818 (`_timedByExposure`: `camCmd["params"].get("triggerMode", "Normal")`, `camCmd.get("triggerProtocol", False)`)
- **Scope:** in-diff
- **Problem:** `configure()` merges the trigger-mode default into `params`, then applies them through `dev.setParams(..., autoCorrect=True)`. `_timedByExposure()`, which is called on every partial and at `getResult()`, repeats the `"Normal"` default against the raw command. `startsHigh` for the edge scan is captured separately in `_resetRunState()`, from the same `triggerProtocol` read that `configure()` and `_timedByExposure()` repeat. If configure's default changes, or autoCorrect changes the applied mode, frame settling and timing are decided on a different mode than the camera runs. The edge scan and the settling rule can then also disagree.
- **Importance:** 2 — a moved copy, but now on the partial-result path.
- **Action:** fix
- **Solutions:**
  - **F8.1** In `configure()`, compute `triggered` and `startsHigh` once from the merged (or applied) params and store them for the run. Have `_timedByExposure()` and `_ExposureEdges` read those stored values.

### F9. Two hand-written "stop event, bounded join, log and abandon" thread lifecycles

- **Where:** acq4/util/partial_results.py:76–149 (`PartialRun`); acq4/drivers/nidaq/SuperTask.py:41–45, 344–405 (`_readChunks` / `_joinReader`)
- **Scope:** in-diff
- **Problem:** The emitter and the reader each carry their own stop and wake events, a join with a 5 s timeout constant (`_EMITTER_JOIN_TIMEOUT`, `_READER_JOIN_TIMEOUT`), the same "log an error and continue if still alive" branch, and the same "a thread that outlives its run touches only its run's state" rule. They live in different layers and differ in detail (finish versus stop), so sharing code would cost more than it saves.
- **Importance:** 1 — fine to notice.
- **Action:** ignore
- **Solutions:**
  - **F9.1** Leave as is. Revisit only if a third such thread appears.
