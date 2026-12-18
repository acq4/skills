# Simplicity review: claude/partial-task-results (175c16bf..84a26ece)

Lens: simplicity. Assumes the change works; asks whether it gets there as simply as it could.

### F1. The chunk reader's "finish" mode duplicates the final read that `read()` already does

- **Where:** acq4/drivers/nidaq/SuperTask.py:45, 346–350, 356–388 (`finish` arg, `target = nPts if finish.is_set() …` at 373), 390–404 (`_joinReader(finish=…)`), 414–429 (`read()`)
- **Scope:** in-diff
- **Problem:** At the end of a run there are two ways to read the samples not read yet. `read()` sets `_finishReader` so the reader thread reads the rest as one last chunk and calls the handler with `nPts`. Then `read()` runs its own `readInto` loop for any task not fully read. The reader's last chunk adds nothing. `NiDAQTask.getData()` → `DaqChannelAccumulator.finalize(res)` already computes whatever is unsettled from the full raw buffer. The final `handler(nPts)` → `notifyPartialData()` arrives after `Task.stop()` has stopped the emitter, so it wakes nobody. Keeping this mode costs a second Event (`_finishReader`), an extra thread argument, a two-way `_joinReader`, and a branch inside the read loop. It also adds a case that only exists because of it: if `read()` runs before the acquisition ends, the "finish" reader keeps retrying until the 5 s join timeout, is then left running, and `read()` calls `readInto` on the same NI task while it may still be inside a read.
- **Importance:** 3 — a whole mode of a threaded state machine that the final path does not need.
- **Action:** fix
- **Solutions:**
  - **F1.1** In `read()`, call `_joinReader()` (stop mode) and let the existing `readInto` loop read the rest. Delete `_finishReader`, the `finish` parameters of `_readChunks`/`_joinReader`, and the `finish.is_set()` branch. Once all samples are acquired, the reader leaves its current `readInto` straight away, so ending the run takes no longer.

### F2. Adaptive repaint budget that times Qt paints by re-sending events, plus a new public `TaskGui` hook

- **Where:** acq4/util/repaint_throttle.py:11–66 (`RepaintBudget`, `chargePaintsOf`, `_PaintTimer`), 69–124 (budget checks in `RepaintThrottle._wait/_paint`); acq4/devices/Device.py:466–476 (`TaskGui.liveDisplayWidgets`); wiring in acq4/modules/TaskRunner/TaskRunner.py:121, 902–908
- **Scope:** in-diff
- **Problem:** The intent asks only that docks show results while the task runs. The throttle already limits each dock to `MAX_REPAINT_RATE` (20 Hz) and merges submissions into the newest. On top of that, the change adds a shared GUI-time budget (`idleFactor`, `readyAt`), an event filter that delivers each Paint event itself and times it by re-sending the event (its own docstring notes the side effect: later filters see every Paint event twice), and a public `TaskGui.liveDisplayWidgets()` that every dock author now has to think about. This is roughly 60 lines plus a new extension point, to protect against live displays expensive enough to fill the GUI thread at 20 Hz. The live curves already use `setDownsampling(auto=True, method='peak')` and `setClipToView(True)` (live_curve.py:27–28), which keep paints cheap. This was the implementer's decision (commits 13cd82195 and 1422f4f41), not Luke's.
- **Importance:** 3 — a lot of mechanism, plus a public API, for a load case that is not shown to happen.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Keep `RepaintThrottle` as a fixed-rate, newest-wins throttle. Remove `RepaintBudget`, `_PaintTimer`, `chargePaintsOf` and `TaskGui.liveDisplayWidgets`, and the budget argument with them.
  - **F2.2** If some back-off is wanted, charge only the time of the throttled `fn` call (already measured in `_paint`) and drop the paint-event timing. That removes `_PaintTimer` and `liveDisplayWidgets` and keeps a one-number budget.

### F3. `validSamples` and `validFrames` are stored on disk for good, but only restate the data's length

