# Architecture review: partial task results (mini-rig..claude/partial-task-results)

Lens: architecture. Scope: the paths listed in the assignment. I read callers and callees outside that list (NiDAQ device task, accumulator, DAQGeneric, MultiClamp, TaskRunner, AnalysisModule) only to see how the in-scope code is used.

### F1. Bounded joins on stop make every device's `partialResult()` safe to run alongside the next `getResult()`/`configure()`, and add a lock-ordering rule to `Task`

- **Where:** acq4/util/partial_results.py:130–148 (`PartialRun.stop`), acq4/Manager.py:994, 1279–1286, 1253, 1344–1356; acq4/devices/Device.py:322–337 (`DeviceTask.partialResult` contract); acq4/devices/daq_result.py:35–50, 102, 118 (lock that exists for this overlap); acq4/devices/Camera/Camera.py:640–645, 788–808 (per-run snapshot for the same reason); acq4/drivers/nidaq/SuperTask.py:356–404 (the reader has the same timeout-then-abandon policy, with its own "a handler call in progress is not covered" gap)
- **Scope:** in-diff
- **Problem:** `Task.stop()` waits at most 5 s for the emitter thread, then logs and leaves it running. The emitter can still be inside a device's `partialResult()`. So the public device contract now says a call "may still be running during getResult() or the next configure(); the device must keep its state consistent across such overlaps". Every device that implements partial results has to provide that thread-safety. In this diff that means the lock in `ResultAccumulator` and the snapshot of `_future`/`_exposureEdges` that `CameraTask.partialResult` takes at entry. Every third-party device (CONTRIBUTING encourages devices as extensions) must reason about running alongside its own next run. The handler contract also promises that a handler "may call any method of this task, including isDone(), getResult() and stop()". That promise forces a new rule on `Task` ("stop() must not be called with taskLock held"), which is why `isDone()`'s timeout path was rewritten so it calls `stop()` outside the lock. If someone later breaks that rule, the bounded join turns the deadlock into a 5 s stall plus a log line instead of a hang. The cost falls on anyone who changes `Task` locking or writes a device task. The SuperTask reader has the same pattern with its own timeout. So one run now has two separate "thread may outlive its run" contracts, and the second one admits it does not cover a chunk handler that is still running. The in-repo handler only emits a queued Qt signal, so the timeout only protects against hypothetical slow third-party handlers.
- **Importance:** 3 — the decision sets a concurrency obligation for every present and future device task and for `Task`'s locking. It is easy to get wrong and hard to test.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Join the emitter (and the reader) with no timeout. Then `partialResult()` never overlaps `getResult()`/`configure()`. Drop the overlap clause from `DeviceTask.partialResult`, the lock reasoning in `ResultAccumulator`, and the per-run snapshot in `CameraTask`. A hung handler then shows up as a hang, which fits the project's rule to let failures surface.
  - **F1.2** Narrow the handler contract: handlers must not call `Task` methods that take `taskLock` (TaskRunner's handler doesn't). That removes the lock-ordering rule on `stop()`.
  - **F1.3** Keep the bounded join. State the overlap obligation once, on `DeviceTask`, as a rule for implementers, and give the reader and emitter one shared policy instead of two.

### F2. Partial and final results expose one writable buffer to every consumer

