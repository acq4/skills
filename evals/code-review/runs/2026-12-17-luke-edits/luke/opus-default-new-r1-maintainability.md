# Maintainability review: partial task results (mini-rig 175c16bf..claude/partial-task-results 84a26ece)

Lens: maintainability. Scope: the eleven listed paths. I read DAQGeneric, MultiClamp, NiDAQ `nidaq.py`/`accumulator.py`/`taskGUI.py` and the tests only to check claims made in the in-scope files.

### F1. Docstrings say a leftover emitter call touches only its own run's state; nothing makes that true, and every DeviceTask has to handle overlap with the next run

- **Where:** acq4/util/partial_results.py:62–69, 130–137; acq4/devices/Camera/Camera.py:788–808; acq4/devices/Device.py:322–337; acq4/devices/daq_result.py:36–38; acq4/Manager.py:991–994, 1279–1285
- **Scope:** in-diff
- **Problem:** `PartialRun`'s docstring says "an emitter thread that outlives its run … touches only this object". `CameraTask.partialResult` says "a call that outlasts its run touches only that run's state". Neither is true. The emitter calls `DeviceTask.partialResult()` and the handlers, and those objects are shared across runs. `CameraTask.partialResult` takes `self._exposureEdges` and `self._future` at entry. It then calls `DAQGenericTask.partialResult(self)`, which goes through `self._resultAcc`, and the next `configure()` resets `_resultAcc` (DAQGeneric.py:298). A call still running from the old run can therefore pair the old run's frames and exposure edges with the new run's DAQ buffer. Someone debugging mixed-run data will trust these sentences and look elsewhere. The bigger cost is the contract behind them. `Device.partialResult` tells every future device author that a call "may still be running during getResult() or the next configure(); the device must keep its state consistent across such overlaps". Four docstrings now repeat this rule (PartialRun.stop, DeviceTask.partialResult, ResultAccumulator, CameraTask.partialResult), and Camera already gets it slightly wrong. The overlap exists only because `Task.stop()` stops waiting after `_EMITTER_JOIN_TIMEOUT` (5 s) and the next run starts anyway.
- **Importance:** 3 — the comments claim something the code doesn't do, and they hand every device a cross-run concurrency contract that is hard to meet.
- **Action:** fix
- **Solutions:**
  - **F1.1** Remove the overlap. Before a run configures its devices, wait for the previous run's emitter thread to finish (in `execute()` before `configure`, or in `_resetPartialResults`), or refuse to start while it is still alive. Keep the bounded wait only for `abort`, and have a non-abort `stop()`/`getResult()` wait until the thread exits. Then delete the overlap paragraphs from the four docstrings. This is listed first because it removes the cause. Rewording leaves the rule in place for every device.
  - **F1.2** If the bounded wait stays as it is, rewrite the docstrings to say what is true: a stale call may read the *next* run's device state. Drop "touches only this object/that run's state", and fix `CameraTask.partialResult` so it takes all of its run state, including the DAQ partial, from one snapshot.

### F2. `DeviceTask.partialResult` promises a result "otherwise shaped like getResult()'s", but partial DAQ results have empty metadata

- **Where:** acq4/devices/Device.py:325–326; acq4/devices/daq_result.py:97–107
- **Scope:** in-diff
- **Problem:** The base-class docstring is the reference for handler and analysis-module authors (`AnalysisModule.newPartialFrame` and `TaskGui.handlePartialResult` point to it). It says the partial result is shaped like the final one. `ResultAccumulator.partialResult()` builds `info=self._axes() + [{}]`: `info[-1]` has no `'DAQ'` key and no device metadata, and the units are the configured ones, not the ones reported at the end. These differences are written down only in the PR description and in the private `ResultAccumulator.partialResult` docstring. A consumer that reuses its final-result code (`result.infoCopy()[-1]['DAQ'][ch]`, sample rate, holding values) gets a KeyError or wrong units mid-run, and the documented contract says that code is fine.
- **Importance:** 3 — public extension-point docs promise more than the code delivers, so consumers will build on it.
- **Action:** fix
- **Solutions:**
  - **F2.1** Replace "otherwise shaped like getResult()'s" with what callers may rely on: settlement(), isComplete(), the same columns/axes, and settled values. Say explicitly that metadata (`info[-1]`) is not available until the final result.
  - **F2.2** Or make partials carry the same `info[-1]` as the final result. That costs device work on every emission and conflicts with metadata that is only known at the end, so F2.1 is preferable.

### F3. `validSamples` / `validFrames` are stored metadata that always equal a length, documented as "currently always the full record"

