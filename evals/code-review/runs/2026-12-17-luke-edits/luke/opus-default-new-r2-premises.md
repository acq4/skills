# Premises review: claude/partial-task-results (175c16bf..84a26ece)

Lens: the requirements and contracts that force the most complexity into the change, and whether what they buy is worth what they cost.

The contracts behind most of the change are:
- **"Settled means final, bit for bit"** (`DeviceTask.partialResult`, `SettlementMixin`, `ResultAccumulator`, `DaqChannelAccumulator`).
- **"The partial result is the final result's buffer"** (`TaskResultArray` wrapping one buffer per run).
- **Bounded joins that leave threads running.** Two of them: `Task.stop()` → `PartialRun.stop(5 s)` and `SuperTask._joinReader(5 s)`. Each one makes every implementer tolerate overlapping calls.
- **A handler "may call any method of this task".**
- **A GUI-time budget measured by re-sending Paint events.**

I followed each contract to the code that finally uses it:
- **Docks** use the live curve and the newest camera image, then replace them with the final plot.
- **No analysis module** overrides `newPartialFrame`.
- **No programmatic consumer** exists in the tree. Early stop is explicitly out of scope.

So the strongest guarantees (bit-exact final values, final frame times, `validSamples`, `isComplete()`) have no current reader. The intent does mention "programmatic consumers", so exactness for plain channels is worth keeping. The findings below are the places where a contract costs more than it buys, or where it forced something that wasn't needed at all.

---

### F1. The "settled = final" contract was used to justify removing NI-DAQ filtering and denoising for everyone, but the contract doesn't require that removal

- **Where:**
  - acq4/devices/NiDAQ/accumulator.py:10–24 (`checkCommand`)
  - acq4/devices/NiDAQ/nidaq.py:169, 292–298 (old `getData` filter/denoise path and `lowpass`/`denoise` deleted)
  - acq4/devices/NiDAQ/taskGUI.py:30–66 (controls removed; `restoreState` raises)
  - acq4/devices/NiDAQ/TaskTemplate.ui (−251 lines)
  - doc/source/userGuide/devices/NiDAQDevice.rst:46–48, 61–65
- **Scope:** in-diff
- **Problem:** Luke's stated intent is a feature that is opt-in per task. Bessel/Butterworth filtering and Pointwise denoising are instead removed for every task, whether or not it asks for partial results:
  - A command with `filterMethod`/`denoiseMethod` other than `'None'` now raises at task creation.
  - Loading a saved task that uses a filter raises in `restoreState`.
  - Stored data loses the `filterMethod`/`denoiseMethod` metadata.

  The implementer's reason is that these filters "could not be made exact while streaming". But the contract only says a settled value must equal the final value. It does not say every channel must settle while the task runs. A filtered channel can report `nSettled = 0` until `getData()` and then be computed in full by `finalize()`, exactly as before. That stays exact, keeps the feature, and costs a few lines in `DaqChannelAccumulator`:
  - `update()` returns early for a filter method.
  - `finalize()` runs the old filter, then downsamples and denoises.

  So the removal follows from a stronger premise than the one written down ("every channel must stream"), and nothing in the intent asks for that stronger premise. The removal also bundles an unrelated breaking change into this PR. CONTRIBUTING.md says: "Pull requests should include only a focused and related set of changes."
- **Importance:** 5 — removes a user-facing feature and breaks saved protocols, contradicting the human's "opt-in per task" intent; breaks a written project rule; no human decision recorded.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Restore filtering and denoising. Filtered channels stay unsettled until `getData()`, then `finalize()` computes them whole with the old code; unfiltered channels keep streaming exactly. Drop `checkCommand`'s filter refusal and the doc/UI removal. This removes the need for the breaking change rather than documenting it.
  - **F1.2** If Luke wants live curves for filtered channels too, weaken the contract for those channels only: they publish an unfiltered preview that is marked as not final (for example, a separate `preview` settlement). Costs a second notion of settledness.
  - **F1.3** If Luke does want filtering moved downstream of the DAQ, move the removal into its own PR with its own decision and migration note. Worse than F1.1 because users lose the feature until that downstream filtering exists.