- **Where:** acq4/devices/daq_result.py:32–34, 125; acq4/devices/Camera/Camera.py:901–902, 931–937 (stored through `storeResult` at 843); doc/source/userGuide/devices/NiDAQDevice.rst:65
- **Scope:** in-diff
- **Problem:** Every DAQ device result now writes `info[-1]['DAQ'][ch]['validSamples'] = len(data)`, which is documented as "currently always the full record". Camera results write `validFrames = len(frames)` next to the frames array that already has that length. Both can be derived from data stored in the same file. The implementer's description says they exist so that early stop, which it declares out of scope, "can be added later". Fields written into data files cannot be taken back, while adding them when early stop actually exists costs nothing now. Today they add a docs entry, test expectations in five test files, and a format promise with no reader.
- **Importance:** 3 — permanent file-format surface added for a feature that does not exist.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Remove `validSamples` and `validFrames` and the rst line. Add them alongside early stop, when the value can differ from the data length.
  - **F3.2** Keep them if Luke wants the format reserved now. In that case, say so in the docs as a deliberate decision rather than "currently always the full record".

### F4. Camera `_frameSettling()` string modes repeat the check that `onsets` already carries

- **Where:** acq4/devices/Camera/Camera.py:788–808 (`partialResult`), 820–831 (`_frameSettling`), 833–838 (`_exposureOnsets`)
- **Scope:** in-diff
- **Problem:** `partialResult()` calls `_exposureOnsets()`, which returns `None` exactly when `not self._timedByExposure()`. It then calls `_frameSettling()`, which checks `_timedByExposure()` again to choose between the strings `'exposure'` and `'timestamps'`. That adds a three-value vocabulary with a docstring, used in one place, to say what `onsets is None` already says.
- **Importance:** 2 — small, but an easy and obvious cut.
- **Action:** fix
- **Solutions:**
  - **F4.1** Delete `_frameSettling` and write `arrived = [] if self.fixedFrameCount is not None else future.peekAtResult()`, then `if onsets is not None: arrived = arrived[:len(onsets)]`. `_exposureOnsets` can also be inlined into its two callers.

### F5. `isComplete()` and the `complete` flag are carried through every result type, but no production code reads them

- **Where:** acq4/util/partial_results.py:27–38, 44–51; acq4/devices/daq_result.py:138; acq4/devices/Camera/Camera.py:907–923, 808
- **Scope:** in-diff
- **Problem:** Consumers always know whether they hold a partial or a final result from the path it came by. Partials reach handlers (`addPartialResultHandler`, `TaskGui.handlePartialResult`, `sigPartialFrame`). Finals come from `getResult()`, `handleResult` and `sigNewFrame`. Only tests call `isComplete()`. The flag is still a constructor argument on `TaskResultArray` and `CameraTaskResult`, a field in `SettlementMixin`, and part of the documented public contract (Device.py:325). Round 2 decided to keep it public; that was the implementer's choice.
- **Importance:** 2 — a small public flag with no reader.
- **Action:** ask_human
- **Solutions:**
  - **F5.1** Remove `complete`/`isComplete()`. `SettlementMixin` then only holds `settlement()`.

### F6. `_ExposureEdges` caches edge scans incrementally behind a lock to save an O(n) diff per emission

- **Where:** acq4/devices/Camera/Camera.py:853–891 (`exposureOnsets(start, stop)` window logic, `_ExposureEdges`), 640–645 (`_resetRunState`)
- **Scope:** in-diff
- **Problem:** The rising edges of the settled exposure prefix could be recomputed from scratch on each call: one int32 diff over the settled samples, at most a few times a second, and once at `getResult()`. Instead the change keeps per-run state (a scan cursor, an accumulated onset array, a lock), and `exposureOnsets` takes a `[start-1, stop)` window just so scans can resume. It also adds the per-run object that `partialResult()` and `getResult()` have to share and reset on every `configure()`.
- **Importance:** 2 — state kept where it could be derived; the speed-up has not been shown to matter.
- **Action:** fix
- **Solutions:**
  - **F6.1** Replace `_ExposureEdges` with a stateless `exposureOnsets(row[:n], startsHigh)` called from `partialResult()` and `getResult()`. This removes the lock, the cursor and the windowing. Keep the incremental version only if profiling at a realistic rate and record length shows the scan matters.

