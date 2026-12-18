# Architecture review: partial task results (mini-rig 175c16bf..claude/partial-task-results 84a26ece)

Lens: architecture. Paths in scope as given; I also read the callers and callees outside them (NiDAQ device `Task`, `DAQGenericTask`, TaskRunner, AnalysisModule) to see how the in-scope pieces connect.

How it fits together now: a SuperTask **reader thread** (one per NI board) does blocking chunked reads. Its chunk handler (`NiDAQ Task._onChunk`) updates the DAQ accumulators and calls `parentTask().notifyPartialData()`. That wakes the Task-owned **emitter thread** (`PartialRun`), which calls `partialResult()` on every DeviceTask, then calls each registered handler. TaskRunner's handler emits a Qt signal, which a queued connection delivers to the **GUI thread**, where `RepaintThrottle` and `RepaintBudget` pace the dock repaints. Both new threads are stopped with a bounded join (5 s each) and may outlive their run, so a lot of the change is extra machinery to make that safe: per-run state objects passed to the threads, locks in `ResultAccumulator` and `_ExposureEdges`, the "must not hold taskLock" rule on `Task.stop()`, the rewritten `isDone()`, and the overlap contract on `DeviceTask.partialResult()`.

---

### F1. A Task-owned emitter thread pushes partials, though every consumer already polls the task on its own thread

- **Where:** acq4/util/partial_results.py:62–149 (`PartialRun`); acq4/Manager.py:994, 1015–1019, 1167–1171, 1226–1253, 1279–1286, 1344–1372; acq4/devices/NiDAQ/nidaq.py:227–232 (`_onChunk` → `parentTask().notifyPartialData()`); acq4/modules/TaskRunner/TaskRunner.py:1164, 1230–1232
- **Scope:** in-diff
- **Problem:** Partial results reach consumers through a new thread per run. The emitter wakes on a notify from the DAQ reader thread or on a timer. It calls every device's `partialResult()` and then the handlers. Every consumer already runs a loop on its own thread that polls this task: `Task.execute(block=True)` calls `isDone()` every ≤10 ms (Manager.py:1187–1200), and `TaskThread.runOnce` calls it every ≤20 ms (TaskRunner.py:1190–1203). That existing loop could fetch the partials itself. The extra thread costs:
  - **Bounded join on the abort path.** `Task.stop()` first joins the emitter for up to `_EMITTER_JOIN_TIMEOUT` = 5 s, and only then takes `taskLock` and stops any device. `Manager.abortAllTasks()` (the panic path) goes through `abort()` → `stop()`. So a slow handler, or a `partialResult()` waiting on a lock, can delay stopping hardware on panic by up to 5 s.
  - **New lock-ordering rule.** "`stop()` must not be called with `taskLock` held" (Manager.py:1282). Nothing enforces it. `isDone()` had to be restructured (the `timedOut` flag, `stop()` moved out of the lock) only to obey it.
  - **Left-behind threads.** Because the join is bounded, an emitter can outlive its run. That forces the per-run `PartialRun` object, and pushes the overlap contract onto every device (see F3).
  - **No backpressure.** Handlers run on a foreign thread. TaskRunner's handler only emits a signal, so the real queue is Qt's event queue, which has no bound. If the GUI thread stalls, every frame emitted in the meantime is queued and later delivered one by one to every `AnalysisModule.newPartialFrame`.
  - **Device layer reaches up into Manager.** The NI device task calls Manager's partial-result machinery from the driver's reader thread, so data crosses three threads: reader → emitter → GUI.

  Anyone changing `Task.stop()`, `isDone()`, the locking in `Task`, or writing a `DeviceTask.partialResult()` or a handler now has to reason about this thread. The emitter replaced the original reader-thread delivery in review-loop PR #704. That was an implementer decision, not Luke's.
- **Importance:** 4 — adds a thread, a bounded join on the panic-stop path and a lock-ordering rule, when an existing loop could do the same work.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Remove the emitter. Add a pull method, e.g. `Task.partialResults()`, which returns `{'protocol': …, devName: partial}` for devices whose settlement changed. Call it from the loops that already poll the task: TaskThread's wait loop calls it at most once per `updateInterval` and emits `sigPartialFrame`, and `execute(block=True)` calls the registered handlers from its wait loop. This removes `PartialRun`, `notifyPartialData`, `_EMITTER_JOIN_TIMEOUT`, the taskLock rule and the `isDone()` restructuring. `partialResult()` and `getResult()` then run in sequence on one thread, so the overlap contract (F3) goes away too. Handlers on the polling thread can still call `stop()` and `getResult()`, because `taskLock` is recursive and they run on the same thread. A guard or a documented contract would be worse: either one keeps the thread and every cost above.
  - **F1.2** If push delivery must stay, join the emitter without a timeout, and have the panic path stop devices without waiting for it. This removes the left-behind thread and the overlap contract, but keeps the thread, the notify chain and the unbounded Qt queue.

### F2. The SuperTask reader thread does blocking reads, and its bounded join has a documented hole

