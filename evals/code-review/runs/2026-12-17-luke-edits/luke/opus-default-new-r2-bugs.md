# Bugs review: claude/partial-task-results (175c16bf..84a26ece)

Lens: bugs. Scope: the paths listed in the assignment. I read the callers outside that scope (DAQGeneric, MultiClamp, NiDAQ device task, TaskRunner, testpulse) only to trace how the in-scope code is called.

### F1. Abort and Panic stop wait on a partial-result handler before stopping any hardware

- **Where:** acq4/Manager.py:1279–1296 (`Task.stop`: `self._partialRun.stop(_EMITTER_JOIN_TIMEOUT)` runs before `self.tasks[t].stop(abort=abort)`), acq4/Manager.py:762–775 (`abortAllTasks` → `task.abort` → `stop(abort=True)`), acq4/util/partial_results.py:130–150
- **Scope:** in-diff
- **Problem:** Every `Task.stop()` first waits up to 5 s for the emitter thread to finish the handler or device call in progress. Only after that does it take `taskLock` and stop the device tasks. This includes `abort()`, the isDone() timeout path, and the Panic Lock's `Manager.abortAllTasks()`. `addPartialResultHandler` lets programmatic consumers run any code in the handler ("may call any method of this task"). Take a consumer that spends 1–5 s analysing each partial. When the user hits Panic, or the task times out, AO/DO outputs and the camera keep running for that long before `StopTask` is reached. The partial-result machinery is display and analysis only, yet it now sits ahead of the safety stop. Before this change, abort went straight to the devices. The TaskRunner handler only emits a Qt signal, so TaskRunner runs are not visibly affected today. The path is open to every consumer the stated intent names.
- **Importance:** 4. Partial results are an opt-in display feature, and here they delay the Panic and abort hardware stop by up to 5 s.
- **Action:** fix
- **Solutions:**
  - **F1.1** On `abort=True` (and on the timeout path), only signal the emitter (set the stop flag) and stop the devices at once. Join the emitter, if at all, after the hardware is stopped. Device `stop()` does not conflict with a concurrent `partialResult()`: `ResultAccumulator` reads settled arrays under its own lock, and `SuperTask.stop` joins its own reader.
  - **F1.2** Drop the contract that handlers may take `taskLock` (call `isDone()`, `getResult()` or `stop()`). The emitter could then be stopped inside `stop()` after the device stop, in one ordered sequence. This is a narrower contract than the one the author chose, so it needs the author's agreement.

### F2. `PartialRun.stop()` gives up after 5 s and carries on; the guarantees it exists for do not hold

- **Where:** acq4/util/partial_results.py:130–150, acq4/Manager.py:994, 1285; contract pushed onto devices at acq4/devices/Device.py:332–336, acq4/devices/daq_result.py:36–45, acq4/devices/Camera/Camera.py:788–795
- **Scope:** in-diff
- **Problem:** The join on the emitter has a timeout that is only logged. `Task.stop` then goes on to stop devices and call `getResult()` while a device `partialResult()` or a handler may still be running. The docstring calls this an accepted overlap and makes every device responsible for surviving it ("the device must keep its state consistent across such overlaps"):
  - `ResultAccumulator` has a lock that exists for this path.
  - `CameraTask.partialResult` captures `_exposureEdges` and `_future` on entry for the same reason.
  - `SuperTask._readChunks` documents the same hole one layer down.

  Per the lens, a lock or caveat that exists only so the code survives a path shows the path is wrong. The join does not give the ordering it is meant to give either:
  - `stop()` clears `self._thread` before joining. A second concurrent caller sees `None` and returns immediately, without waiting at all. Examples are a Panic `abortAllTasks` thread racing the TaskThread's `getResult()`, or the isDone() timeout path racing an explicit `stop()`. That caller then goes into device `getResult()` while the emitter is mid-call.
  - After a timeout, a handler call in progress can still deliver a partial after the run's final result. In TaskRunner, `_acceptPartialFrames` stays True until the next `taskStarted`, so a late partial frame would redraw a live curve over the final plot.
