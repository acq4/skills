# Maintainability review: claude/partial-task-results (175c16bf..84a26ece)

Lens: will the next person to read, debug or change this code understand it (assuming it works)?

Overall the new code is well commented. Most docstrings state real contracts and match the code: `TaskResultArray` really does return plain `MetaArray` from slicing, `copy()` and arithmetic; `SuperTask._joinReader` and `stop()` describe the reader-outlives-timeout case accurately; the `LiveCurve` and `RepaintThrottle` docs match their behaviour. The findings below are the places where a reader would come away with the wrong idea.

### F1. The PR description (and one docstring) still describe the design that #704/#706 replaced

- **Where:** PR description ("How it works", "API", "Loud failures", "TaskRunner", "Not verified / known limits"); acq4/modules/TaskRunner/analysisModules/AnalysisModule.py:24–31 (in the branch diff, outside the assigned paths)
- **Scope:** in-diff
- **Problem:** The description will become the merge record of what this change does. Much of it describes code that no longer exists:
  - `addPartialResultHandler` handlers are "called on the DAQ reader thread". They now run on `PartialRun`'s emitter thread (partial_results.py:62–150).
  - `Task.partialResultErrors`, `DeviceTask.settleSpecs()`/`SettleSpec`, the `partialsFailed` flag and the red `!` button do not exist (grep finds none).
  - "getResult() logs and raises" if settled values, layout or dtype disagree with the final data. No such comparison exists. `ResultAccumulator.getResult` (daq_result.py:113–139) only checks that every column is fully filled, because partial and final results share one buffer.
  - "Partials are driven by DAQ chunks: tasks with no buffered DAQ channels get none" is no longer true. The emitter also wakes every `interval` (partial_results.py:80–88).
  - "A channel whose live update failed is finished by the same computation" no longer applies. A failing device or handler now ends partial results for the whole run.

  `AnalysisModule.newPartialFrame` still says "A frame is also sent when an error is reported, so it may omit devices or repeat unchanged results". TaskRunner sends no such frames any more (TaskRunner.py:1232 emits only from the handler).

  Someone bisecting or extending this later would look for the error reporting, settle specs and consistency check, and would wrongly conclude they had been deleted by mistake. An analysis-module author would write code to handle error frames that never arrive.
- **Importance:** 3 — this is the record of intent and decisions, and it is now wrong about threads, the API and how failures are handled.
- **Action:** fix
- **Solutions:**
  - **F1.1** Rewrite the PR description against the current code: emitter thread, interval wake-ups, a failure ends that run's partials, no consistency check. Drop the error-frame sentence from `newPartialFrame`'s docstring.

### F2. The rule that `Task.stop()` must not be called with `taskLock` held is unchecked and contradicted nearby

- **Where:** acq4/Manager.py:1015–1016, 1206, 1280–1286, 1344–1356; acq4/util/partial_results.py:130–150
- **Scope:** in-diff
- **Problem:**
  - The `stop()` docstring says it "Must not be called with taskLock held". Nothing enforces this.
  - `execute()`'s own `except:` path calls `self.abort()` → `stop()` while still holding `taskLock` (line 1206, during configure/start). That is safe only because the emitter has not started yet at that point, and nothing says so.
  - The `__init__` comment says the partial-result state "never involve[s] taskLock". Yet `addPartialResultHandler` explicitly allows handlers to call `isDone()`, `getResult()` and `stop()`, which all take `taskLock`.

  The old code had `with self.taskLock: self.stop()` in `getResult()`; this change removed it. A maintainer who restores that pattern, or adds a similar caller, gets two things whenever a handler touches the task: a 5 s stall, then the error "A partial-result handler or device did not return within 5 s". That message blames the handler, not the caller holding the lock, which sends the debugging in the wrong direction.
- **Importance:** 3 — an invisible locking rule whose violation produces a delayed, misattributed error.
- **Action:** fix
- **Solutions:**
  - **F2.1** Enforce the rule. For example, record the thread holding `taskLock`, or try a non-blocking acquire from another thread, and raise in `stop()` when the calling thread holds it. Then add a one-line comment at line 1206 saying why that call is allowed (the emitter is not started yet).
  - **F2.2** At minimum, reword the `__init__` comment: the partial-result machinery does not take `taskLock`, but handlers may. Also have the `PartialRun.stop` timeout message mention that the caller may be holding a lock the handler needs.

### F3. `DeviceTask.partialResult` promises a result "shaped like getResult()'s", but DAQ partials carry no metadata

