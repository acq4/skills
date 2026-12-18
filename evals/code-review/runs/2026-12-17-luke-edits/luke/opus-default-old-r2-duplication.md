# Duplication review: claude/partial-task-results (175c16bf..84a26ece)

Lens: duplication (repeated logic, rules written in more than one place, facts kept twice). I assumed the code works. Paths reviewed: the listed scope, plus the in-branch callers needed to judge it (DAQGeneric/MultiClamp/Camera task GUIs and tasks, NiDAQ device and accumulator, nidaq driver).

What is already shared well: `ResultAccumulator` gives DAQGeneric and MultiClamp one copy of the buffer, settle and final-check logic (each calls it in one line). `checkCommand`/`binSize` are the only copies of the filter-refusal and bin-size rules: the NiDAQ device, its dock and the accumulator all call them. `Task.updateInterval()` is the only parser of `updateInterval` (NiDAQ `_chunkSize` calls it). `CameraTask.partialResult()` and `getResult()` find exposure onsets through the same `_ExposureEdges`/`_exposureOnsets`, and the old `frameTimes` edge scan was deleted, not left beside the new one.

### F1. Two hand-written "stoppable worker thread, bounded join, may be abandoned" implementations

- **Where:** acq4/util/partial_results.py:62–149 (`PartialRun`: `_wake`/`_stopRequested`, stop check before each device/handler call, `stop(timeout)` join, log and leave behind); acq4/drivers/nidaq/SuperTask.py:17–22, 340–406 (`_readChunks`/`_joinReader`: `_stopReader`/`_finishReader`, stop check before each handler call, join with `_READER_JOIN_TIMEOUT`, log and leave behind); acq4/Manager.py:994, 1285 (`_EMITTER_JOIN_TIMEOUT`); a third version of the "a call that outlasts its run touches only its own run" rule in acq4/devices/Camera/Camera.py:795–797 (locals captured from `self`) and acq4/devices/daq_result.py:36–46 (lock instead)
- **Scope:** in-diff
- **Problem:** The same lifecycle rules are written twice in different styles. Each copy has its own stop event and its own rule that no callback starts once stop is set. Each has its own bounded join, its own policy for logging a thread it gives up on and leaving it running, and its own way to keep that thread away from the next run's state (a new `PartialRun` per run in one; per-run objects passed as thread arguments in the other). Each copy also carries a caveat the other does not spell out: `_readChunks` says a handler call already in progress is not covered, and `PartialRun.stop` says devices must tolerate overlap. The two timeouts are separate constants, both 5.0 s, set without reference to each other, and they add up: `Task.stop()` can wait 5 s on the emitter, then 5 s more inside `SuperTask.stop()` for the reader. A later fix to the abandonment rules (for example, guarding the gap between a hung call returning and the next stop check) has to be made in both places, and the device-side overlap handling has to keep matching both.
- **Importance:** 2 — two copies of about 20 lines each, but they are the riskiest concurrency code in the change, and the two can drift apart without anyone noticing.
- **Action:** fix
- **Solutions:**
  - **F1.1** Extract one small helper, a worker loop with `start`, `wake`, `stop(timeout)` and a stop check, that `PartialRun` and the SuperTask reader both use. The reader adds its `finish` mode and error capture on top.
  - **F1.2** At least make one join timeout derive from the other (or use one shared constant), and document their combined worst case in `Task.stop()`.

### F2. SuperTask has two read loops that write the same per-run read counts