### F2. The bounded joins in `Task.stop()` and `SuperTask` leave threads running, and that forces an "overlapping calls" contract onto every DeviceTask

- **Where:**
  - acq4/Manager.py:994, 1279–1286
  - acq4/util/partial_results.py:62–70, 130–149
  - acq4/devices/Device.py:322–337 (the `partialResult` contract: "a call may still be running during getResult() or the next configure(); the device must keep its state consistent across such overlaps")
  - acq4/devices/daq_result.py:36–45 (lock exists for this)
  - acq4/devices/Camera/Camera.py:640–644, 788–808 (`_resetRunState`, capturing `edges`/`future` locals)
  - acq4/drivers/nidaq/SuperTask.py:19, 344–405, 446–455 (per-run buffers and events passed as args, replaced per run; "A handler call already in progress when the join times out is not covered")
- **Scope:** in-diff
- **Problem:** Both `PartialRun.stop()` and `SuperTask._joinReader()` wait 5 s, log, and carry on while the thread may still be inside a device call or a DAQmx read. That one choice spreads complexity outward:
  - `DeviceTask.partialResult` (a base interface that every future device implements) has to promise to survive overlap with `getResult()` and with the next run's `configure()`.
  - `ResultAccumulator` needs a lock.
  - The camera task has to snapshot per-run state into locals.
  - SuperTask has to allocate fresh `Event`s and buffers per run and pass them to the thread as arguments.
  - Still, an in-progress chunk handler can run against the next run ("not covered").
  - SuperTask's promise that the reader stops before any NI task is stopped or unreserved becomes "unless it outlives the timeout".

  What the timeout buys is a stop that doesn't hang when a handler or device call hangs. But the only handler is TaskRunner's non-blocking signal emit, and the only `partialResult()` implementations take a short private lock. A hang there is a bug, and AGENTS.md asks that failures surface, not that the program keep running past them. Waiting until the thread finishes (or raising on timeout) removes the overlap contract, the per-run capture, and the "not covered" gap.
- **Importance:** 3 — a concurrency obligation on a foundation interface that buys protection only against a hypothetical hang.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Join both threads without a timeout. The emitter already checks `_stopRequested` before every device and handler call, so the join is short. Then drop the overlap clauses from `DeviceTask.partialResult`, `PartialRun.stop`, `ResultAccumulator` and `CameraTask.partialResult`, and the per-run argument capture in `SuperTask._readChunks`.
  - **F2.2** Keep the timeout but raise on expiry instead of continuing, so the overlap is never in spec and implementers needn't handle it.
  - **F2.3** Keep the current behaviour and document it. This is what the branch does now, and it is the worst option: the caveat describes the hazard instead of removing it.

### F3. `RepaintBudget` / `_PaintTimer` is a GUI-time heuristic with a knob nobody sets, measured by re-sending Paint events, and it adds a method to every TaskGui

- **Where:**
  - acq4/util/repaint_throttle.py:11–66, 79–124
  - acq4/devices/Device.py:466–476 (`liveDisplayWidgets`)
  - acq4/modules/TaskRunner/TaskRunner.py:121–122, 901–908
- **Scope:** in-diff
- **Problem:** On top of a per-dock "newest only" throttle at 20 Hz, the change adds a shared budget:
  - `_PaintTimer` intercepts each Paint event, re-sends it through `sendEvent` and times it. Its own doc admits that later-installed filters see every Paint event twice.
  - Each paint pushes the next allowed paint `idleFactor × duration` into the future. Only `idleFactor=2.0` is ever used, and it is not configurable from anywhere.
  - Every `TaskGui` gains `liveDisplayWidgets()`, which is asked only once per dock and per run.

  The pieces it protects already have their own bounds:
  - The spin box limits the update interval to ≥ 1/20 s.
  - The throttle coalesces to the newest result.
  - `LiveCurve` uses peak auto-downsampling and `clipToView`, so paint cost is bounded by pixels, not samples.

  The budget also charges paints that have nothing to do with partials (user zooms, resizes) and delays partials because of them. The docstring promises "at most about 1/(1+idleFactor) of the GUI thread however costly it becomes", which covers only throttled calls and the widgets that were registered.