### F7. Bounded joins that leave threads running force "calls may overlap" rules onto every device task

- **Where:** acq4/util/partial_results.py:139–160 (`PartialRun.stop`), acq4/Manager.py:994, 1285; acq4/devices/Device.py:330–334 (`partialResult` contract); acq4/devices/daq_result.py:36–47 (lock "a call the Task stopped waiting for may still be running"); acq4/devices/Camera/Camera.py:795–797 (locals captured per run); acq4/drivers/nidaq/SuperTask.py:313 (`_joinReader()` in `start()`), 346–363 (per-run objects passed as thread args, `_readerError` list as a box)
- **Scope:** in-diff
- **Problem:** The emitter thread and the reader thread are both joined with a 5 s timeout and abandoned if still running. Every component therefore has to stay correct while a stale call runs during `getResult()` or the next run's `configure()`. That requirement shows up as a lock in `ResultAccumulator`, per-run captures in `CameraTask.partialResult`, run-local buffers and an error box passed into `_readChunks`, a join at `SuperTask.start()`, and a paragraph in the `DeviceTask.partialResult` contract that future device authors must honour. In practice the handlers are short: TaskRunner's handler emits a Qt signal, `_onChunk` updates accumulators, and DAQ reads tick every 0.1 s. A thread outliving its join means a hung driver or a buggy handler. The bound has a real safety reason: `Task.stop()` joins the emitter before it stops devices, so an unbounded join could keep hardware running. It was a deliberate fixer decision (commit 9c4008809).
- **Importance:** 2 — a broad contract cost, weighed against a safety case that can be argued.
- **Action:** ask_human
- **Solutions:**
  - **F7.1** Keep the bound for the emitter but drop it for the reader. Its handler is internal and fast, and its read timeout is 0.1 s, so an unbounded join after setting the stop event removes the per-run thread arguments, the join in `start()` and the "outlives its run" comments.
  - **F7.2** Stop devices first and join the emitter afterwards (still outside `taskLock`), with no timeout. A hung handler then hangs only result collection, not hardware shutdown, and the "may overlap the next run" clause can come out of the `DeviceTask` contract.

### F8. `Task._partialLock` guards a handler list that is only touched from one thread

- **Where:** acq4/Manager.py:1016–1019, 1354–1356, 1369–1372
- **Scope:** in-diff
- **Problem:** `addPartialResultHandler` is documented as "register before execute()", and its only caller (TaskRunner.py:1164) registers on the thread that then calls `execute()`. `PartialRun` already copies the list. The lock is protection for concurrency the contract rules out.
- **Importance:** 2 — dead defensive state; trivial to remove.
- **Action:** fix
- **Solutions:**
  - **F8.1** Delete `_partialLock` and the two `with` blocks.

### F9. Public methods and parameters that only tests use

- **Where:** acq4/drivers/nidaq/SuperTask.py:293–295 (`samplesRead()`); acq4/util/repaint_throttle.py:102–103 (`RepaintThrottle.isPending()`), 79 (`maxRate` parameter); acq4/util/partial_results.py:80 (`PartialRun.start(name=EMITTER_THREAD_PREFIX)` default; the only caller passes a name)
- **Scope:** in-diff
- **Problem:** These add public surface with no production caller. The chunk handler already receives `nRead`, and `read()` returns the full data, so `samplesRead()` exists only so tests can look inside.
- **Importance:** 2 — small API with no consumer; each is a one-line removal plus a small test adjustment.
- **Action:** fix
- **Solutions:**
  - **F9.1** Remove `samplesRead()` and `isPending()`, and make `name` required in `PartialRun.start`. Tests then assert through the handler's `nRead`, the returned data, and the recorded calls.