- **Where:** acq4/drivers/nidaq/SuperTask.py:375–383 (`_readChunks`: `i0 = samplesRead[key]; readInto(raw[key][i0:target], i0, _READ_TICK); samplesRead[key] = target`), 423–428 (`read()`: the same bookkeeping with `_FINAL_READ_TIMEOUT`)
- **Scope:** in-diff
- **Problem:** Both loops do the same thing: read the next range of input samples into the raw buffer, then advance `_samplesRead`. They differ only in timeout and retry policy. A task with an update interval reads through one loop, and a task without one reads through the other, so the path tested on the rig (chunked reads) is not the path every plain task uses. Any change to offsets or bookkeeping must be made in both. The loops also share mutable state: after `_joinReader` gives up on a reader, `read()` reads the same ranges and writes `_samplesRead[key] = numPts`. The abandoned reader can then finish its `readInto` and write `samplesRead[key] = target`, which can be smaller, because nothing checks for stop between that read and the assignment. [INFERENCE: not run]
- **Importance:** 2 — small, local repetition, but there are two writers of one count and two code paths for the same read.
- **Action:** fix
- **Solutions:**
  - **F2.1** Factor `_readRange(key, raw, samplesRead, target, timeout)` and call it from both loops.
  - **F2.2** Have `read()`, when no reader is running, run the same read loop synchronously with `finish` set, so there is one read path.

### F3. `validSamples` / `validFrames` store a second copy of a length the data already has

- **Where:** acq4/devices/daq_result.py:31–34, 125 (`res['info']['validSamples'] = len(res['data'])`, "currently always the full record"); acq4/devices/Camera/Camera.py:901–903, 921–923, 937 (`validFrames = len(frames)`, also equal to `settlement()['frames']`); doc/source/userGuide/devices/NiDAQDevice.rst:65
- **Scope:** in-diff
- **Problem:** Both values are computed from the arrays stored next to them, and both are written to disk as public metadata. Today they cannot disagree, but they also tell a reader nothing new. Once early stop exists (the stated reason for adding them), every writer must keep them in step with the stored length and with `settlement()`, and every reader has to decide which of the two to trust. This was the implementer's choice, not the maintainer's: the stated intent does not ask for it.
- **Importance:** 2 — a permanent stored-format addition that repeats a fact the record already holds.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Drop `validSamples`/`validFrames` until early stop exists. Add them then, with a meaning that differs from the record length.
  - **F3.2** Keep them, but document them as equal to the stored length by definition, so a future writer knows they must be kept in step.

### F4. Each task dock repeats the live-curve lifecycle, including an identical `_clearIfSequenceStarted`

- **Where:** acq4/devices/DAQGeneric/DaqChannelGui.py:333–369; acq4/devices/DAQGeneric/taskGUI.py:103–105, 137–146; acq4/devices/MultiClamp/taskGUI.py:25, 31, 181–189, 333–346
- **Scope:** in-diff
- **Problem:** `LiveCurve` holds the curve, but the steps around it are written out by hand in each dock. Each dock has to:
  - remove the curve in `taskStarted` ("left over if the last run ended without a result");
  - call `forget()` when the plot is cleared;
  - clear the plot once per sequence before both the live and the final trace;
  - remove the curve before drawing the final trace.

  `_clearIfSequenceStarted` exists twice with the same logic under different flag names (`clearBeforeNextPlot` and `resetInpPlots`). A dock that leaves out one step shows a stale grey curve or wipes a sequence's traces, and the next dock that adds a live display has to copy all four steps.
- **Importance:** 2 — two copies today, and the steps are easy to get partly wrong.
- **Action:** fix
- **Solutions:**
  - **F4.1** Move the clear-once-per-sequence flag and the run-start and final-result hooks into `LiveCurve` (e.g. `sequenceStarted()`, `runStarted()`, `beforeFinalPlot()`, taking a clear callback), so each dock only forwards events.

### F5. Camera trigger settings are read from `camCmd` in several places, each with its own default