- **Importance:** 3 — a foundation-level heuristic (base-class method, event-filter hack, knob) with one caller and no demonstrated need beyond the throttle.
- **Action:** fix
- **Solutions:**
  - **F3.1** Remove `RepaintBudget`, `_PaintTimer` and `TaskGui.liveDisplayWidgets`. Keep `RepaintThrottle` as a fixed-rate "newest-only" coalescer (or a single 20 Hz QTimer in TaskRunner that pushes the newest partial to each dock). This removes the mechanism and its tests.
  - **F3.2** If measurements on a real rig show that the GUI thread saturates, add a budget then, with the numbers, and tie it to something a user can set.

### F4. Camera partials hold frames back until their exposure edge settles, a guarantee that only the frame-time API needs and that the live image doesn't use

- **Where:** acq4/devices/Camera/Camera.py:640–644, 788–851 (`partialResult`, `_timedByExposure`, `_frameSettling`, `_exposureOnsets`), 853–892 (`exposureOnsets`, `_ExposureEdges` with lock and incremental scan), 894–1004 (`onsets` plumbing into `CameraTaskResult`); acq4/devices/Camera/taskGUI.py:120–134
- **Scope:** in-diff
- **Problem:** To make a partial frame's *time* final, the change adds:
  - Three settling modes.
  - A thread-safe incremental edge scanner.
  - Windowed edge detection.
  - An `onsets` argument that also reroutes how the final `frameTimes()` is computed.

  The only consumer, the camera dock, shows `result.frames()[-1].data()` and never reads frame times during a run. No analysis module reads camera partials. In exposure mode, holding frames back only delays the live image. In `fixed` mode the dock gets no live image at all. A weaker contract would remove most of this machinery and leave the final timing code as it was: partial frames are the frames that have arrived, and partial frame times are not promised (or `frameTimes()` reports imprecise times until complete).
- **Importance:** 3 — sizeable concurrent machinery bought for a promise nobody consumes.
- **Action:** ask_human
- **Solutions:**
  - **F4.1** Drop frame-time settlement from partials. `partialResult()` returns `peekAtResult()` and the DAQ partial, and `frameTimes()` on a partial is either unavailable or explicitly imprecise. Remove `_ExposureEdges`, `_frameSettling`, the windowed `exposureOnsets`, and the `onsets` constructor argument; the final result computes edges once, as before.
  - **F4.2** Keep exact frame times but compute edges only in the final result and in `frameTimes()` on demand, not on every emission. This removes the lock and the per-run scanner state.

### F5. The promise that a handler "may call any method of this task, including stop()" forces stop() to run outside taskLock and restructures isDone()

- **Where:** acq4/Manager.py:1215–1253 (`isDone`, `timedOut` flag and `stop` moved out of the lock), 1279–1286 (new precondition "Must not be called with taskLock held"), 1340–1342 (`getResult` drops `taskLock`), 1344–1356; acq4/util/partial_results.py:130–138 (`stop` returns early on the emitter thread)
- **Scope:** in-diff
- **Problem:** `addPartialResultHandler` promises that handlers may call `isDone()`, `getResult()` and `stop()`. That promise adds:
  - a new precondition on `Task.stop()` that every caller must respect;
  - an `isDone()` that sets state under the lock and stops outside it;
  - a lock-free `getResult()`;
  - a self-join escape in `PartialRun.stop`.

  The only handler is TaskRunner's signal emit, and early stop from a handler is declared out of scope. A rule that handlers must return quickly and must not call back into the task would keep `stop()` lock-agnostic.
