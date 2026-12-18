# Bugs review: claude/partial-task-results (175c16bf..84a26ece)

Lens: bugs. Scope: the listed paths. I also read the callers and callees outside scope where tracing needed them: NiDAQ `nidaq.py`/`accumulator.py`, DAQGeneric, the driver `readInto`, the TaskRunner handler and the Camera/DAQGeneric docks.

### F1. A panic abort now waits up to 5 s on a partial-result handler before any hardware is stopped

- **Where:** acq4/Manager.py:1279–1286 (`Task.stop` calls `self._partialRun.stop(_EMITTER_JOIN_TIMEOUT)` before taking `taskLock`), acq4/Manager.py:762–775 (`abortAllTasks` → `task.abort` → `stop(abort=True)`), acq4/Manager.py:1253 (isDone timeout path), acq4/util/partial_results.py:130–150
- **Scope:** in-diff
- **Problem:** Every `Task.stop()` joins the emitter thread first, and an abort does too. The Panic Lock path is `abortAllTasks` → `abort()` → `stop(abort=True)`. It used to reach the device stops as soon as it held `taskLock`. `execute()` drops that lock during the run precisely so that "a blocking task [is not] the one thing a panic cannot stop" (Manager.py:1177–1181). Now, if a handler is running when the panic arrives, the abort waits for it to finish, or for up to 5 s, before any device task is stopped. Handlers belong to programmatic consumers, which the stated intent targets and which may do real work on the emitter thread (fits, analysis, I/O). The TaskRunner handler only emits a signal, so it is fast. The isDone timeout path (Manager.py:1253) has the same delay. An abort collects no results, so the overlap that the join is meant to prevent (a `partialResult()` call running during `getResult()`) cannot happen on this path. The wait buys nothing here and delays the hardware stop.
- **Importance:** 4. It weakens the safety path that the surrounding code was written to keep prompt.
- **Action:** fix
- **Solutions:**
  - **F1.1** On abort, stop the emitter without joining it: set the stop flag, then go straight to `taskLock` and the device stops. An abort reads no results, so nothing can overlap. Join only on the non-abort path, which collects results.
  - **F1.2** In `stop()`, stop the device tasks first and join the emitter afterwards, before collecting results. The hardware stop is then never delayed by a handler, on either path.

### F2. The emitter join gives up after 5 s and carries on, and every device then has to survive a partialResult() call that is still running

- **Where:** acq4/util/partial_results.py:130–150 (`PartialRun.stop`: `thread.join(timeout)`, then `logger.error`, then return), acq4/devices/Device.py:322–337 (contract: "the device must keep its state consistent across such overlaps"), acq4/devices/daq_result.py:36–39, 44, 59–78, 110–124, acq4/devices/Camera/Camera.py:788–808, acq4/devices/DAQGeneric/DAQGeneric.py:296–300
- **Scope:** in-diff
- **Problem:** `PartialRun.stop` waits at most 5 s. If the thread is still busy, it logs and returns, and `Task.stop` goes on to collect results; the next `execute()` can go on to reconfigure the devices. This is a wait that gives up and carries on. The cost is a set of caveats, plus a lock that exists only for this path:
  - `DeviceTask.partialResult` requires every device to tolerate overlap with `getResult()` and with the next `configure()`.
  - `ResultAccumulator` carries a lock for the case where "a call the Task stopped waiting for may still be running". That lock is held in `getResult()` across `getData()` → `SuperTask.read()`, which joins the reader thread (up to 5 s) and does DAQmx reads (up to 10 s).

  The caveat is not actually met. `CameraTask.partialResult` says a late call "touches only that run's state", but it calls `DAQGenericTask.partialResult(self)`, which uses `self._resultAcc`. That object is shared across runs and reset in `configure()`. Concrete failure when a Task with `updateInterval` is executed again (`execute()` supports reruns: `_resetPartialResults`, Camera `_resetRunState`):
  1. A late `partialResult()` from the previous run reaches `ResultAccumulator._allocate()`.
  2. It runs after `DAQGenericTask.configure()` has reset the accumulator and set `bufferedChannels = []`, but before the NiDAQ `configure()` has called `createChannels()`. DAQGeneric is configured before its DAQ, so this window exists.
  3. `_allocate()` caches `self._cols = []`.
  4. For the whole new run, `partialResult()` and `getResult()` return `None`, which means "no buffered channels". No error is raised, so the run's recording is silently missing from the result and from storage.

  On the normal path there is a second cost. A handler that calls `task.getResult()`, which the docstring allows, does the full stop, including `storeData` writes, on the emitter thread. If that takes more than 5 s, the main thread's `stop()` logs a false "handler or device did not return" error.