- **Where:** acq4/devices/Camera/Camera.py:645 (`_ExposureEdges(startsHigh=camCmd.get("triggerProtocol", False))`), 673, 693, 816–817 (`_timedByExposure` reads `triggerMode` with default `"Normal"` and `triggerProtocol` again), 654–656 (configure's own `triggerMode` default)
- **Scope:** in-diff (645 and 816–817 are new; 655, 673 and 693 already existed)
- **Problem:** Whether the camera triggers the protocol, and which trigger mode applies, are worked out again wherever they are needed. Edge detection (`startsHigh`) and frame settling/timing (`_timedByExposure`) must agree with what `configure()` actually set up. A changed default, or using the applied `newParams` instead of the requested `camCmd["params"]`, would have to be made in each copy. If the copies drift, frames get exposure-based times in one place and camera timestamps in another.
- **Importance:** 2 — the change adds two more copies of a rule that was already read in two places.
- **Action:** fix
- **Solutions:**
  - **F5.1** Work out `triggerMode` and `triggersProtocol` once in `configure()` (or as two small properties) and use them in `_resetRunState`/`_ExposureEdges`, `_timedByExposure` and the restart and start-order logic.

### F6. The raw dtype per input type is defined in SuperTask and again in the driver's `read()`

- **Where:** acq4/drivers/nidaq/SuperTask.py:21 (`RAW_DTYPES = {"ai": float64, "di": uint32}`), 247–248 (`_inputKeys` treats a task as input if its type is in `RAW_DTYPES`); acq4/drivers/nidaq/nidaq.py:302–307 (`Task.read()` default dtype by task type); acq4/drivers/nidaq/mock.py:346 (`isInputTask`), used by `SuperTask.getResult` through `isOutputTask()`
- **Scope:** in-diff (`RAW_DTYPES`); outside-diff (driver `read()`)
- **Problem:** Two rules have two sources each. The dtype for each channel type lives in `RAW_DTYPES` and in `Task.read()`'s defaults. Which tasks count as input is decided by `k[1] in RAW_DTYPES` in `_inputKeys`, but by `isInputTask()`/`isOutputTask()` in `getResult`. The claim that chunked reads equal a whole-record legacy read relies on the dtype tables matching. A change to one table would make the chunked path's dtype, and the accumulator dtypes derived from `RAW_DTYPES`, differ from the legacy path's.
- **Importance:** 1 — stable values, unlikely to change.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Have the driver's `read()` take its default from `RAW_DTYPES` (or the other way round), and use `isInputTask()` in `_inputKeys`.

### F7. Laser repeats the DAQ's downsample rule for its appended row

- **Where:** acq4/devices/Laser/Laser.py:922–938 (`ds = daqInfo[ch].get('downsampling', 1)`; `if ds > 1: meanDownsample(x, int(ds))`) vs acq4/devices/NiDAQ/accumulator.py:27–30, 93–99 (`binSize`, `_outputCount`)
- **Scope:** in-diff (the lines were edited to switch to `meanDownsample`)
- **Problem:** The appended power/switch row must be as long as the DAQ rows, but Laser restates the bin-size rule and always uses mean (floor) binning. The DAQ subsamples digital channels, which gives ceil(nIn/ds) samples. [INFERENCE] A Laser result whose DAQ rows are all subsampled digital channels, with `numPts` not divisible by `ds`, would get rows of different lengths, and `np.append` would fail. Laser has always used its own binning, so this is probably not new.
- **Importance:** 1 — narrow case, probably pre-existing.
- **Action:** ignore
- **Solutions:**
  - **F7.1** Use `binSize` and the length of the DAQ rows (`arr.shape[1]`) to size the appended row.

### F8. The partial-result threading contract is restated in about six docstrings

- **Where:** acq4/devices/Device.py:322–337, 455–463; acq4/Manager.py:1343–1353; acq4/util/partial_results.py:62–69, 130–137; acq4/devices/daq_result.py:36–38; acq4/devices/Camera/Camera.py:788–793
- **Scope:** in-diff
- **Problem:** "Runs on the emitter thread, one call at a time; `stop()` waits a bounded time, so a call may overlap `getResult()` or the next `configure()`; an exception is logged and ends partials" is written out in each of these places. The contract has already changed once in this branch (reader-thread delivery replaced by the emitter thread; `partialResultErrors` removed), and the implementer's description is now out of date. The docstrings are consistent today, but the next change has to find and update all six.
- **Importance:** 1 — documentation only, and consistent at present.
- **Action:** ignore
- **Solutions:**
  - **F8.1** Keep the full contract in `DeviceTask.partialResult` and `PartialRun`, and have the other docstrings refer to it.