- **Where:** acq4/drivers/nidaq/SuperTask.py:18–22, 37–45, 259–270, 312–405, 414–429, 431–459; acq4/devices/NiDAQ/nidaq.py:214–232
- **Scope:** in-diff
- **Problem:** Chunked reads run on a new thread per board that blocks in DAQmx reads with a 0.1 s tick. The thread's costs:
  - **DAQmx contention.** DAQmx serializes calls per task, so `IsTaskDone` from the polling thread waits behind the reader's read. The implementer's description acknowledges this. `Manager.Task.isDone()` holds `taskLock` during that call, and so delays any `stop()` that needs the lock.
  - **Slower abort.** `SuperTask.stop()` now joins the reader before any NI task is stopped. Every abort, including the panic path, therefore waits up to a read tick plus a handler call per board before the AO waveforms stop. The description measured ≤163 ms; before this change the stop was immediate.
  - **Known hole in the bounded join.** After `_READER_JOIN_TIMEOUT` the reader is left running while its NI tasks are stopped and unreserved. The docstring at 377–378 states the hole: "A handler call already in progress when the join times out is not covered." That call is `_onChunk`, which writes the old run's samples into the NiDAQ accumulators that the next `configure()` has reset. The plumbing that hands each thread its run's buffers and events (`args=(self.raw, self._samplesRead, self._stopReader, …)`) exists only to narrow this hole.

  DAQmx can already report how many samples have been acquired, and `readInto` with timeout 0 returns those samples without blocking. Since acquisition stays `Val_FiniteSamps`, the whole record is buffered, so a reader that falls behind loses nothing. The thread is therefore not needed to avoid data loss.
- **Importance:** 3 — a second thread on the hardware path whose stop logic has a known, documented gap rather than a removed one.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Remove the reader thread. Do non-blocking reads of the samples acquired so far from the same polling call as F1.1: a NiDAQ `Task` hook called before `partialResult()` that runs `readInto(..., timeout=0)` and updates the accumulators. No thread, join, stop event, per-run argument plumbing or DAQmx cross-thread contention remains, and `stop()` stops the NI tasks at once. The final `read()` stays as it is. A larger join timeout or a longer comment is worse: it keeps the hole.
  - **F2.2** Keep the thread but join it without a timeout. Reads already time out every 0.1 s and `_onChunk` is internal, so a hang there is a bug that should surface rather than be left running. This closes the "not covered" case but keeps the contention and the abort delay.

### F3. `DeviceTask.partialResult()` must tolerate running during `getResult()` and the next `configure()`; DAQGenericTask itself does not meet that

