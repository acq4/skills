# Simplicity review: claude/partial-task-results (175c16bf..84a26ece)

Lens: simplicity, meaning how much a reader must keep in mind. The review assumes the code works.

### F1. The bounded emitter join, which can leave a thread running, makes every device task handle a partialResult() that overlaps getResult()/configure()

- **Where:** acq4/util/partial_results.py:106–149 (`emit` stop checks, `stop(timeout)` that leaves the thread running); acq4/Manager.py:994, 1279–1285; acq4/devices/Device.py:322–337 (the "a call may still be running during getResult() or the next configure()" contract); acq4/devices/daq_result.py:36–51, 97–139 (lock and overlap docstring); acq4/devices/Camera/Camera.py:640–645, 788–807 (`edges`/`future` copied into locals), 833–837 (`_exposureOnsets(edges, …)` parameter), 868–891 (`_ExposureEdges._lock`, `searchsorted` clamp)
- **Scope:** in-diff
- **Problem:** `Task.stop()` waits at most 5 s for the emitter. After that it logs and goes on stopping, collecting results and possibly reconfiguring while a `partialResult()` call may still be running. To stay safe through that, the change imposes a contract on the public `DeviceTask.partialResult()` extension point: each device must keep its state consistent when a call from the previous run overlaps `getResult()` or the next `configure()`. Each implementation pays for it:
  - `ResultAccumulator` takes a lock in every method, including `__init__`.
  - `CameraTask` copies `_exposureEdges` and `_future` into locals and passes `edges` explicitly to `_exposureOnsets`.
  - `_ExposureEdges` needs a lock, and `searchsorted` to clamp to a smaller *n* than it has already scanned.
  - `PartialRun.emit` checks `_stopRequested` before every device and every handler call.

  The only production handler is TaskRunner's `_emitPartialFrame`, which only emits a Qt signal. The in-tree `partialResult()` implementations (accumulator copy, camera `peekAtResult`) always return in bounded time. So the overlap can only come from a hung third-party handler, yet every device author has to reason about cross-run concurrency because of it. Without the timeout, `partialResult()` never overlaps `getResult()`/`configure()`. The locks, the copied locals, the `edges` parameter, the clamp and the overlap paragraphs in three docstrings could then all go.
- **Importance:** 4. This is a lasting concurrency contract on a public device extension point, and it exists only for a hung-handler case that in-tree code cannot produce.
- **Action:** ask_human. Dropping the timeout trades "log and continue" for "a hung external handler hangs stop()". Under AGENTS.md's preference for loud failures, a hang is arguably the more honest outcome.
- **Solutions:**
  - **F1.1** Join the emitter with no timeout in `Task.stop()`. Then delete the overlap contract from `DeviceTask.partialResult()`, the locks in `ResultAccumulator` and `_ExposureEdges`, the copied locals and `edges` parameter in `CameraTask`, the `searchsorted` clamp, and the per-call stop checks in `emit`. A reader then only needs to know that partialResult() runs while the task runs and never at the same time as getResult().
  - **F1.2** If a hung external handler must not block stop(), bound the wait only while a handler is running. Wait without limit while the emitter is inside a device's `partialResult()`, for example by setting a flag around the device loop. Handlers only receive immutable snapshots, so a handler left running cannot touch device state, and the device-side contract and locks can still be removed. This keeps more machinery than F1.1.
  - Documenting the overlap more prominently is not an equal alternative: devices would still pay for it.

### F2. The SuperTask chunk reader can also be left running after a bounded join, which forces per-run state to be passed into the thread

- **Where:** acq4/drivers/nidaq/SuperTask.py:18–19, 40–45, 312–318, 344–354, 356–388, 390–405, 420–422, 446–449
- **Scope:** in-diff
- **Problem:** `_joinReader` waits 5 s, then logs and returns with the reader possibly still running. To keep a reader that outlives its run away from the next run, the code:
  - creates new `_stopReader`/`_finishReader` Events on every `start()` (after creating them once in `__init__` as well);
  - passes the run's `raw`, `_samplesRead`, both events and `_readerError` into the thread as arguments;
  - stores the error in a one-element list so the thread can write into the old run's slot;
  - calls `_joinReader()` at the top of `start()` for a reader left from a previous run;
  - sets `_stopReader` again after a timed-out finish join;
  - checks `stop` before every handler call, with a docstring caveat that a handler call already under way is not covered.

  The reader cannot actually outlive a join. Every read times out after `_READ_TICK` (0.1 s), and the only handler is `NiDAQTask._onChunk`, an accumulator update plus `Event.set()`. The timeout branch fires only if DAQmx itself hangs, and in that case `stop()` then stops and unreserves the NI tasks under the live read anyway. The 5 s timeout only matters for that hang, and the run-isolation plumbing makes the reader harder to follow.
- **Importance:** 3. Five pieces of state handling guard against a state the internal handler cannot produce, and a reader must trace them to follow the reader thread.
- **Action:** fix
- **Solutions:**
  - **F2.1** Join the reader with no timeout. Let `_readChunks` read `self.raw`, `self._samplesRead` and the two events directly, created once and cleared in `start()`. Store the reader's failure in a plain `self._readerError = None` attribute. Then drop the pre-handler stop check and the "outlives its run" docstring. A reader then only needs to know that read() and stop() end the reader before touching the NI tasks.