- **Where:** acq4/devices/daq_result.py:97–138; acq4/util/partial_results.py:41–60 (`TaskResultArray`, `row()` returns a writable view); acq4/Manager.py:1344–1356 (handlers "may keep the partial results and read their settled parts from any thread at any time")
- **Scope:** in-diff
- **Problem:** Every `partialResult()` and every `getResult()` of a run wraps the same `_buffer` without copying, and the buffer is writable (`MetaArray(ndarray)` keeps the array; I checked that a write through `asarray()` changes the buffer). Before this change, only consumers of the final result shared an object. Now partial-result handlers, TaskRunner docks, `AnalysisModule.newPartialFrame` receivers and programmatic consumers each get a live alias of the data that `storeResult()` later writes to disk. The emitter thread also keeps writing into it. One in-place operation by a live-display or analysis consumer (`data -= baseline`, `result.row(ch)[:] *= scale`) silently corrupts the stored record. Nothing in the API warns about this, and the "settled part is final" guarantee cannot protect against it. Code that reads results now has to know about a sharing rule that lives in `daq_result.py`.
- **Importance:** 3 — this is a new coupling between display or analysis code and stored data. It is invisible to consumers and costs data integrity when it fails.
- **Action:** fix
- **Solutions:**
  - **F2.1** Give each result its own read-only view: `view = self._buffer.view(); view.flags.writeable = False`. Wrap that view in `partialResult()` (and in `getResult()` too if final consumers never write). Zero copy, and a write raises instead of corrupting data.
  - **F2.2** At minimum, say in `DeviceTask.partialResult`, `Task.addPartialResultHandler` and `AnalysisModule.newPartialFrame` that results share memory with the stored result and must not be modified.

### F3. Adaptive repaint budget: a Paint-event interceptor and a TaskRunner hook on every device GUI, next to the project's existing rate limiter

- **Where:** acq4/util/repaint_throttle.py:11–66 (`RepaintBudget`, `_PaintTimer`), 69–124 (`RepaintThrottle`); acq4/devices/Device.py:11, 466–476 (`TaskGui.liveDisplayWidgets`, and the module-level `pyqtgraph` import for its default); acq4/modules/TaskRunner/TaskRunner.py:901–908 (caller)
- **Scope:** in-diff
- **Problem:** Coalescing partials so the GUI shows only the newest one at ≤20 Hz is a job pyqtgraph's `SignalProxy(signal, rateLimit=…, slot=…)` already does, and acq4 already uses it (CameraInterface, DataManager, SerialMouse). On top of that the change adds a GUI-time budget. The budget needs `_PaintTimer`, an event filter that captures each Paint event of the dock's views and re-delivers it itself via `sendEvent` from inside `eventFilter`. Its own docstring notes that filters installed later see every Paint event twice. It is installed for the life of the dock and is never removed. It times every paint of those views (user zooms, final-result plots, idle repaints), not just the ones partials cause. To know which widgets to time, the base `TaskGui` gains `liveDisplayWidgets()`, a hook whose only purpose is TaskRunner's pacing. So every device GUI class now carries knowledge of how TaskRunner schedules repaints, and `Device.py` imports pyqtgraph to supply the default. What this makes harder: any change to how docks paint, adding an event filter to a dock view, or moving off pyqtgraph views. Compared with `SignalProxy`, the custom path gains adaptive slowdown for costly paints. The update interval spin box is already bounded at 1/MAX_REPAINT_RATE.
- **Importance:** 3 — new machinery that reaches into Qt event delivery and puts a module-specific concern into the device GUI base class. A simpler existing mechanism covers the main need.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Replace `RepaintThrottle`+`RepaintBudget`+`_PaintTimer` with one `pg.SignalProxy(rateLimit=MAX_REPAINT_RATE)` per dock (or a plain single-shot QTimer with latest-wins), and drop `TaskGui.liveDisplayWidgets` and the pyqtgraph import from `Device.py`.
  - **F3.2** If adaptive pacing is wanted, measure the cost of the throttled `handlePartialResult` call plus the next paint, without capturing Paint events. Keep the widget list inside TaskRunner instead of on `TaskGui`.

### F4. `DAQGenericTask` subclasses publish partial results unless they opt out, even when their `getResult()` reshapes or transforms the data