- **Where:** acq4/devices/daq_result.py:31–34, 125; acq4/devices/Camera/Camera.py:901–903, 928–938; doc/source/userGuide/devices/NiDAQDevice.rst:65
- **Scope:** in-diff
- **Problem:** Every stored record now carries `validSamples` (always `len(data)`), and every camera result carries `validFrames` (always `len(frames)`; the docstring says "i.e. every frame it holds"). The docs describe today's behaviour ("currently always the full record"), not a policy, so nobody knows what a smaller value would mean or who could produce one. The PR description says they exist for a future early-stop feature that is out of scope. Someone reading stored data, or an analysis author, has to handle a field that carries no information. Someone who later adds early stop inherits a meaning chosen before the feature was designed.
- **Importance:** 3 — permanent stored-data fields whose only documentation is a statement about the current code.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Drop both fields until a feature produces records shorter than their length. That feature can then define them. This removes the speculative contract rather than documenting it.
  - **F3.2** If they stay, delete "currently always the full record" and "i.e. every frame it holds", and state the intended meaning as policy (e.g. "samples [validSamples:] are not data; equals numPts unless the task stopped early").

### F4. New public API docstrings don't follow the project's numpy docstring rule

- **Where:** acq4/Manager.py:1344–1356 (`addPartialResultHandler`); acq4/devices/Device.py:322–337, 455–476 (`partialResult`, `handlePartialResult`, `liveDisplayWidgets`); acq4/drivers/nidaq/SuperTask.py:259–295, 415–419 (`setChunkHandler`, `rawChannelData`, `outputChannelData`, `read`); acq4/util/partial_results.py:62–150; acq4/devices/daq_result.py:22–39
- **Scope:** in-diff
- **Problem:** CONTRIBUTING.md: "Use the numpy docstring format for API documentation." The new extension points (handler registration, device-task and task-GUI hooks, SuperTask chunk API) document arguments, return shapes and threading in dense prose with `*emphasised*` names, and have no Parameters/Returns sections. For example, the shape of the handler's `result` dict and the `(data, nPts)` tuples returned by `read()` are buried mid-paragraph. The rule exists so that API reference pages are consistent and scannable. Someone writing a new device or analysis module has to read every sentence to find the signature contract.
- **Importance:** 3 — breaks a written project rule on the public extension points this feature adds.
- **Action:** fix
- **Solutions:**
  - **F4.1** Convert the public entry points listed above to numpy format (Parameters / Returns / Notes for threading). Private helpers can stay as they are.

### F5. `Task.stop()` says it "must not be called with taskLock held", but `execute()` breaks that rule itself

