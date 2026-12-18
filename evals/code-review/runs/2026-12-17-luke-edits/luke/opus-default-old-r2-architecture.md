# Architecture review: partial task results (mini-rig 175c16bf..84a26ece)

Lens: architecture. Scope: the listed paths. I also read their callers and callees (NiDAQ/nidaq.py, NiDAQ/accumulator.py, DAQGeneric.py, multiclamp.py, MockClamp.py, TaskRunner.py, the Camera and DAQGeneric task GUIs) to see how the in-scope code is used.

The layering mostly works: SuperTask handles DAQmx reads, DaqChannelAccumulator handles downsampling, ResultAccumulator handles device-unit mapping, and PartialRun handles delivery. DAQGeneric and MultiClamp share one accumulator. The camera result no longer holds a reference back to its task. The findings below are about where the remaining costs fall.

### F1. Abandoning hung threads makes every device task responsible for thread safety across runs

- **Where:** acq4/util/partial_results.py:130–150 (`PartialRun.stop`); acq4/Manager.py:994, 1279–1285; acq4/drivers/nidaq/SuperTask.py:312–313, 356–405 (`_readChunks` docstring: "A handler call already in progress when the join times out is not covered"); acq4/devices/Device.py:322–338 (`DeviceTask.partialResult` contract); acq4/devices/daq_result.py:36–44 (lock "a call the Task stopped waiting for may still be running"); acq4/devices/Camera/Camera.py:788–810
- **Scope:** in-diff
- **Problem:** Both new threads stop the same way. `PartialRun.stop()` and `SuperTask._joinReader()` each wait 5 s. If the thread is still running after that, they log an error and carry on: the task stops, and the next run can be configured and started while the old thread keeps calling into device code. The cost of this choice is written into the public `DeviceTask.partialResult()` contract: "a call may still be running during getResult() or the next configure(); the device must keep its state consistent across such overlaps". That forces extra machinery into every implementation:
  - ResultAccumulator has its own lock.
  - `_ExposureEdges` has its own lock.
  - `CameraTask.partialResult` copies its state into locals first.
  - SuperTask passes each run's buffers into the reader as arguments.

  Even so, the driver says outright that it does not handle the case where a chunk handler is still running when the join times out. In that case `NiDAQ.Task._onChunk` would update the next run's accumulators from the next run's `st.raw`.

  Every future DeviceTask author, including authors of extension-module devices, inherits a concurrency rule that the lifecycle docs never mention. When the rule is broken, the result is data that is silently wrong, not an error. AGENTS.md prefers the opposite: a loud failure over a plausible wrong answer. The reason for the bounded join (commit 9c4008809: a hung handler must not stall `Task.stop()`, which matters for the panic abort) applies to stop. It does not require the next run to go ahead alongside the leftover thread.