- **Where:** acq4/devices/Device.py:322–337; acq4/devices/daq_result.py:99–111; acq4/devices/Camera/Camera.py:928–938
- **Scope:** in-diff
- **Problem:** The base-class contract is the one dock and analysis-module authors read. It says the partial result "is otherwise shaped like getResult()'s".
  - `ResultAccumulator.partialResult` documents (lower down, where consumers will not look) that "Its info holds only the Channel and Time axes": `info[-1]` is `{}`.
  - According to the implementer's notes, units are the configured units rather than what the hardware reports.
  - A camera partial reports `preciseTiming` from `_frameTimesPrecise`, which stays `False` until `frameTimes()` has run.

  A developer who follows the base contract and reads `result._info[-1]['DAQ'][ch]['downsampling']`, clamp state or `ClampState` in `handlePartialResult` or `newPartialFrame` gets a `KeyError` on every partial. Only the final result would work.
- **Importance:** 3 — the public contract misstates what consumers may read, and the mismatch only shows up while a task is running.
- **Action:** fix
- **Solutions:**
  - **F3.1** State in `DeviceTask.partialResult`, `TaskGui.handlePartialResult` and `AnalysisModule.newPartialFrame` that a partial result's metadata (`info[-1]`, and the units read from hardware) is absent or provisional until the final result. Only the axes and settled values are meaningful.
  - **F3.2** Or fill `info[-1]` with the metadata already known at configure time, so that the docstring becomes true.

### F4. Partial-result failure logs name neither the task nor the stuck handler or device

- **Where:** acq4/util/partial_results.py:91–100, 141–150
- **Scope:** in-diff
- **Problem:**
  - `"Partial results stopped for this run"` is logged with a traceback but without the task id.
  - `"A partial-result handler or device did not return within %g s"` gives neither the task nor which of the N devices or handlers was running.

  With several tasks in flight (TaskRunner sequences, programmatic consumers), whoever reads the log cannot tell which run lost its live updates, or which callable hung. The hang message has no traceback at all. Both the thread name (`"Task partial results (Task[id])"`) and the callable being called are available here.
- **Importance:** 2 — easy to fix, and the hang case otherwise leaves nothing to go on.
- **Action:** fix
- **Solutions:**
  - **F4.1** Have `emit()` record the device name or handler currently being called, and include it and `self._thread.name` in both log messages.

### F5. A handler registered after `execute()` is silently ignored for that run

- **Where:** acq4/Manager.py:1344–1356, 1369–1372
- **Scope:** in-diff
- **Problem:** `_resetPartialResults()` copies the handler list when `execute()` starts. `addPartialResultHandler` called afterwards only appends to `self._partialHandlers`, so the running `PartialRun` never calls the new handler.

  For a programmatic consumer (part of the stated intent), `task.execute(block=False); task.addPartialResultHandler(fn)` is a natural order. It produces no partials and no error, only the phrase "register before execute()" in a docstring. The debugger sees a handler that is registered but never called.
- **Importance:** 2 — a silent no-op on an obvious misuse of a new public API.
- **Action:** fix
- **Solutions:**
  - **F5.1** Raise `RuntimeError` from `addPartialResultHandler` while a run is in progress (between start and stop).

### F6. `validSamples` / `validFrames` are permanent stored metadata that currently just repeat the array length

- **Where:** acq4/devices/daq_result.py:31–34, 125; acq4/devices/Camera/Camera.py:901–903, 937; doc/source/userGuide/devices/NiDAQDevice.rst:65
- **Scope:** in-diff
- **Problem:**
  - `validSamples` is set to `len(res['data'])`, and `getResult` raises unless every column has exactly that length.
  - `validFrames` is `len(frames)`.

  Neither can ever differ from the data's own shape. Every saved file now carries them, and anyone writing analysis code will reasonably assume a stored "valid" count can be smaller than the record and add handling for truncated data that cannot occur. The docs say "currently always the full record". The fields exist for a possible future early-stop feature that this change explicitly leaves out of scope. This was the implementer's choice.
- **Importance:** 2 — a misleading field written to disk indefinitely, with no behaviour behind it yet.
- **Action:** ask_human
- **Solutions:**
  - **F6.1** Drop both fields until early stop exists; add them together with the code that can make them smaller than the record.
  - **F6.2** Keep them as a deliberate forward-compatible format decision, and record that decision (who made it and why) in the PR description.

### F7. The `frameTimes()` docstring hides the single-onset fallback, which mixes time bases

- **Where:** acq4/devices/Camera/Camera.py:969–1006
- **Scope:** in-diff
- **Problem:** The new docstring says frames after the last exposure edge "are extrapolated at the mean edge period". With exactly one onset there is no edge period. The code then falls back to `(times[-1] - times[0]) / (len(times) - 1)` (line 998), after `times[0]` has already been overwritten with the DAQ onset time (line 993). So the period mixes a DAQ-axis time with a camera-timestamp time.

  This ordering predates the change, but this block was rewritten and re-documented here. Someone trusting the docstring would not know the fallback exists, or that it is off by `onTimes[0] / (n - 1)`.
- **Importance:** 2 — rare case (a final result with a single settled onset plus more frames), but the docstring hides it.
- **Action:** fix
- **Solutions:**
  - **F7.1** Compute the fallback period from the camera timestamps before overwriting `times[:len(onTimes)]`, and mention the single-onset case in the docstring.