- **Where:** acq4/Manager.py:1279–1285, 1201–1205 (execute's `except:` → `self.abort()` while `holdingTaskLock` may be True), 1167–1181
- **Scope:** in-diff
- **Problem:** The rule is stated with no exceptions. `execute()`'s error path calls `abort()` → `stop()` while still holding `taskLock` whenever setup or start fails. This works only because the emitter thread is started as the last step before `taskLock.unlock()`, so on those paths there is nothing to join. A reader either decides there is a deadlock bug, or doesn't notice the coupling and moves `_partialRun.start()` earlier (or adds code between it and the unlock that can raise). Either way the 5 s join-under-lock stall appears with nothing pointing at its cause.
- **Importance:** 2 — a stated invariant that its own class quietly relies on not being true.
- **Action:** fix
- **Solutions:**
  - **F5.1** State the real condition ("must not be called with taskLock held while the emitter runs; execute() starts the emitter only after everything that can fail under the lock"), and add a one-line comment at the `_partialRun.start` call saying it must stay last before the unlock.

### F6. `Task.isDone()`'s timeout path now falls out of the `with` block to stop and raise; the flow is hard to follow

- **Where:** acq4/Manager.py:1215–1254
- **Scope:** in-diff
- **Problem:** The lines after the `with self.taskLock:` block (`self.stop(abort=True)`; `raise self._done`) run only because every non-timeout branch returns inside an `if not timedOut:` block. A reader has to check every branch to see that the trailing raise is the timeout path. Anyone adding an early non-returning branch inside the block will end up aborting the task by accident. The `timedOut` flag exists only so the code can leave the lock.
- **Importance:** 2 — easy to misread and easy to break when edited.
- **Action:** fix
- **Solutions:**
  - **F6.1** Put the check under the lock in a helper that returns a status (e.g. `_checkDone()` returning True/False or setting `_done` to the error), and keep the timeout handling explicit in `isDone()`: `if isinstance(self._done, Exception): self.stop(abort=True); raise self._done`.

### F7. The NI-DAQ user guide spends a paragraph on the removed filter/denoise feature

- **Where:** doc/source/userGuide/devices/NiDAQDevice.rst:46
- **Scope:** in-diff
- **Problem:** "The NiDAQ device does not filter or denoise data: tasks that request filtering are refused, and loading a saved task … raises an error naming the setting." User docs should describe what exists. The removal is already reported where users hit it: `checkCommand` raises a `ValueError` that names the setting and says to filter downstream. Users get a paragraph about a feature they can't use, and it has to be kept in sync with the error behaviour.
- **Importance:** 2 — a doc paragraph for a feature that no longer exists, already covered by the error message.
- **Action:** fix
- **Solutions:**
  - **F7.1** Delete that sentence and let `checkCommand`'s error message cover old saved tasks. Put the breaking change in the changelog/release notes if the project keeps one.

### F8. `RepaintThrottle._wait()` returns a duration but is named like a blocking action

- **Where:** acq4/util/repaint_throttle.py:105–117
- **Scope:** in-diff
- **Problem:** `_wait()` computes seconds until a paint is allowed and does not wait. At its call sites (`self._timer.start(... self._wait() ...)`, `if self._wait() > 0:`) it reads as if it might sleep. Someone changing the throttle could reasonably avoid calling it on the GUI thread, or assume `_paint` blocks.
- **Importance:** 2 — a misleading name, with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F8.1** Rename to `_delayUntilAllowed()` / `_remainingDelay()`.

### F9. `CameraTaskResult.info()` documents 'preciseTiming' without saying it is only correct after `frameTimes()` has run

- **Where:** acq4/devices/Camera/Camera.py:928–938, 966–1006
- **Scope:** in-diff (the docstring is new; the order dependence predates the change)
- **Problem:** The new docstring says `info()` "Adds 'preciseTiming'". The value is `self._frameTimesPrecise`, which stays False until `frameTimes()` has been called. A caller who calls `info()` first, which partial-result consumers are now encouraged to do, gets `preciseTiming: False` for an exposure-timed result. `asMetaArray()` happens to call `frameTimes()` first. Scanner/DeviceGui.py:482 branches on this flag.
- **Importance:** 2 — a documented field whose value depends on undocumented call order.
- **Action:** fix
- **Solutions:**
  - **F9.1** Have `info()` call `self.frameTimes()` (cached, under the same lock) before reading the flag. That removes the order dependence.
  - **F9.2** Or document "as computed by frameTimes(); False until then". This is worse because it leaves the trap in place.

### F10. `SuperTask.samplesRead()` is public API used only by tests

- **Where:** acq4/drivers/nidaq/SuperTask.py:272–295
- **Scope:** in-diff
- **Problem:** Production code gets the read count from the chunk handler's `nRead` argument. `samplesRead()` is called only in test_supertask_chunks.py, yet `rawChannelData`'s docstring tells readers to use it to know which samples are valid. A maintainer will assume a production caller depends on it, keep it in step with the reader's internal counters, and possibly use it from another thread, where it reads `_samplesRead` while the reader thread writes it.
- **Importance:** 2 — dead production API that a docstring points readers to.
- **Action:** fix
- **Solutions:**
  - **F10.1** Remove `samplesRead()`, have the tests read the handler's `nRead`, and change `rawChannelData`'s docstring to say "samples before the handler's *nRead* are valid".

### F11. `_PaintTimer` re-sends every Paint event, so event filters added to a live plot later see each paint twice

- **Where:** acq4/util/repaint_throttle.py:31–66
- **Scope:** in-diff
- **Problem:** To time painting, the filter re-sends each Paint event to the widget, so any event filter installed afterwards on a TaskRunner dock's plot viewport receives every Paint twice. This is documented only on `chargePaintsOf` and `_PaintTimer`. The person who will be surprised is the one installing an unrelated filter on a pyqtgraph viewport in some other module, and they will never read those docstrings. They will see doubled paint handling with no clue where it comes from.
- **Importance:** 2 — a non-local side effect documented only where it is created.
- **Action:** fix
- **Solutions:**
  - **F11.1** Stop timing paints by re-sending events. Charge the budget only for the throttled calls, or time paint cost where it happens (e.g. in a `paintEvent` override on the live plot's view class). That removes the side effect.
  - **F11.2** Keep the mechanism, but name it in `TaskGui.liveDisplayWidgets` (Device.py:466–476), which is where dock authors look.

### F12. Public docs commit to implementation details: which thread runs a call, delivery rate, "bit for bit"

- **Where:** acq4/devices/Device.py:327–333, 458; acq4/Manager.py:1349–1351; acq4/devices/daq_result.py:25–27, 36
- **Scope:** in-diff
- **Problem:** `DeviceTask.partialResult` says it is "Called on the parent task's emitter thread" and that settled values equal the final ones "bit for bit". `TaskGui.handlePartialResult` says it is called "at most a few tens of times per second". `addPartialResultHandler` says handlers run "on this task's emitter thread … only when some device's settlement changed". The policy callers need is: not the GUI thread, never concurrent with itself, settled values never change, and calls are rate-limited. Naming the emitter thread, the de-duplication rule and a rate turns today's mechanism into a promise. A maintainer can't change the throttle, merge emitter and reader, or send unchanged frames (as `newPartialFrame` already admits can happen) without breaking documented behaviour.
- **Importance:** 2 — overpromising in public docs, with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F12.1** Delete the particulars: "bit for bit" ("equals the values getResult() will return" says the same thing), "the emitter thread" (say "a thread other than the GUI thread, one call at a time"), "a few tens of times per second" and "only when some device's settlement changed".
