# Bugs review: partial task results (mini-rig 175c16bf..claude/partial-task-results 84a26ece)

Lens: bugs. Scope: the listed paths. I read DAQGeneric.py, NiDAQ/nidaq.py, NiDAQ/accumulator.py, drivers/nidaq/nidaq.py, Camera/taskGUI.py and TaskRunner.py to trace callers and callees, but I did not review them.

What I checked and found sound: the SuperTask chunk reader (lockstep offset reads, finish versus stop, reader errors raised by `read()`, joining the reader before any NI task is stopped or unreserved); settlement in `DaqChannelAccumulator`/`ResultAccumulator` (nSettled is written after the values; mean bins stay whole because chunks are multiples of `ds`; subsample uses ceil; the dtype probe matches what `np.concatenate` used to give); camera exposure-edge settlement (scanning edges incrementally gives the same onsets as a whole-trace scan; frames are held back to `len(onsets)`; the final frame list always extends the partial one); final DAQ data equal to the old `getData()` for unfiltered commands (DI/DO subsample, AI/AO mean, info keys); `Manager.Task.isDone()` timeout path now calls `stop()` outside taskLock; and handlers that call `stop()`/`isDone()`/`getResult()` from the emitter thread. The in-scope test files pass: 132 tests across test_task_partial_results, test_supertask_chunks, test_nidaq_task_partial, test_partial_results, test_daqgeneric_result and test_camera_partial_results, run with the acq4-gl env and no bytecode or cache written.

### F1. Every Task.stop(), including Panic Lock and timeout aborts, waits for the running partial-result handler before stopping any hardware

- **Where:** acq4/Manager.py:1279–1286 (`stop()` calls `self._partialRun.stop(_EMITTER_JOIN_TIMEOUT)` before taking taskLock and stopping devices); acq4/Manager.py:994 (`_EMITTER_JOIN_TIMEOUT = 5.0`); acq4/Manager.py:1253 (timeout abort); acq4/Manager.py:762–775 (`abortAllTasks` → `task.abort` → `stop(abort=True)`)
- **Scope:** in-diff
- **Problem:** `stop()` first joins the emitter thread for up to 5 s, and only then stops the device tasks. This holds for `abort=True` too, so the Panic Lock's `abortAllTasks()`, the TaskRunner stop button and the timeout abort in `isDone()` all leave the hardware running (DAQ outputs, laser shutter, camera) until the current handler call returns or 5 s pass. Handlers run on the emitter thread, and `addPartialResultHandler` invites programmatic consumers to do anything there, including analysis of each partial. Their running time therefore turns straight into abort latency. I measured it: with a handler that takes 3 s per partial, `task.abort()` reached the device's `stop()` after 3.00 s (script in /tmp/r2bugs/abort_delay.py, using the repo's `task_fakes`). The same happens when a handler waits on a GUI thread that is itself inside `stop()`: everything freezes for 5 s and then an error is logged. On abort the join buys nothing. No `getResult()` follows, and `DeviceTask.partialResult()` is already required to tolerate overlapping device calls, because the join is bounded anyway.
- **Importance:** 3 — this delays a safety abort, and a handler written the way the new API invites can trigger it.
- **Action:** fix
- **Solutions:**
  - **F1.1** With `abort=True`, set the run's stop request without joining (or join only after the devices are stopped), so devices stop at once. Keep the join before `getResult()` on the non-abort path.
  - **F1.2** Or weaken the contract: state in `addPartialResultHandler` that handlers must return within milliseconds and that their run time delays every stop and abort. A slow consumer would then have to hand work off to its own thread.

### F2. Partial results and the final result share one writable data buffer and one Time-axis array, so a consumer that edits a partial in place corrupts the recorded result

- **Where:** acq4/devices/daq_result.py:107–108 (`partialResult` wraps `self._buffer` and `self._timeValues`), 134–139 (`getResult` wraps the same buffer and the same time array); acq4/util/partial_results.py:41–59 (`TaskResultArray.row()` returns a writable view)
- **Scope:** in-diff
- **Problem:** Each partial (TaskRunner docks, `AnalysisModule.newPartialFrame`, programmatic handlers) wraps the live result buffer, and `asarray()`, `view(np.ndarray)`, `row()`, `result['Channel': x]` and `xvals('Time')` all return writable views of it. A consumer that does what is common on a delivered trace, such as subtracting a baseline from a partial's settled prefix (`trace -= trace[:100].mean()`) or shifting `xvals('Time')` in place, rewrites the values that `getResult()` returns and that `storeResult()` writes to disk. It can also change the values other docks and modules are shown. The old code built a fresh array per `getResult()`, and no partials existed, so this way of corrupting data is new. Nothing in the docs forbids writing; they only say which part "may be read".
- **Importance:** 2 — it needs a consumer that edits data in place (none in-tree now), but the result is silently corrupted stored data.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `partialResult()` wrap a read-only view (`v = self._buffer.view(); v.flags.writeable = False`) and give it a read-only time array, so an in-place edit raises instead of corrupting data.
  - **F2.2** Or state in `DeviceTask.partialResult` / `addPartialResultHandler` that partials must not be modified, and accept the risk.

### F3. LiveCurve turns x auto-range back on when the run ends, overriding a zoom or pan the user made during the run

- **Where:** acq4/util/live_curve.py:30–33, 36–51
- **Scope:** in-diff
- **Problem:** On first show, if x auto-range is on, `LiveCurve` pins the x range with `setXRange` and remembers `_holdsXRange`. On `remove()`/`forget()` it calls `enableAutoRange(x=True)` without condition. If the user zooms or pans the dock's plot while the live curve is shown (which is now worth doing, since data is arriving), then when the final result replaces the curve the plot jumps back to full auto-range and the user's view is lost. Before this change, a manual zoom disabled auto-range and the final trace was drawn at the user's zoom.
- **Importance:** 2 — a small GUI annoyance with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F3.1** When releasing, re-enable auto-range only if the view box's x range still equals the range that was pinned, or drop the hold when the view box emits `sigRangeChangedManually`.

### F4. Every DAQGenericTask subclass inherits a partialResult() that publishes raw DAQ columns, even when its getResult() returns something else

- **Where:** acq4/devices/Laser/Laser.py:908–909 (the hand-written opt-out); acq4/devices/Device.py:322–337 (the contract: settled part equals the final values bit for bit); the inherited implementation is in acq4/devices/DAQGeneric/DAQGeneric.py:429–431, outside the listed paths
- **Scope:** in-diff
- **Problem:** `DAQGenericTask.partialResult()` returns the accumulator's buffer for every subclass. A subclass whose `getResult()` rescales, filters, adds rows or otherwise changes data publishes partials that differ from its final result, which breaks the "settled = final" contract with no error. `LaserTask` needed a manual `return None`, which shows the trap. In-tree, MockClamp only adds info and AxoPatch200 does not override `getResult`, so both are fine. Device subclasses in extension packages (acq4 encourages these) get the wrong behavior silently as soon as a user ticks "Update every".
- **Importance:** 2 — no in-tree device is affected now, but any extension device that transforms its result will show wrong live data without any warning.
- **Action:** ask_human
- **Solutions:**
  - **F4.1** In `DAQGenericTask.partialResult()`, return None unless `type(self).getResult is DAQGenericTask.getResult` or the subclass explicitly declares its partials match, so overriding `getResult` makes a subclass opt out by default. Laser's override then becomes unnecessary.
  - **F4.2** Or keep inheriting partials and document in `DAQGenericTask`/`DeviceTask.partialResult` that a subclass changing `getResult()` values must override `partialResult()`.
