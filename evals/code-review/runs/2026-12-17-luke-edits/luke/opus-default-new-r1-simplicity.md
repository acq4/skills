# Simplicity review: claude/partial-task-results (175c16bf..84a26ece)

Lens: simplicity. Scope: the 11 listed paths. Files outside the scope (nidaq.py, accumulator.py, TaskRunner.py, the dock taskGUIs) were read only to find callers and values.

### F1. Joins with a time limit leave threads running, so every partial-result participant must handle overlapping calls

- **Where:** acq4/util/partial_results.py:62–78, 106–149 (per-run `PartialRun`, `_stopRequested` checks before every device and handler, `stop(timeout)` that leaves the thread running); acq4/Manager.py:994–995, 1285 (`_EMITTER_JOIN_TIMEOUT`); acq4/drivers/nidaq/SuperTask.py:313, 343–354, 356–405 (`start()` joins "a reader left from an unstopped previous run", the reader gets its run's buffers, counts, events and error list as arguments, `_joinReader` logs and continues); acq4/devices/daq_result.py:360–375, 426, 442 (the lock, and the comment saying "a call the Task stopped waiting for may still be running"); acq4/devices/Device.py:330–335 (the documented requirement on every DeviceTask); acq4/devices/Camera/Camera.py:788–808, 833–838, 868–891 (`partialResult` captures `edges`/`future` as locals, `_exposureOnsets` takes `edges` as a parameter, `_ExposureEdges` takes a lock)
- **Scope:** in-diff
- **Problem:** `PartialRun.stop()` and `SuperTask._joinReader()` wait 5 s and then continue while the thread is still running. Because of that one choice, a reader of this change has to keep in mind, in every file, that a `partialResult()` or chunk-handler call can still be running during `getResult()`, `reset()` and the next run's `configure()`/`start()`. The code is shaped around that case:
  - per-run state objects;
  - threads that receive their run's state as arguments;
  - local copies of `self._exposureEdges`/`self._future`;
  - a lock in `ResultAccumulator` and another in `_ExposureEdges`;
  - stop checks before each device and each handler;
  - a docstring requirement that every future `DeviceTask.partialResult()` must keep its state consistent across such overlaps.

  Only two threads can outlive these joins:
  - The NI reader. Its DAQmx reads time out every 0.1 s, and its only handler is `NiDAQ.Task._onChunk`, which updates the accumulators and sets an event.
  - The emitter. The one production handler, `TaskRunner._emitPartialFrame`, emits a Qt signal.

  A thread still running after 5 s is therefore a hang bug. AGENTS.md's rule is to show failures, not continue past them, and here the code continues with a thread still running in the background instead of reporting the hang.
- **Importance:** 3 — the overlap rule spreads to every current and future device task and adds two locks plus per-run plumbing, all to handle a state that only a bug can cause.
- **Action:** ask_human — this challenges the implementer's decision in 9c4008809 ("bound the emitter join so a hung handler cannot stall Task.stop()") and the matching reader timeout.
- **Solutions:**
  - **F1.1** Join without a time limit: `thread.join()` in `PartialRun.stop()` and in `SuperTask._joinReader()`. A call then never overlaps the next one or `getResult()`. Changes this allows:
    - Drop the `ResultAccumulator` lock and the `_ExposureEdges` lock.
    - Drop the `edges` parameter and local copies in Camera.
    - Drop the "may still be running" text in `Device.partialResult` and `ResultAccumulator`.
    - Drop the defensive `_joinReader()` at the top of `SuperTask.start()`.
    - Let `_readChunks` use `self.raw`/`self._samplesRead` directly.

    A hung handler then hangs `Task.stop()`, where it can be seen. That is better than F1.2, which keeps the overlap rule.
  - **F1.2** Keep the time limit, but raise when the thread is still alive instead of logging and continuing. This bounds the hang but keeps the obligation for devices only partly. It removes less.

### F2. `SuperTask` reads the end of the record in two ways: the reader's "finish" mode and `read()`'s own final read

- **Where:** acq4/drivers/nidaq/SuperTask.py:42, 346, 350, 356–389 (`finish` argument, `target = nPts if finish.is_set() else …`), 390–405 (`_joinReader(finish=…)`), 414–429 (`read()`)
- **Scope:** in-diff
- **Problem:** `read()` asks the reader to read all remaining samples (`_joinReader(finish=True)`). It then still loops over every input task and reads whatever the reader did not get, using `_FINAL_READ_TIMEOUT`. The second path alone is enough. Samples read there settle anyway, because `NiDAQ.Task.getData()` calls `DaqChannelAccumulator.finalize()`, which settles the rest of the channel. So the extra chunk-handler call that finish mode buys changes nothing in the result. The reader therefore needs two events, a mode argument and a target branch that a reader of the code has to work through.

  The finish mode also lets the 5 s join limit run out while the reader is still legitimately reading a long remaining acquisition. `read()` then calls `readInto` on the same NI task as the still-running reader. Without the mode, that cannot happen.
- **Importance:** 3 — one mechanism, an `Event` and a parameter with no effect on results, and it creates a two-reader case.
- **Action:** fix
- **Solutions:**
  - **F2.1** Make `read()` call `self._joinReader()` (stop only, which takes at most one 0.1 s tick plus one handler call). Then keep its existing remainder loop. Delete `_finishReader`, the `finish` arguments and the `target = nPts` branch.

### F3. An adaptive GUI-time budget with a Paint-event timer, beyond the stated ~20 Hz throttle

- **Where:** acq4/util/repaint_throttle.py:11–66 (`RepaintBudget`, `_PaintTimer`), 69–124 (budget handling inside `RepaintThrottle`); acq4/devices/Device.py:466–476 (`TaskGui.liveDisplayWidgets`); callers in acq4/modules/TaskRunner/TaskRunner.py:121, 902–909 (outside scope)
- **Scope:** in-diff
- **Problem:** The described need is "repaints are throttled to ~20 Hz". On top of a rate-limited throttle, the change adds:
  - a budget shared by all docks, with an `idleFactor`;
  - `readyAt` arithmetic;
  - an event filter that re-sends every Paint event of the watched widgets to itself so it can time them. Its own docstring warns that filters installed later see each Paint event twice.
  - a new `TaskGui` hook that dock authors must override correctly, or their paints are charged to the budget incorrectly.

  To follow a live repaint, a reader has to understand all four. The live displays this change adds keep their paint cost small already: `LiveCurve` uses peak downsampling with `setClipToView`, and the camera dock shows one frame per repaint. No dock in the diff needs paint-cost feedback.
- **Importance:** 3 — two classes, an event-filter trick and a public `TaskGui` method for a need the change doesn't show.
- **Action:** ask_human — this challenges implementer decisions 13cd82195 and 1422f4f41 (an adaptive repaint budget that times viewport paints).
- **Solutions:**
  - **F3.1** Keep only `RepaintThrottle` at a fixed maximum rate, and measure the minimum interval from the end of `fn()` so slow calls space themselves out. Delete `RepaintBudget`, `_PaintTimer`, `chargePaintsOf` and `TaskGui.liveDisplayWidgets`.
  - **F3.2** Keep a budget, but charge only the time of the throttle's own `fn()` calls. This drops `_PaintTimer`, `chargePaintsOf` and `liveDisplayWidgets`, and keeps a cost-based slowdown.

### F4. Public result metadata that nothing reads: `isComplete()`, `validSamples`, `validFrames`

- **Where:** acq4/util/partial_results.py:27–38, 49–51; acq4/devices/daq_result.py:355–358, 449, 461–462; acq4/devices/Camera/Camera.py:808, 896–902, 909, 916–937; acq4/devices/Device.py:325; doc/source/userGuide/devices/NiDAQDevice.rst:65
- **Scope:** in-diff
- **Problem:**
  - Nothing in the codebase calls `isComplete()`. A consumer always knows whether it holds a partial (it came through a partial-result handler) or a final result (it came from `getResult()`). Even so, the result types carry a `complete` constructor argument and field, and the API is documented as public.
  - `validSamples` is "currently always the full record", i.e. always equal to `numPts`. `validFrames` always equals the number of frames in the result. Both are written into every stored data file and promised as public metadata, but they carry no information today. They exist only for a possible early stop that the description says is out of scope.

  Readers and future maintainers must treat all three as contracts to keep, with no user.
- **Importance:** 3 — a permanent data-file field that always repeats another value, plus a public API with no caller. Adding them later, when early stop exists, costs about the same, and files without the field would simply mean the full record.
- **Action:** ask_human — the description says `validSamples` is deliberately kept "so it can be added later", and 1422f4f41 documents all three as public.
- **Solutions:**
  - **F4.1** Delete `isComplete()`/`complete`, `validSamples` and `validFrames`, and remove them from the documentation. Add `validSamples` together with early stop.
  - **F4.2** Keep `validSamples`/`validFrames` but drop `isComplete()`/`complete`, which no consumer needs.

### F5. `CameraTask._frameSettling()` returns string codes that one caller turns back into branches

- **Where:** acq4/devices/Camera/Camera.py:801–808, 820–831
- **Scope:** in-diff
- **Problem:** `partialResult()` calls `_frameSettling()`, which returns `'fixed'`, `'exposure'` or `'timestamps'`. `partialResult()` then branches on those strings. To follow the code, a reader maps each condition to a string and back. There is no other consumer of the codes.
- **Importance:** 2 — a small, easy reduction.
- **Action:** fix
- **Solutions:**
  - **F5.1** Branch directly in `partialResult()`, in this order:
    - `if self.fixedFrameCount is not None: arrived = []`
    - `elif self._timedByExposure(): arrived = peek[:len(onsets)]`
    - `else: arrived = peek`

    Move `_frameSettling`'s docstring there as comments, and delete the method.

### F6. `Task._partialLock` guards a handler list that the contract says only changes before `execute()`

- **Where:** acq4/Manager.py:1015–1019, 1344–1356, 1369–1372
- **Scope:** in-diff
- **Problem:** `addPartialResultHandler()` says "register before execute()", and `_resetPartialResults()` copies the list into each new `PartialRun`. Once a run starts, the emitter never reads `_partialHandlers`. So the lock only guards registration from another thread during `execute()`, which the documented contract rules out. A reader still has to ask which threads race on this list.
- **Importance:** 2 — an extra lock for a state that cannot happen under the stated contract.
- **Action:** fix
- **Solutions:**
  - **F6.1** Drop `_partialLock` and its two `with` blocks.

### F7. `SuperTask.read()` returns `(data, nPts)` tuples, but its only caller uses just the data

- **Where:** acq4/drivers/nidaq/SuperTask.py:414–429, 464, 474
- **Scope:** in-diff
- **Problem:** `read()` was rewritten. It still returns `{key: (raw.T, self.numPts)}`, where the second element is always `self.numPts`. Its only caller, `getResult()`, takes `readData[k][0]`. The reader has to wonder whether the count can differ.
- **Importance:** 2 — a leftover from the old shape, with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F7.1** Return `{key: raw.T}`, and use `readData[k]` in `getResult()`.

### F8. Methods and parameters that only tests use

- **Where:** acq4/drivers/nidaq/SuperTask.py:293–295 (`samplesRead()`); acq4/util/repaint_throttle.py:79 (`maxRate`; production always uses the default), 102–103 (`isPending()`); acq4/util/partial_results.py:80 (the `name` default; the only caller always passes a name)
- **Scope:** in-diff
- **Problem:** These add public surface that no production caller uses. Readers may take them for supported API.
- **Importance:** 1 — test seams are cheap. Noted only.
- **Action:** ignore
- **Solutions:**
  - **F8.1** Leave them as they are, or make `name` a required argument of `PartialRun.start()`.
