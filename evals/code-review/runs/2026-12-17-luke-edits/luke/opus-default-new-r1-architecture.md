# Architecture review: claude/partial-task-results (175c16bf..84a26ece)

Lens: architecture. I assumed the code works and asked whether each responsibility sits in the right place, and what machinery the change adds or has to work around.

### F1. Partial results are pushed by two new threads per run, but the existing polling loops could pull them

- **Where:** acq4/drivers/nidaq/SuperTask.py:18–19, 259–270, 313, 344–405, 414–430, 445–455; acq4/Manager.py:994, 1015–1020, 1166–1171, 1215–1254, 1279–1286, 1340–1372; acq4/util/partial_results.py:62–150; acq4/devices/daq_result.py:33–50, 100–109; acq4/devices/Camera/Camera.py:640–645, 788–808, 868–892; acq4/devices/Device.py:322–338; (callers outside the scope paths: acq4/devices/NiDAQ/nidaq.py:218–232, acq4/modules/TaskRunner/TaskRunner.py:123, 440, 828, 892, 1164, 1232)
- **Scope:** in-diff
- **Problem:** Each run now starts two threads:
  - a SuperTask reader thread, which uses a 0.1 s read tick to poll for stop, two Events, a per-run error list and a 5 s bounded join;
  - a Manager.Task emitter thread (`PartialRun`), which has a wake Event, a stop Event and its own 5 s bounded join.

  Data passes from the reader thread to the emitter thread through accumulators that other threads read without a lock. `DaqChannelAccumulator.output`/`nSettled` are published by assignment order, which relies on the GIL. Results then go from the emitter thread to the GUI through a queued signal. Three new locks follow from this: `Task._partialLock`, `ResultAccumulator._lock` and `_ExposureEdges._lock`. So do three new contracts:
  - `Task.stop()` must not be called with `taskLock` held. `isDone()` was rearranged to stop outside the lock, and `getResult()` no longer takes it. `execute()`'s `except:` path still calls `abort()` while holding `taskLock`, which is only safe because the emitter has not started at that point.
  - Every `DeviceTask.partialResult()` "must keep its state consistent" when it overlaps `getResult()` or the *next run's* `configure()`. A bounded join can leave a call running, so every device author has to reason about this. CameraTask already needs `_resetRunState` and captures `edges`/`future` locally for this reason, yet it still reads `camCmd`, `fixedFrameCount` and `bufferedChannels`, which `configure()` rewrites.
  - When the reader's join times out, `SuperTask.stop()` stops and unreserves the NI tasks while the orphaned thread may still be inside a DAQmx read on them.

  The push design also brings in a cost the description lists as a known limit: DAQmx serializes calls per task, so the TaskThread's `isDone()` waits behind the reader's blocking read. Handlers are also allowed to call `stop()` from the emitter thread. That goes against the project's existing note in TaskThread (TaskRunner.py:1196–1197, "task.stop() is not thread-safe").

  None of these threads is needed:
  - Acquisition stays `Val_FiniteSamps`, so DAQmx buffers the whole record and no thread has to keep up with it. The description says so itself: "a slow consumer delays updates but cannot lose samples".
  - Every consumer already runs a loop that polls the task. TaskThread polls `isDone()` every 1–20 ms (TaskRunner.py:1191–1203). `Task.execute(block=True)` polls every 10 ms (Manager.py:1188–1199). A non-blocking programmatic caller has to poll `isDone()` anyway.

  The cost lands on everyone who later touches Manager.Task locking, SuperTask stop and start, or any DeviceTask's run state. They inherit intermittent, timing-dependent behaviour that the tests cannot reliably catch.