- **Importance:** 3. This is a wait that gives up and proceeds. It is the pattern the project's error-handling rule forbids (AGENTS.md: no converting a failure into carrying on), and it spreads overlap-tolerance obligations across every device task.
- **Action:** ask_human (the bounded join was an implementer decision, from PR #704/#706)
- **Solutions:**
  - **F2.1** Remove the wait instead of bounding it. `stop()` sets the stop flag and returns. The one ordering consumers need, no partial after the final result, is enforced where it is consumed: TaskRunner drops partial frames for a run once `handleFrame` has its final frame, and the documented handler contract says partials may arrive until `getResult()` returns. Device `partialResult()`/`getResult()` are already serialized by `ResultAccumulator`'s lock, so the device-level overlap is safe without the join. The "next run" overlap does not arise for DAQ tasks, because tasks are not re-executed ("Can't reuse tasks yet", acq4/devices/PatchClamp/testpulse.py:144).
  - **F2.2** Make the wait required: join without timeout, so the second caller waits on the same thread object as the first. On a hang, raise loudly from the next `execute()` rather than letting it proceed. This is worse than F2.1, because a hung user handler then hangs `stop()` and abort (see F1).

### F3. `SuperTask._joinReader` times out, logs, and then reads the same NI task concurrently with the live reader

- **Where:** acq4/drivers/nidaq/SuperTask.py:390–405 (`_joinReader`), 414–429 (`read()`), 313 (`start()`), 447–449 (`stop()`)
- **Scope:** in-diff
- **Problem:** `read()` calls `_joinReader(finish=True)`. If the reader has not exited within 5 s (a DAQmx read that hangs, or a chunk handler stalled by the GIL), the code only logs "continuing without it". It then does `i0 = self._samplesRead[key]` and `readInto(raw[i0:], i0, ...)` on the same DAQmx task the reader may still be inside, using the same `_samplesRead` dict the reader still writes. `readInto` is two separate DAQmx calls, `SetReadOffset(offset)` and then `Read…`. Interleaved from two threads, one read uses the other's offset. The reader would then write samples from the wrong part of the record into `raw[i0_reader:target]`, possibly after `read()` has returned the buffer as final. The result is silently corrupt data, with only a log line. `start()` and `stop()` proceed the same way:
  - In `start()`, a reader handler still running would call `_onChunk`, which reads `self.st.raw` and the accumulators of the run being set up.
  - In `stop()`, NI tasks are stopped and unreserved under a reader that may still be in a read.
- **Importance:** 3. Unlikely to trigger, but when it does, the final data are silently wrong, and the lens names this exact wait-and-proceed pattern.
- **Action:** fix
- **Solutions:**
  - **F3.1** Make the join required. In `read()`, raise (e.g. `RuntimeError("NI-DAQ chunk reader did not exit")`) instead of reading, so the run's result fails loudly rather than racing. In `start()`, refuse to start while a previous reader is alive. In `stop()`, still stop and unreserve the tasks (hardware safety), then raise. DAQmx serializes `StopTask` behind the in-flight read anyway.
  - **F3.2** Remove the need for the timeout. The reader's only blocking call already has a 0.1 s DAQmx timeout, and `_onChunk` does bounded work, so join without a timeout. A hang then shows up as a hang at a known place rather than as corrupt data.

### F4. Ending a run re-enables X auto-range even when the user zoomed during the run

- **Where:** acq4/util/live_curve.py:30–33, 48–51; called from acq4/devices/DAQGeneric/DaqChannelGui.py:350–356, 362–363 and the MultiClamp dock
- **Scope:** in-diff
- **Problem:** On the first live update, `LiveCurve.show` sees X auto-range on, pins the X range with `setXRange` (which turns auto-range off) and sets `_holdsXRange`. If the user then zooms or pans to inspect part of the trace while the run goes on, `remove()`/`forget()` at the final result calls `enableAutoRange(x=True)` anyway. That discards the user's zoom at the end of the run. Without live updates, the final plot keeps the user's view. The class cannot tell its own range change from the user's.
- **Importance:** 2. A UI annoyance in the run where the user zooms; later runs start with auto-range off and are unaffected.
- **Action:** fix
- **Solutions:**
  - **F4.1** Record the range `LiveCurve` set. In `_releaseXRange`, re-enable auto-range only if the view's X range is still that range, which means the user has not changed it.
  - **F4.2** Do not touch the range: leave auto-range alone and accept the extra auto-range repaint as the curve grows.

### F5. A handler registered after `execute()` is silently never called

- **Where:** acq4/Manager.py `addPartialResultHandler` / `_resetPartialResults` (around lines 1344–1372)
- **Scope:** in-diff
- **Problem:** `PartialRun` copies the handler list when `execute()` calls `_resetPartialResults()`. A consumer that calls `addPartialResultHandler` after `execute(block=False)` (a natural order for a script that starts a task and then attaches analysis) gets no partials and no error. The docstring says "register before execute()", but nothing enforces it, so a missing feed looks like "this task produced no partial results".
- **Importance:** 2. A quiet no-op on a public API, with a one-line fix.
- **Action:** fix
- **Solutions:**
  - **F5.1** Raise in `addPartialResultHandler` while a run is in progress (emitter started and not stopped).
  - **F5.2** Have `PartialRun` read the task's live handler list under `_partialLock` at each emission, so late registration works.