### F3. Timing repaints by re-sending Paint events, plus a `liveDisplayWidgets()` hook nothing overrides, is a lot of machinery for the repaint throttle

- **Where:** acq4/util/repaint_throttle.py:11–66 (`RepaintBudget.chargePaintsOf`, `_PaintTimer`); acq4/devices/Device.py:466–476 (`TaskGui.liveDisplayWidgets`); acq4/modules/TaskRunner/TaskRunner.py:905–907
- **Scope:** in-diff
- **Problem:** The stated goal is repaints throttled to about 20 Hz. On top of `RepaintThrottle`, the change adds:
  - a shared `RepaintBudget`;
  - an event filter (`_PaintTimer`) that intercepts each Paint event, re-sends it to the widget to time it, and needs a re-entrancy set. Its documented side effect is that filters installed later see every Paint event twice.
  - a new public `TaskGui.liveDisplayWidgets()` hook, which TaskRunner asks once per dock so it can install that filter.

  No dock overrides `liveDisplayWidgets()`, and the only caller passes the default `idleFactor`. A reader has to understand Qt filter ordering and double delivery to see why this is safe, and every TaskGui author meets a hook they never need.
- **Importance:** 3. A non-obvious Qt trick and a public hook with no users, both serving one pacing policy.
- **Action:** fix
- **Solutions:**
  - **F3.1** Charge the budget from the start of `fn` until the event loop is next idle. After calling `fn`, schedule a `QTimer.singleShot(0, …)` that records the end time. The paints `fn` caused, which Qt delivers as posted events, run before that timer fires, so their cost is charged without an event filter. This removes `_PaintTimer`, `chargePaintsOf` and `TaskGui.liveDisplayWidgets()`. A reader then only needs to know that the throttle backs off by the time the GUI stayed busy after each paint.
  - **F3.2** If the docks' live paints turn out cheap enough at 20 Hz, drop `RepaintBudget` and keep only `RepaintThrottle`'s fixed rate.

### F4. `validSamples`/`validFrames` are written into every stored record but always equal the full record length and frame count

- **Where:** acq4/devices/daq_result.py:31–34, 125; acq4/devices/Camera/Camera.py:901–903, 928–937; doc/source/userGuide/devices/NiDAQDevice.rst:65
- **Scope:** in-diff
- **Problem:** `validSamples` is always `len(data)`, as the docs say ("currently always the full record"). `validFrames` is always `len(frames)`, which the stored array's shape already gives. They exist for early stop, which the description declares out of scope. Each is a stored field that tells the reader nothing, and once records containing it are written the format must keep it.
- **Importance:** 2. Speculative metadata, cheap now but permanent once written to disk.
- **Action:** ask_human. It is a stored-format decision made in advance for a future feature.
- **Solutions:**
  - **F4.1** Leave both fields out until early stop exists. Absence can then mean "full record", so adding the field later loses nothing.
  - **F4.2** Keep them, and accept them as format commitments.

### F5. `Task._partialLock` guards a handler list that is only appended to before `execute()`

- **Where:** acq4/Manager.py:1015–1019, 1344–1356, 1369–1372
- **Scope:** in-diff
- **Problem:** The docstring requires handlers to be registered before `execute()`. The only production caller, TaskRunner `runOnce`, registers right after `createTask` on the thread that then calls `execute()`. `PartialRun` copies the list. The lock guards an append that cannot race with that copy, and readers will look for a concurrent registration path that does not exist.
- **Importance:** 2. A small amount of state that suggests concurrency that does not exist.
- **Action:** fix
- **Solutions:**
  - **F5.1** Drop `_partialLock` and rely on the documented "register before execute()" rule.

### F6. `isDone()` adds a `timedOut` flag and an extra nesting level just to move `stop()` out of the lock

- **Where:** acq4/Manager.py:1228–1254
- **Scope:** in-diff
- **Problem:** The flag is set in one branch and tested once just below, so the whole non-timeout path sits one level deeper.
- **Importance:** 2. Minor; the fix is mechanical.
- **Action:** fix
- **Solutions:**
  - **F6.1** Inside the lock, set `self._done` on timeout and otherwise run the existing path, using an `else:` or a small `_timedOut()` helper. After the `with` block, keep `self.stop(abort=True); raise self._done`. Either way the flag goes away.

### F7. API used only by tests: `RepaintThrottle.isPending()`, `SuperTask.samplesRead()`, `PartialRun.start(name=…)` default

- **Where:** acq4/util/repaint_throttle.py:102–103; acq4/drivers/nidaq/SuperTask.py:293–295; acq4/util/partial_results.py:80
- **Scope:** in-diff
- **Problem:** Only tests call `isPending()` and `samplesRead()`. Manager always passes `name` to `start()`. Each adds a little surface that a reader checks for production callers.
- **Importance:** 1. Fine to notice.
- **Action:** ignore
- **Solutions:**
  - **F7.1** Let the tests observe the behaviour itself (whether fn was called, buffer contents) and drop the methods. Make `name` required.