- **Importance:** 4. The change adds two threads, three locks, two bounded joins and a lock-order rule. Together they push an overlap contract onto every device, when existing loops could do the work.
- **Action:** fix
- **Solutions:**
  - **F1.1** Replace push with pull on the caller's thread. Add `Task.partialResults()`, which takes `taskLock` like `isDone()` and returns `{'protocol': ..., devName: partial}` from each device's `partialResult()`. In the NiDAQ task, `partialResult()`/`settledData()` reads whatever has been acquired so far on that same thread, using `DAQmx_Read_TotalSampPerChanAcquired` (already in NIDAQmx.h) and the new `readInto(..., timeout=0)`. TaskThread calls it in its existing wait loop once per `updateInterval` and emits `sigPartialFrame` from the TaskThread. `execute(block=True)` can call registered handlers from its own wait loop, on the caller's thread.
    - What this removes: `PartialRun`, the emitter thread, `notifyPartialData`, `_EMITTER_JOIN_TIMEOUT`, the `isDone`/`stop`/`getResult` lock reshuffle, the SuperTask reader thread with its Events, chunk handler and `_READER_JOIN_TIMEOUT`, the locks in `ResultAccumulator` and `_ExposureEdges`, and the overlap paragraph in `DeviceTask.partialResult()`.
    - It also removes the DAQmx contention limit, because one thread makes all the DAQmx calls. TaskRunner's `_acceptPartialFrames` gate becomes unnecessary too: partial and final frames come from the same thread, so they arrive in order.
    - Cost: delivery is paced by the poll, which is at most 20 ms in TaskRunner. A non-blocking programmatic consumer gets partials only from its own loop.
  - **F1.2** Keep the push API but use one thread. Drop the SuperTask reader thread and have the emitter, which already wakes every interval, do the reads through the same "read what's acquired" call. This removes the reader thread, the chunk handler, `notify` and one bounded join. The emitter, its lock-order rule and the overlap contract stay, and so does the DAQmx contention with `isDone()`.
  - **F1.3** Keep both threads but make the joins unbounded, so that a hung call surfaces instead of overlapping the next run. This drops the overlap contract and the per-object locks. It is listed last because it keeps every thread and the reader-to-emitter handoff, and only guards around them.

### F2. An opt-in feature changes the final-result path for every task, including dropping NI-DAQ filtering

- **Where:** acq4/devices/NiDAQ/accumulator.py:10–24 (outside scope paths, reached via `checkCommand` in nidaq.py); acq4/devices/daq_result.py:22–140; acq4/devices/DAQGeneric/DAQGeneric.py (getResult → ResultAccumulator); acq4/drivers/nidaq/SuperTask.py:414–430; doc/source/userGuide/devices/NiDAQDevice.rst:43–66
- **Scope:** in-diff
- **Problem:** Luke's stated intent is "opt-in per task". The implementer chose a stronger contract: a partial result *is* the final result object, and settled values are bit-identical to the final ones. To meet it, the change replaces the final pipeline of every DAQGeneric, MultiClamp and Camera task with the incremental `ResultAccumulator`/`DaqChannelAccumulator` path. It also removes Bessel/Butterworth and Pointwise filtering, which cannot be computed incrementally. So users who never set `updateInterval` lose a feature, and saved protocols that request a filter now raise `ValueError`. That is a breaking change paid by everyone so that the minority who opt in get exact partials. The final-result code also now carries the partial-results design: incremental fill, settlement counts and a buffer shared with the partials. Anyone who later adds non-causal processing has to fit it into that design or work around it.
- **Importance:** 4. A per-task opt-in removes an existing feature from all tasks. The human intent does not mention removing it.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Weaken the contract. Partials become previews, and the final result comes from a final pipeline that can still filter. Settled partial values equal the final ones only when no filter is configured, and partials say so (e.g. a `filtered` flag, or no partials for filtered channels). Filtering stays for everyone.
  - **F2.2** Keep the contract, but refuse `updateInterval` on a task whose DAQ command requests a filter, instead of refusing the filter on every task. Only the opt-in tasks lose filtering.
  - **F2.3** Keep the removal as designed, as a human decision with the downstream per-channel filter scheduled. The regression ships until then.

### F3. A second repaint rate-limiter that intercepts Paint events and cannot see the GUI thread's other users

- **Where:** acq4/util/repaint_throttle.py:11–124; acq4/devices/Device.py:466–476 (`TaskGui.liveDisplayWidgets`); (callers: acq4/modules/TaskRunner/TaskRunner.py:105–108, 882–916; AnalysisModule.py:11)
- **Scope:** in-diff
- **Problem:** The change adds four pieces of throttling machinery:
  - `RepaintThrottle`, a keep-newest rate limiter. acq4 already uses pyqtgraph's `SignalProxy` for exactly this (CameraInterface.py:112, SerialMouse.py:64, DataManager).
  - `RepaintBudget`, an adaptive pacing scheme.
  - `_PaintTimer`, an event filter that re-sends each Paint event to its own widget so it can time it. Its docstring admits that filters installed later see every Paint event twice.
  - A new `TaskGui.liveDisplayWidgets()` hook on every device dock, which exists only to feed TaskRunner's budget.

  The budget protects the GUI thread only from the docks' paints. `sigPartialFrame` reaches every AnalysisModule once per emission with no throttle at all, and other modules' plots and camera views compete for the same thread without being seen. As the lens puts it, a limit that cannot see the resource's other users does not protect it. The delivery rate is already capped: the "Update every" spin box has a floor of `1/MAX_REPAINT_RATE` (TaskRunner.py:105–108). Under F1.1 each run emits at most once per interval anyway. The cost: future dock authors have to know about `liveDisplayWidgets()` and the double-filter quirk, and the event-filter re-dispatch is hard to debug when paint behaviour goes wrong.
