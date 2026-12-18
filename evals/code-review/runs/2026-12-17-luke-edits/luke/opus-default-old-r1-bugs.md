# Bugs review: partial task results (mini-rig 175c16bf..84a26ece)

Lens: bugs. Paths reviewed: acq4/util/partial_results.py, acq4/util/live_curve.py, acq4/util/repaint_throttle.py, acq4/drivers/nidaq/SuperTask.py, acq4/Manager.py, acq4/devices/daq_result.py, acq4/devices/Device.py, acq4/devices/Laser/Laser.py, acq4/devices/DAQGeneric/DaqChannelGui.py, acq4/devices/Camera/Camera.py, doc/source/userGuide/devices/NiDAQDevice.rst. To follow the call paths I also read the callers outside these paths (NiDAQ device task, accumulator, DAQGeneric, MultiClamp, TaskRunner, the nidaq driver's readInto).

I checked these and found nothing wrong with them:
- The PartialRun start/stop race when an abort arrives before `start()`.
- The emitter stopping on its own thread.
- The edge indexing in `exposureOnsets` across chunk boundaries, including the `startsHigh` case.
- That `_ExposureEdges.onsets()` clips its output to each result's own settlement.
- Frame-time parity between partial and final camera results in all three settling modes.
- The ResultAccumulator lock across overlapping partial calls, getResult and reset.
- The reader's lockstep reads and their timeout retries.
- `read()` after the reader joins.
- The lock order between ResultAccumulator and the reader's join.
- Laser opting out of partials, and its `meanDownsample` matching `meanResample`.
- The `Task.isDone()` timeout path, which now calls stop() outside taskLock.

### F1. A Panic Lock abort now waits for any partial-result call in progress before it stops hardware

- **Where:** acq4/Manager.py:1279–1286 (`Task.stop`: `self._partialRun.stop(_EMITTER_JOIN_TIMEOUT)` comes before `with self.taskLock` and the device stops); acq4/Manager.py:994 (`_EMITTER_JOIN_TIMEOUT = 5.0`); acq4/util/partial_results.py:130–149; acq4/Manager.py:762–775 (`abortAllTasks` → `task.abort()` → `stop(abort=True)`)
- **Scope:** in-diff
- **Problem:** Every `Task.stop()` first joins the emitter thread. That includes `abort()` from `Manager.abortAllTasks()`, the Panic Lock callback. When the emitter is inside a device's `partialResult()` or inside a handler, no device is stopped until that call returns or 5 s pass. The `addPartialResultHandler` docstring allows any handler. Programmatic consumers are part of the stated intent. A handler that runs analysis, or one that calls `getResult()`/`stop()` (both explicitly allowed), can easily take hundreds of milliseconds to seconds. During that time an aborted task keeps driving its outputs (shutters, lasers, stimulus waveforms). `execute()` drops taskLock before its wait loop for exactly this reason: so a running task is never "the one thing a panic cannot stop". The join brings back a panic delay, bounded but real, and the stop path does not need it. The device contract (Device.py `partialResult` docstring, ResultAccumulator docstring) already requires device tasks to tolerate a partial call overlapping `getResult()`/`configure()`. With `abort=True` no result is computed, so there is no result to protect by waiting.
- **Importance:** 3 — safety path. The delay only happens when a slow handler is in progress, but it is up to 5 s of uncommanded hardware output after a panic.
- **Action:** fix
- **Solutions:**
  - **F1.1** On `abort=True`, call `_partialRun.stop(0)` (set the stop flag, don't join) before the device stops, and join, if at all, after the devices are stopped and released. Keep the join before taskLock only for the non-abort path, where it keeps a partial call from overlapping the final `getResult()`.
  - **F1.2** Alternatively, document in `addPartialResultHandler` that handlers must return quickly and must not call `stop()`/`getResult()`. This narrows the contract instead of fixing the ordering.

### F2. The live curve re-enables x auto-range when it is removed, discarding a zoom or pan the user made during the run

- **Where:** acq4/util/live_curve.py:26–33, 36–51; acq4/devices/DAQGeneric/DaqChannelGui.py:334, 350–365
- **Scope:** in-diff
- **Problem:** On first `show()`, `LiveCurve` records `_holdsXRange = True` when x auto-range was on, and calls `setXRange`, which turns auto-range off. `remove()`/`forget()` later call `enableAutoRange(x=True)` without checking anything else. If the user zooms or pans the x axis during the run to inspect the incoming trace, the ViewBox's auto-range is already off, so nothing records that the user took over the axis. When the final result arrives (`handleResult` → `removeLiveCurve`) or the next run starts (`taskStarted` → `removeLiveCurve`), x auto-range is switched back on and the user's view is thrown away. The same path is used by the MultiClamp dock (acq4/devices/MultiClamp/taskGUI.py:31, 186–189, 345).
- **Importance:** 2 — minor UI annoyance, but the fix is easy.
- **Action:** fix
- **Solutions:**
  - **F2.1** Remember the range `LiveCurve` set (or connect to `sigRangeChangedManually`), and re-enable auto-range in `_releaseXRange` only if the view still shows that range.

### F3. A chunk-reader failure is silent until the final read, and lost entirely if the run is aborted

- **Where:** acq4/drivers/nidaq/SuperTask.py:356–388 (`except Exception as exc: error.append(exc)`), 414–422 (`read()` is the only place that raises it), 312–318 (`start()` replaces `_readerError` with a new list), 431–458 (`stop(abort=True)` never calls `read()`)
- **Scope:** in-diff
- **Problem:** When a DAQmx read (other than a read timeout) or the chunk handler raises, the reader stores the exception and exits without logging. The user only sees the live display freeze. The error only comes out when the final `read()` runs at the end of the task. If the run is aborted instead (abort button, Panic Lock, timeout), and the user is likely to abort exactly because the display froze, `read()` never runs. The next `start()` then replaces `_readerError`, so the DAQ error is never reported anywhere. AGENTS.md treats a dropped error as worse than a traceback: the user loses both the failure and its cause, here a possible hardware fault.
- **Importance:** 2 — rare (needs a non-timeout DAQmx error during a run), but when it happens the error is lost completely.
- **Action:** fix
- **Solutions:**
  - **F3.1** Log the exception in `_readChunks` when it is stored (e.g. `logger.exception("NI-DAQ chunk reader failed; partial results stopped")`), and still let `read()` raise it as now.
  - **F3.2** Additionally, in `stop(abort=True)`, log a reader error that `read()` never consumed.