- **Where:** acq4/devices/DAQGeneric/DAQGeneric.py:422–431 (outside the listed paths, but it defines the inherited behavior); acq4/devices/Laser/Laser.py:908–909 (the opt-out this forced); acq4/devices/Device.py:322–337 (contract: the settled part "equals the values getResult() will return, bit for bit")
- **Scope:** in-diff
- **Problem:** `DAQGenericTask.partialResult()` returns the accumulator's result no matter what a subclass's `getResult()` does. `LaserTask.getResult()` appends a row, so it had to add `partialResult(): return None`. Nothing ties the two methods together. A subclass, including an out-of-tree extension device, whose `getResult()` rescales, appends or replaces data silently publishes partials whose layout or values break the contract. The final-vs-partial consistency check that would have caught this was removed in the later PRs. The only safeguard is that every author of a getResult override remembers a second method in another class.
- **Importance:** 3 — a silent contract violation that any device extending DAQGeneric can hit. CONTRIBUTING encourages such extensions.
- **Action:** fix
- **Solutions:**
  - **F4.1** Give subclasses one place to post-process that both paths go through. Per-sample transforms go in `_resultColumns()`'s `mapping`, metadata goes in `_resultInfo()`, and Laser's appended row becomes another column. A `getResult()` override then has no reason to exist.
  - **F4.2** Make `DAQGenericTask.partialResult()` return None when the subclass overrides `getResult()` and not `partialResult()`, so publishing partials becomes opt-in for subclasses that change the result.
  - **F4.3** At minimum, say in `DAQGenericTask.getResult`'s docstring that overriders must override `partialResult()` too.

### F5. Partial delivery takes two threads per run, a driver-level callback and a notify hop

- **Where:** acq4/drivers/nidaq/SuperTask.py:259–271, 344–404 (reader thread, `setChunkHandler`); acq4/devices/NiDAQ/nidaq.py:218–232 (`_chunkSize`, `_onChunk` → `parentTask().notifyPartialData()`); acq4/Manager.py:1358–1367; acq4/util/partial_results.py:62–128
- **Scope:** in-diff
- **Problem:** A settled sample travels reader thread (SuperTask) → chunk-handler callback into the device layer (downsampling on the reader thread) → `Task.notifyPartialData()` → emitter thread → `partialResult()` → `ResultAccumulator._fill`. Each thread has its own stop events, its own bounded join, its own abandon-and-log policy and its own "per-run state passed in so a stale thread can't touch the next run" scheme. Two cadences come from the same `updateInterval`: the DAQ chunk size and the emitter's own timer, which it needs anyway for camera frames. The driver class `SuperTask` now owns a thread and calls up into device code. Whoever changes start/stop ordering, error propagation or abort has two thread lifecycles to keep correct. The notify hop exists only to cut latency below one interval.
- **Importance:** 2 — it works and it is layered by callback, but it doubles the thread-lifecycle machinery that F1 describes.
- **Action:** ask_human
- **Solutions:**
  - **F5.1** Let the emitter tick drive DAQ reads: a NiDAQ device-task hook, called from `PartialRun.emit()` before `partialResult()`, reads the samples available so far into the raw buffer (`readInto` with a short or zero timeout). Then drop the reader thread, `setChunkHandler` and `notifyPartialData`.
  - **F5.2** Keep both threads, but factor the shared "stoppable per-run worker with bounded join" into one helper used by both.

### F6. The final result path now depends on new, undocumented methods of the DAQ device task

- **Where:** acq4/devices/daq_result.py:60–95, 110–125 (calls `daqTask.channelLayout()` and `daqTask.settledData()`); acq4/devices/NiDAQ/nidaq.py:234–244 (the only implementation)
- **Scope:** in-diff
- **Problem:** Before, DAQGeneric and MultiClamp needed only `getData()` from the DAQ device task to build results. `ResultAccumulator` now calls `channelLayout()` and `settledData()` on every `getResult()`, even when partial results are off. These methods exist only on the NiDAQ device `Task`, and no base class or doc describes this duck-typed interface. Anyone adding another DAQ backend has to find two more methods, and their settlement semantics, from NiDAQ's code before DAQGeneric devices produce any result at all.
- **Importance:** 2 — there is only one DAQ backend in the repo today, but the coupling is wider than the feature needs.
- **Action:** fix
- **Solutions:**
  - **F6.1** Write down the DAQ-device-task interface that `ResultAccumulator` relies on (`getData`, `channelLayout`, `settledData`) in `ResultColumn.daqTask`'s docstring, or in a small Protocol in `daq_result.py`.
  - **F6.2** Use `settledData`/`channelLayout` only on the partial path and keep `getResult()` working from `getData()` alone. This gives up the "one computation for partial and final" design, so it needs the maintainer's agreement.