- **Importance:** 4. This turns a rare hang into silent corruption of later runs, and its cost falls on every device implementer.
- **Action:** ask_human (challenges the implementer's bounded-join decision from #704/9c4008809)
- **Solutions:**
  - **F1.1** Keep the bounded wait in `stop()` so panic abort still returns, but make the next `Task.execute()` and `SuperTask.start()` raise while the previous run's emitter or reader thread is still alive. Then drop the "must tolerate overlap with getResult()/configure()" clause from `DeviceTask.partialResult`, and the per-device locks that exist only for it.
  - **F1.2** Keep the current behaviour, but state the overlap rule in the DeviceTask lifecycle docstring (see F7). Also close the driver gap the code admits to: `_onChunk` should receive its run's raw buffers rather than looking up `self.st.raw` at call time.

### F2. Letting handlers call stop() or getResult() from the emitter thread reshaped Manager.Task's locking, for a feature declared out of scope

- **Where:** acq4/Manager.py:1215–1254 (`isDone` restructured so that `stop()` runs after releasing taskLock), 1279–1285 (new rule: `stop()` must not be called with taskLock held), 1340–1342 (`getResult` no longer takes taskLock), 1344–1356 (`addPartialResultHandler`: handlers "may call any method of this task, including isDone(), getResult() and stop()"), 1201–1207 (the `except:` path in `execute` calls `abort()` → `stop()` while still holding taskLock)
- **Scope:** in-diff
- **Problem:** Because handlers are promised that they may call `stop()` or `getResult()` on the emitter thread, `Task.stop()` has to join the emitter before it takes taskLock. That in turn required three changes:
  - a new caller rule on `stop()`;
  - `getResult()` lost its lock;
  - the timeout branch of `isDone()` was rewritten.

  `execute()`'s own error path breaks the new rule: it calls `abort()` while holding taskLock. That is safe only because the emitter starts after the last device starts, and nothing in the code ties those two facts together. The only handler in the tree, TaskRunner's `_emitPartialFrame`, just emits a Qt signal and never calls back into the Task. The description lists "early stop on a partial-result decision" as out of scope, yet early stop is the only use for this promise. Anyone who later changes Task's locking or startup order has to rediscover this lock-ordering rule.
- **Importance:** 3. It adds a lock-ordering rule to Manager.Task, and nothing in the requested feature uses it.
- **Action:** ask_human (challenges the implementer-written handler contract)
- **Solutions:**
  - **F2.1** Narrow the contract: handlers must return promptly and must not call `stop()`, `getResult()` or `execute()` on their task. They can set a flag that the task's owner acts on. Then restore `getResult()` under taskLock and the original structure of `isDone()`.
  - **F2.2** Keep the promise, but document the lock order (emitter join before taskLock) on the Task class. Also make `execute()`'s error path release taskLock before calling `abort()`, so the code follows its own rule instead of being safe by coincidence.

### F3. A partial result is a full-length result whose unsettled tail is uninitialized memory, so every consumer must check settlement()

- **Where:** acq4/devices/daq_result.py:59–80 (`np.empty` buffer), 97–107 (`partialResult` wraps the whole buffer); acq4/util/partial_results.py:41–57 (`TaskResultArray`, which is also the type of the final result); acq4/devices/Device.py:322–330
- **Scope:** in-diff
- **Problem:** Partial and final results have the same type and the same shape. A partial's values past `settlement()` come from `np.empty`, which is arbitrary leftover memory. The contract is safe only if every consumer reads `settlement()` before indexing: docks, analysis modules, and the programmatic consumers named in the stated intent. Code that treats the object as an ordinary result gets plausible-looking numbers with no error: `result['Channel': 'primary']`, `.asarray().mean()`, or existing analysis code handed a partial. AGENTS.md specifically warns against this kind of silent wrong answer, and nothing in the object's shape signals it.
- **Importance:** 3. Programmatic consumers are an explicit goal, and for them misuse goes undetected.
- **Action:** fix
- **Solutions:**
  - **F3.1** Allocate float result buffers with `np.full(..., np.nan)` instead of `np.empty`. This is one fill per run and doesn't change the design; misread samples then show up as NaN. Integer (DI) columns would still need F3.2 or documentation.
  - **F3.2** Publish partials whose Time axis covers only the common settled prefix. Output columns are fully settled, and input columns from one DAQ task settle together.

### F4. DAQGenericTask subclasses publish partials by default, so a subclass that post-processes getResult() silently breaks "settled is final"

- **Where:** acq4/devices/DAQGeneric/DAQGeneric.py:422–431 (callee: `partialResult` returns the accumulator's result); acq4/devices/Laser/Laser.py:908–909 (explicit opt-out); acq4/devices/MockClamp/MockClamp.py:289–293 (overrides `getResult`, changes info only)
- **Scope:** in-diff
- **Problem:** The contract "a partial's settled part equals getResult() bit for bit" holds only while a subclass's `getResult()` returns `DAQGenericTask.getResult()` with its data unchanged. LaserTask had to add `partialResult()` returning None for this reason. Any other subclass that overrides `getResult()` to transform or append data inherits a `partialResult()` that contradicts its final result, and nothing detects the mismatch. CONTRIBUTING encourages adding devices as extension modules, so there will be subclasses outside the tree. Today publishing is opt-out by inheritance; it should be opt-in.
- **Importance:** 3. Every out-of-tree DAQGeneric subclass that post-processes its result silently gets a wrong live display.
- **Action:** fix
- **Solutions:**
  - **F4.1** Have DAQGenericTask publish only when the subclass doesn't override `getResult`, or when it sets a class attribute such as `publishesPartialResults = True`. Then Laser's override can be deleted.
  - **F4.2** Give subclasses a hook for extra metadata, similar to `_resultInfo`, so MockClamp-style info additions need no `getResult()` override. Document that overriding `getResult()` requires overriding `partialResult()`.

### F5. The adaptive repaint budget re-sends Qt Paint events, and it leaks into the base device GUI class

- **Where:** acq4/util/repaint_throttle.py:11–66 (`RepaintBudget`, `_PaintTimer.eventFilter` re-sends each Paint event via `sendEvent`), 69–124; acq4/devices/Device.py:11, 466–476 (`TaskGui.liveDisplayWidgets`, plus a new pyqtgraph import in Device.py); caller acq4/modules/TaskRunner/TaskRunner.py:901–908
- **Scope:** in-diff
- **Problem:**
  - **Rate limiting already exists:** the project already uses `pyqtgraph.SignalProxy(..., rateLimit=...)` for newest-only rate limiting (CameraInterface, DataManager, SerialMouse). RepaintThrottle repeats that and adds a GUI-time budget.
  - **The budget works around Qt:** to time paints, `_PaintTimer` intercepts each Paint event and delivers it again itself. As its own docstring warns, any event filter installed later on those viewports then sees every Paint event twice. That hazard is invisible to whoever works on a dock or plot widget later.
  - **The base class takes on a TaskRunner concern:** `TaskGui.liveDisplayWidgets()` puts TaskRunner's pacing policy into the base class of every device GUI, for one module's scheduling heuristic.
- **Importance:** 3. It is a second throttling mechanism, and the extra machinery has a non-local side effect on widget event handling.
- **Action:** ask_human (challenges the "adaptive repaint budget" decision in 13cd82195)
- **Solutions:**
  - **F5.1** Throttle at a fixed rate: SignalProxy with `rateLimit=MAX_REPAINT_RATE`, or RepaintThrottle without the budget. Drop `_PaintTimer` and `liveDisplayWidgets`.
  - **F5.2** Keep the budget, but charge only the time spent inside the throttled call. That removes the Paint re-send and `liveDisplayWidgets`, at the cost of not counting deferred paint time.

### F6. ResultAccumulator relies on NiDAQ.Task methods that no DAQ interface declares

- **Where:** acq4/devices/daq_result.py:59–80, 87–95, 118–126 (`daqTask.channelLayout`, `settledData`, `getData`); acq4/devices/NiDAQ/nidaq.py:234–244 (callee)
- **Scope:** in-diff
- **Problem:** DAQGeneric and MultiClamp used to need only `getData()` from the DAQ device task. Now they also need `channelLayout()` and `settledData()`, and they depend on `getData()` settling the channel before `settledData()` is read. These exist only on NiDAQ.Task and are documented only there. NiDAQ is currently the only DAQ device, so the practical cost is limited to whoever adds a second DAQ backend or a test double. They will find the requirement by reading ResultAccumulator.
- **Importance:** 2. It is an implicit interface, but there is only one implementation today.
- **Action:** fix
- **Solutions:**
  - **F6.1** Describe the three methods and their ordering in one place, for example a small Protocol class next to ResultColumn whose `daqTask` field is typed to it.

### F7. The DeviceTask lifecycle docstring doesn't mention partialResult() or the thread it runs on

- **Where:** acq4/devices/Device.py:195–212 (lifecycle steps 1–10), 322–338
- **Scope:** in-diff
- **Problem:** The lifecycle docstring is where device authors learn the call sequence. It still lists configure → start → isDone → stop → getResult. It does not say that `partialResult()` now runs on another thread between start and stop, and possibly afterwards (see F1). The concurrency contract appears only on the method itself, which authors who don't override it never read, even though DAQGeneric subclasses inherit a working implementation of it (F4).
- **Importance:** 2. The fix is easy, and the contract matters to subclass authors.
- **Action:** fix
- **Solutions:**
  - **F7.1** Add a step: "while running, if the task has an updateInterval, the controller calls partialResult() on its emitter thread". Include the overlap rule, or its removal if F1.1 is adopted.

### F8. New loggers bypass the project's documented get_logger() helper

- **Where:** acq4/util/partial_results.py:9, 16; acq4/drivers/nidaq/SuperTask.py:1, 16
- **Scope:** in-diff
- **Problem:** doc/source/devGuide/conventions.rst says to use `acq4.logging_config.get_logger(__name__)`. The new code calls `logging.getLogger(__name__)`. Inside the acq4 package both give the same logger name, so nothing is lost today.
- **Importance:** 1. It is a convention mismatch with no effect.
- **Action:** ignore
- **Solutions:**
  - **F8.1** Switch to `get_logger(__name__)` the next time these files are edited.