- **Importance:** 2 — modest code, but a permanent precondition on a core Manager method that serves a use the change rules out.
- **Action:** ask_human
- **Solutions:**
  - **F5.1** Document that handlers must not call back into the task, and restore the previous `isDone()`/`getResult()` locking. Add the re-entrancy promise when early stop actually lands.

### F6. `validSamples` / `validFrames` are permanent stored metadata for a feature that doesn't exist

- **Where:** acq4/devices/daq_result.py:31–34, 125; acq4/devices/Camera/Camera.py:901–902, 931–937; doc/source/userGuide/devices/NiDAQDevice.rst:65
- **Scope:** in-diff
- **Problem:** Every stored record now carries `validSamples` ("currently always the full record") and every camera result carries `validFrames` (always `len(frames)`). Nothing reads either one. The implementer says they exist so that early stop "can be added later". Once they are in stored files and the user guide, they are a file-format commitment whose meaning is decided before the feature that defines it. That feature might store truncated records instead, which would make the field redundant.
- **Importance:** 2 — small code, but a speculative permanent public field.
- **Action:** ask_human
- **Solutions:**
  - **F6.1** Drop both fields and the doc line; add them with early stop, when their meaning is fixed by a real use.

### F7. `isComplete()` and the `complete` flag have no consumer

- **Where:** acq4/util/partial_results.py:27–38, 49–51; acq4/devices/daq_result.py:138; acq4/devices/Camera/Camera.py:808, 909; acq4/devices/Device.py:325
- **Scope:** in-diff
- **Problem:** The base contract requires `isComplete()`, and the flag is threaded through `SettlementMixin`, `TaskResultArray`, `CameraTaskResult` and `ResultAccumulator`. No non-test code calls it: TaskRunner tells partial from final by which handler runs (`handlePartialResult` vs `handleResult`, `newPartialFrame` vs `newFrame`).
- **Importance:** 2 — dead public API on a base interface that every future device must satisfy.
- **Action:** fix
- **Solutions:**
  - **F7.1** Remove `isComplete()`, the `complete` parameter, and its mention in `DeviceTask.partialResult`'s contract.

### F8. `AnalysisModule.newPartialFrame` documents behaviour that was removed

- **Where:** acq4/modules/TaskRunner/analysisModules/AnalysisModule.py:24–32
- **Scope:** in-diff
- **Problem:** The docstring says "A frame is also sent when an error is reported, so it may omit devices or repeat unchanged results". Error frames came from `partialResultErrors`, which PRs #704/#706 removed. `PartialRun.emit` now skips frames whose settlement hasn't changed, and an error ends the run's partials. Authors of analysis modules, one of the three consumers named in the intent, are told to handle cases that cannot happen.
- **Importance:** 2 — easy fix to a public extension-point contract.
- **Action:** fix
- **Solutions:**
  - **F8.1** Replace the sentence with the actual guarantees: emitted only when some device's settlement changed; an exception ends partials for the run.

### F9. "Shaped like getResult()" forces LaserTask to opt out of partials entirely

- **Where:** acq4/devices/Laser/Laser.py:908–909; acq4/devices/Device.py:322–326
- **Scope:** in-diff
- **Problem:** `LaserTask.getResult()` appends a power or switch row, so its final result is a new object, not the shared buffer. Under the "partial is shaped like (and shares memory with) the final result" premise, the Laser dock gets no live curve even though its DAQ channels settle exactly like DAQGeneric's. Letting a partial carry a subset of the final columns would give Laser live data at no cost: settlement is already per column, and docks iterate the columns they find.
- **Importance:** 2 — a narrow gap, but it shows the contract is stricter than its consumers need.
- **Action:** ask_human
- **Solutions:**
  - **F9.1** Weaken the contract to "the settled columns of a partial equal the same columns of the final result", and drop `LaserTask.partialResult`'s override so it inherits DAQGeneric's.