- **Importance:** 3. It is reachable only after a hung or slow call, but the failure is silent data loss, and the caveats spread into every device's contract.
- **Action:** fix
- **Solutions:**
  - **F2.1** Make the wait required on the result-collecting path. Join without a timeout, or raise on timeout so that `stop()` fails loudly instead of collecting results next to a live call. Together with F1 (no join on abort), a hung handler can no longer block a panic. Then drop the overlap clause from `DeviceTask.partialResult`, the "late call" caveats in Camera and `ResultAccumulator`, and the lock's reason for existing.
  - **F2.2** Weaken the contract instead: drop the promise that the emitter may outlive `stop()` and document that handlers must return promptly. This still needs F2.1's loud failure when they don't.
  - **F2.3** (Worse; listed for completeness.) Keep the timeout and harden each device, for example by not caching an empty column list in `_allocate`. This guards one symptom and leaves the overlap in every other device.

### F3. The NI-DAQ reader join also gives up after 5 s, after which two threads interleave `SetReadOffset`/`Read` on the same DAQmx task

- **Where:** acq4/drivers/nidaq/SuperTask.py:390–405 (`_joinReader`: join with timeout, log, continue), 414–430 (`read()` then calls `readInto` itself), 313 (`start()`), 445–456 (`stop()`), acq4/drivers/nidaq/nidaq.py:322–339 (`readInto` calls `SetReadRelativeTo`, `SetReadOffset` and `Read*` as separate DAQmx calls)
- **Scope:** in-diff (`nidaq.py` `readInto` is outside the listed paths but is what SuperTask calls)
- **Problem:** If the reader has not exited within 5 s, `_joinReader` sets the stop flag, logs, and returns. The callers then carry on as though it had exited:
  - `read()` immediately calls `readInto(raw[i0:], i0, 10 s)` on the same NI task that the reader may still be reading. `readInto` sets the read offset and reads in separate calls, and DAQmx serializes calls but not this pair. If the calls interleave, each thread reads at the other's offset and writes those samples into its own slice of the raw buffer. The final record then holds samples from the wrong positions, silently.
  - The reader may also set `samplesRead[key] = target` after `read()` has set it to `numPts`, so the count goes backwards.
  - `stop()` stops and unreserves the NI tasks while the reader may still be inside a read.
  - `start()` of the next run can start a second reader while the old one is mid-read on the same tasks.

  The docstrings acknowledge this ("A handler call already in progress when the join times out is not covered"; "may be inside a DAQmx read until then"). The reader reads with a 0.1 s tick and its handler is cheap, so the timeout needs a hung DAQmx call or a slow chunk handler. It is rare, but the result is corrupt data with only a log line to show for it.
- **Importance:** 3. The trigger is rare, but the outcome is silent corruption of recorded data.
- **Action:** fix
- **Solutions:**
  - **F3.1** Make the join required. Wait without a timeout (the read tick bounds the wait unless DAQmx itself hangs), or raise from `_joinReader` on timeout so that `read()`, `stop()` and `start()` fail loudly instead of reading next to a live reader.
  - **F3.2** (Worse.) Serialize `SetReadOffset` and `Read` behind a per-task lock. This stops the offset race but keeps a reader that outlives its run, and still leaves tasks stopped and unreserved under a live read.

### F4. A live curve re-enables x auto-range when it is removed, discarding a zoom the user set during the run

- **Where:** acq4/util/live_curve.py:28–33, 47–51
- **Scope:** in-diff
- **Problem:** When x auto-range is on at the first partial, `show()` pins the x range to the record span and marks it held. When the final result arrives, `remove()` → `_releaseXRange()` turns x auto-range back on without checking whether the user changed the range in the meantime. A user who zooms the time axis while the trace is coming in loses that zoom when the run ends.
- **Importance:** 2. It is a small UX regression, easily fixed.
- **Action:** fix
- **Solutions:**
  - **F4.1** Remember the range that was set. Re-enable auto-range only if the view box range is still that range, or if auto-range is still off solely because of the hold.

### F5. With exactly one exposure onset, extrapolated frame times mix the DAQ time axis with camera timestamps

- **Where:** acq4/devices/Camera/Camera.py, `CameraTaskResult._computeFrameTimes` (the `framePeriod = (times[-1] - times[0]) / (len(times) - 1)` branch)
- **Scope:** in-diff (rewritten here; the behaviour is unchanged from before)
- **Problem:** By the time this branch runs, `times[0]` has already been overwritten with `onTimes[0]`, which is on the DAQ time axis. `times[-1]` is still a camera timestamp relative to frame 0. With a single onset and more than one frame, the period and every extrapolated time are therefore off by `onTimes[0] / (n - 1)`, yet the result is flagged `precise = True`. Partial results never reach this branch (frames are capped at the number of onsets), so only final results are affected.
- **Importance:** 2. The case is rare and the error is small when the first onset is near the start of the record.
- **Action:** fix
- **Solutions:**
  - **F5.1** Compute the period from the camera timestamps before overwriting them (for example `(ts[-1] - ts[0]) / (n - 1)` on the original timestamp array).