- **Where:** acq4/devices/Device.py:322–337; acq4/util/partial_results.py:130–149; acq4/devices/daq_result.py:36–39, 59–80; acq4/devices/DAQGeneric/DAQGeneric.py:297–300, 359; acq4/devices/Camera/Camera.py:788–808, 870–890
- **Scope:** in-diff
- **Problem:** Because `PartialRun.stop()` gives up after 5 s, the base-class contract tells every device author that a `partialResult()` call "may still be running during getResult() or the next configure(); the device must keep its state consistent across such overlaps." That is a cross-thread consistency requirement on every present and future DeviceTask. It is why `ResultAccumulator` has a lock, why `_ExposureEdges` has a lock, and why `CameraTaskResult` methods now take a lock. The change's own main implementation does not meet it:
  - `DAQGenericTask.configure()` calls `self._resultAcc.reset()` and clears `bufferedChannels`. `createChannels()` (called later, from the NiDAQ device's configure) appends the channels.
  - A left-behind `partialResult()` that runs between those steps reaches `_allocate()`, which calls `_columns()` and gets `[]`. It caches `self._cols = []`, because the cache test is `is None`, not truthiness.
  - The run's `getResult()` then returns `None`, silently. [INFERENCE from reading the code; not run.] It needs a device call still running after the 5 s timeout on a Task that is executed again. TaskRunner creates a new Task per run, so this hits programmatic consumers that re-execute a Task.

  This rule cannot be checked locally, and one of the change's own implementations already breaks it. That is the cost of putting the requirement on device authors instead of removing the overlap.
- **Importance:** 3 — a concurrency obligation on every device author, which the change's own main implementation already fails.
- **Action:** fix
- **Solutions:**
  - **F3.1** Remove the overlap: no thread may call into a DeviceTask after `Task.stop()` returns (F1.1, or F1.2's unbounded join). Then delete the overlap paragraph from `DeviceTask.partialResult()`, the lock in `ResultAccumulator`, and the per-run snapshots in `CameraTaskResult`.
  - **F3.2** Weaker: keep the contract, but make `DAQGenericTask` build its columns atomically and not cache an empty column list. This fixes one instance and leaves the obligation on every other device.

### F4. A partial result has the same type as the final result but exposes uninitialized memory past its settlement

- **Where:** acq4/devices/daq_result.py:75, 97–108; acq4/util/partial_results.py:19–59; acq4/devices/Device.py:322–330
- **Scope:** in-diff
- **Problem:** The buffer is `np.empty`. `partialResult()` wraps the whole buffer, at full record length, in a `TaskResultArray`, which is a `MetaArray` with the final result's axes. Values past each channel's settlement are "undefined", which in practice means leftover memory. Only `settlement()` tells a reader where valid data ends. Slicing, `copy()` and arithmetic return a plain `MetaArray` that has lost even that. So any generic code handed a partial result reads garbage without any error. That includes the "programmatic consumers" and analysis modules the stated intent names, and wrappers such as `MockClampTask.getResult`. The intent is respected only if every reader checks settlement. This follows from the implementer's choice that "the partial result is the final result."
- **Importance:** 3 — every consumer must respect a boundary that the type does not carry, and the failure mode is silent garbage.
- **Action:** ask_human
- **Solutions:**
  - **F4.1** Publish only what is valid: a `TaskResultArray` over `buffer[:, :nCommon]`, where `nCommon` is the smallest settlement across channels, with the Time axis values sliced to match. This is still zero-copy and still bit-identical to the final values. Per-channel `settlement()` stays available. Output channels that are settled further ahead are only hidden until the inputs catch up.
  - **F4.2** Fill the unsettled part of float buffers with NaN at allocation, so a misread shows up. This does not cover DI (`uint32`) channels.

### F5. `RepaintBudget` intercepts and re-sends Paint events, a second rate-limiting mechanism that cannot see the GUI thread's other users

- **Where:** acq4/util/repaint_throttle.py:11–124; acq4/devices/Device.py:11, 466–476 (`liveDisplayWidgets`); acq4/modules/TaskRunner/TaskRunner.py:121–122, 901–908
- **Scope:** in-diff
- **Problem:** To keep live repaints from saturating the GUI thread, the change installs an event filter on the docks' viewports. The filter re-sends each Paint event through `sendEvent` so it can time it. As its own docstring says, any filter installed afterwards sees every Paint event twice, and the filter is never removed. The budget is charged only for the docks' live displays. It cannot see the GUI thread's other users: Camera module live video, other modules' plots, final-result plotting. So under real GUI load it does not back off, which is the case it exists for. It also adds a hook to the base `TaskGui` (`liveDisplayWidgets`), and with it a pyqtgraph import in `Device.py`, that every dock author has to know about. The project already rate-limits live displays another way: `FrameDisplay` (acq4/util/imaging/frame_display.py) keeps the newest frame and draws it from a fixed-rate QTimer. With that approach, newest-wins comes for free.
- **Importance:** 3 — a second throttling mechanism that reaches into Qt's event delivery and still does not see the whole resource it protects.
- **Action:** ask_human
- **Solutions:**
  - **F5.1** Drop `RepaintBudget`, `_PaintTimer` and `liveDisplayWidgets`. Pace the docks the way `FrameDisplay` does: a fixed-rate QTimer that draws the newest pending partial per dock. With F1.1 that timer, or TaskThread, can pull the newest partial directly.
  - **F5.2** If adaptive pacing is needed, measure GUI-thread load directly, for example from how late the throttle's own QTimer fires. That covers every user of the GUI thread and needs no Paint interception.

### F6. DAQGenericTask subclasses inherit a `partialResult()` that does not match their own `getResult()`

- **Where:** acq4/devices/Laser/Laser.py:908–909; acq4/devices/DAQGeneric/DAQGeneric.py:422–431; acq4/devices/MockClamp/MockClamp.py:289–293
- **Scope:** in-diff (Laser), outside-diff (MockClamp)
- **Problem:** `DAQGenericTask.partialResult()` publishes the base accumulator's result. A subclass that extends `getResult()` silently publishes partials of a different shape unless it remembers to override `partialResult()`:
  - `LaserTask` appends a power or switch column, so it opts out with `return None`. The Laser dock therefore gets no live data.
  - `MockClampTask` adds `ClampState` and `startTime` to the final result's info only.

  Anyone extending a DAQ-backed device has to maintain both methods, with no hook shared between them.
- **Importance:** 2 — an inheritance trap; today's single case was handled by opting out.
- **Action:** fix
- **Solutions:**
  - **F6.1** Give subclasses one extension point used by both paths. For example, `_resultInfo()` (already a hook) plus a way to add precomputed columns such as Laser's power waveform, which is fully settled from the start, to the `ResultAccumulator`. `LaserTask` can then delete its `getResult`/`partialResult` overrides.

### F7. The GUI's repaint rate sets the DAQ read chunk size through the acquisition command

- **Where:** acq4/Manager.py:1358–1363; acq4/devices/NiDAQ/nidaq.py:214–225; acq4/modules/TaskRunner/TaskRunner.py:104–107, 715–716
- **Scope:** in-diff
- **Problem:** `protocol['updateInterval']` is a consumer's display preference. It is clamped in TaskRunner to `1/MAX_REPAINT_RATE` "because faster would only load the GUI thread". The NiDAQ device task reads it from its parent Task to size its reads. So a GUI constant constrains how the driver reads, and every consumer of one task shares one interval.
- **Importance:** 2 — couples display pacing to acquisition, though it is simple today.
- **Action:** ignore
- **Solutions:**
  - **F7.1** With F1.1 and F2.1, make the protocol key only enable incremental settlement. Each consumer then pulls as often as it wants, and the GUI clamp stays in TaskRunner.