- **Importance:** 3. It duplicates a mechanism the project already has, and it adds Qt event interception and a TaskGui API hook that protect only part of the GUI thread's load.
- **Action:** fix
- **Solutions:**
  - **F3.1** Remove `RepaintBudget`, `_PaintTimer` and `liveDisplayWidgets()`. Rely on the update-interval floor for the rate, and on `LiveCurve`'s existing peak downsampling and clip-to-view for paint cost. Docks repaint directly in `handlePartialFrame`.
  - **F3.2** If a cap separate from the interval is still wanted, put a pyqtgraph `SignalProxy(rateLimit=MAX_REPAINT_RATE)` on `sigPartialFrame` in TaskRunner, so the docks and the analysis modules are both covered. Bring back an adaptive budget only once a measurement shows it is needed, and then make it measure the whole event loop's latency rather than selected widgets' paints.

### F4. Partials and the final result share one writable buffer, and partials expose uninitialized values

- **Where:** acq4/devices/daq_result.py:22–31, 59–80, 100–140; acq4/util/partial_results.py:19–60; acq4/devices/Device.py:322–338; acq4/devices/DAQGeneric/DaqChannelGui.py:350–356 (consumer honouring `nSettled`)
- **Scope:** in-diff
- **Problem:** `ResultAccumulator` allocates with `np.empty`. Every partial and the final `TaskResultArray` wrap that same buffer without copying, and partials may be kept on other threads ("may be kept and read from any thread"). Two contracts are left to consumers:
  - "Settled values never change" holds only if no downstream code modifies the final result in place, for example storage, an analysis step, or a subclass `getResult()` that scales the result. Nothing enforces this.
  - "Only the settled part may be read": everything past `settlement()` is uninitialized memory inside an array that looks like a complete record. An AnalysisModule that calls `result['Channel':'x'].mean()` silently gets garbage.

  Every consumer (docks, analysis modules, programmatic handlers) has to know both rules, and a mistake in either produces wrong numbers, not an error.
- **Importance:** 3. Correctness relies on a contract that nothing enforces and that spans threads and every consumer.
- **Action:** fix
- **Solutions:**
  - **F4.1** Keep the writable buffer private, and wrap read-only views (`v = buf.view(); v.flags.writeable = False`) in the partial and final results. An in-place write then raises instead of corrupting what partial holders see, at no copy cost.
  - **F4.2** Truncate each partial along Time to its settled prefix, as a view. This is the common prefix: input columns settle in lockstep, and output columns are settled from the start, so the minimum is the inputs' count. A partial then contains no undefined values and is a valid MetaArray that needs no settlement contract. Cost: output columns are not shown ahead of the inputs.

### F5. DAQGeneric and MultiClamp results now require NiDAQ-only methods on the DAQ task, even with partials off

- **Where:** acq4/devices/daq_result.py:59–80, 88–95, 120–124 (calls `daqTask.channelLayout()` and `daqTask.settledData()`); implemented only in acq4/devices/NiDAQ/nidaq.py:234–244
- **Scope:** in-diff
- **Problem:** Before, DAQGeneric needed only `addChannel`/`setWaveform`/`getData` from its DAQ task. Now `ResultAccumulator._allocate()` and `_fill()` call `channelLayout()` and `settledData()` on every run, whether or not `updateInterval` is set. The DAQ-task interface grew without any declaration of it. Only the NiDAQ Task implements the new methods, so any other DAQ device, such as one supplied by an extension module (which CONTRIBUTING.md encourages), now fails in `getResult()`, even when partial results are off.
- **Importance:** 2. Only NiDAQ is in-tree, but the dependency is implicit and is not tied to whether the feature is enabled.
- **Action:** fix
- **Solutions:**
  - **F5.1** Declare the DAQ-task interface DAQGeneric relies on (`addChannel`, `setWaveform`, `getData`, `channelLayout`, `settledData`) in one place, such as a small base class or Protocol beside `ResultColumn` in daq_result.py, with numpy-format docstrings, so other DAQ devices know what to implement.
