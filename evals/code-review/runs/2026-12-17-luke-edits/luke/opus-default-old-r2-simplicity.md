# Simplicity review: claude/partial-task-results (175c16bf..84a26ece)

Lens: simplicity. I assumed the change works and looked for machinery the problem doesn't need. The intent is that a running Task can deliver results while it runs, opt-in per task. The core design meets it without much extra structure: one per-run buffer, with the partial result and the final result both wrapping it. The DAQ device result is one `ResultAccumulator` shared by DAQGeneric and MultiClamp. The camera frame-timing rewrite deletes the dead transfer-time and exposure-length code. The findings below are the parts that go past what the problem needs.

### F1. Bounded thread joins add an "outlives its run" contract to every layer

- **Where:** acq4/Manager.py:994, 1278–1285; acq4/util/partial_results.py:62–149 (`_stopRequested` checks in `emit()`, 116–128; `stop()` 130–149); acq4/devices/daq_result.py:22–56 (lock, `reset`/`_reset` split, "a call the Task stopped waiting for may still be running"); acq4/devices/Device.py:330–335 (`partialResult` contract: "the device must keep its state consistent across such overlaps"); acq4/devices/Camera/Camera.py:640–645, 788–808, 833–838, 868–891 (run state captured into locals, `edges` passed explicitly, `_ExposureEdges._lock`); acq4/drivers/nidaq/SuperTask.py:19, 43, 341–404 (`_readChunks` given its run's `raw`/`samplesRead`/`stop`/`finish`/`error` as arguments, `_readerError` as a one-element list, timeout-and-abandon path in `_joinReader`)
- **Scope:** in-diff
- **Problem:** Commit 9c4008809 ("bound the emitter join so a hung handler cannot stall Task.stop()") made `Task.stop()` wait at most 5 s for the emitter, and `SuperTask` waits at most 5 s for the reader. A thread that misses the deadline is logged and left running, so each layer below has to cope with a call from a previous run that may still be in progress:
  - `PartialRun` is per run and checks `_stopRequested` before every device and handler call.
  - `ResultAccumulator` takes a lock in every method, even in `__init__`, where no other thread can see the object yet.
  - `CameraTask.partialResult` copies `self._exposureEdges` and `self._future` into locals, and `_exposureOnsets` takes `edges` as a parameter so that a late call reads only its own run's state.
  - `_ExposureEdges` has its own lock.
  - The SuperTask reader receives all of its run's state as arguments and reports errors through a mutable list.
  - The public `DeviceTask.partialResult` docstring requires every future device author to make their task safe against `partialResult()` overlapping `getResult()` and the next `configure()`.

  The case all of this guards against is a hung handler or a hung DAQmx call. The reader reads with a 0.1 s timeout, and its only handler (`NiDAQTask._onChunk`) updates accumulators and sets an Event. The emitter's handlers are TaskRunner's signal emit and user code. Even when the timeout path runs, it doesn't fully protect: `SuperTask.stop()` then stops and unreserves NI tasks while the reader may still be inside a read (SuperTask.py:447–449). The cost is real and lasting (a concurrency contract on a public API, plus locks), and it buys protection against a bug that would show up just as clearly as a hang.
- **Importance:** 3 — the overlap contract is the most complex part of the design and is passed on to every future `partialResult()` implementer; whether a stop must survive a hung handler is a product decision.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Join the emitter and the reader without a timeout. Then nothing overlaps: `getResult()`/`configure()` always run after the emitter thread and the reader have exited. Delete the overlap paragraph in `DeviceTask.partialResult`, the `ResultAccumulator` lock and `reset`/`_reset` split, the `_ExposureEdges` lock, the captured locals and `edges` parameter in `CameraTask`, the per-run arguments and error list in `_readChunks` (use `self.*`), and `_EMITTER_JOIN_TIMEOUT`/`_READER_JOIN_TIMEOUT` and their log paths. A hung handler then hangs `Task.stop()` where it can be seen. This fits AGENTS.md's preference for failures that surface over code that keeps running.
  - **F1.2** Keep the bounded joins but drop the guarantees for the abandoned call: document that once the join times out, the run's partial results and final result are undefined, and remove the per-layer protections. This is less code than now, but leaves a known unsafe path.

### F2. `validSamples` / `validFrames` write permanent metadata that is always the record length

- **Where:** acq4/devices/daq_result.py:31–34, 125; acq4/devices/Camera/Camera.py:901–902, 928–938; doc/source/userGuide/devices/NiDAQDevice.rst:65
- **Scope:** in-diff
- **Problem:** Every stored DAQ channel now gets `info[-1]['DAQ'][ch]['validSamples']`, and every camera result gets `info()['validFrames']`. The docs themselves say the value is "currently always the full record", so it can be derived from `len(data)` or the frame count. The description says it is there so that early stop "can be added later", and early stop is out of scope. This is on-disk format added for a feature that doesn't exist, and once files carry the key, readers may start to depend on it. To add it, `getResult()` also writes into the info dict returned by `daqTask.getData()`.
- **Importance:** 3 — stored metadata in every file is hard to take back, and today it holds nothing that can't be derived.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Drop both keys and their docs. Add them together with early stop, when the value can differ from the length.
  - **F2.2** If the maintainer wants the key reserved now, keep it, but say so in NiDAQDevice.rst as an explicit format decision rather than leave it as an implementation detail.

### F3. Adaptive repaint budget and paint-event timing on top of a fixed-rate throttle

- **Where:** acq4/util/repaint_throttle.py:11–66 (`RepaintBudget`, `_PaintTimer`), 79–124 (budget parameter and `_wait`/`_paint` re-scheduling); acq4/devices/Device.py:11, 466–476 (`TaskGui.liveDisplayWidgets`, module-level `pyqtgraph` import); TaskRunner `_partialRepaint` (outside listed paths)
- **Scope:** in-diff
- **Problem:** The intent needs docks to be repainted at a bounded rate. `RepaintThrottle` alone does that at 20 Hz. On top of it the change adds:
  - a shared `RepaintBudget` that backs off by `idleFactor ×` the measured cost;
  - `_PaintTimer`, an event filter that intercepts each Paint event and re-sends it to its widget so it can be timed. The docstring has to warn that filters installed later see every Paint event twice;
  - a new `TaskGui.liveDisplayWidgets()` hook, so each dock names the viewports to be charged.

  The live displays it paces are already cheap per update: `LiveCurve` uses `clipToView` and peak downsampling, and the camera dock shows one frame. The budget exists to protect the GUI thread from costly paints, a problem the change doesn't show it has.
- **Importance:** 3 — about 70 lines of non-obvious Qt event plumbing, plus a public dock hook, for a safeguard whose need isn't shown.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Keep only the fixed-rate `RepaintThrottle(fn, maxRate)`. Delete `RepaintBudget`, `_PaintTimer`, `TaskGui.liveDisplayWidgets` and the `pyqtgraph` import in Device.py, and the matching tests.
  - **F3.2** If some pacing by cost is wanted, charge only the time of the `fn` call (no event filter), and drop `liveDisplayWidgets`.

### F4. SuperTask's "finish" reader mode duplicates `read()`'s own tail read

- **Where:** acq4/drivers/nidaq/SuperTask.py:45, 346, 356–373, 390–404, 414–429
- **Scope:** in-diff
- **Problem:** `read()` calls `_joinReader(finish=True)`, which tells the reader to read all remaining samples as one chunk and call the handler once more. Right after that, `read()` reads any samples still unread for each task (`readInto(raw[i0:], i0, _FINAL_READ_TIMEOUT)`). That tail read covers both the no-reader case and a reader stopped part-way through. The handler call for the last samples isn't needed either: `NiDAQTask.getData()` runs `acc.finalize(res)`, which settles the rest of each channel from the raw buffer. Finish mode is therefore a second path for reading the end of the record. It costs a second Event (`_finishReader`), a `finish` parameter on both `_readChunks` and `_joinReader`, and the `nPts if finish.is_set()` branch.
- **Importance:** 2 — a small amount of state and branching, and the fix is easy.
- **Action:** fix
- **Solutions:**
  - **F4.1** In `read()`, call `self._joinReader()` (stop mode) and let the existing loop read the rest. Delete `_finishReader`, the `finish` parameters and the branch in `_readChunks`.

### F5. `isComplete()` and the `complete` flag have no production reader

- **Where:** acq4/util/partial_results.py:27–38, 41–51; acq4/devices/Camera/Camera.py:808, 894–925; acq4/devices/Device.py:325–326
- **Scope:** in-diff
- **Problem:** Partial and final results already arrive through separate paths: `handlePartialResult` vs `handleResult`, `addPartialResultHandler` vs `getResult()`. So consumers always know which kind they hold. Only tests call `isComplete()`. Yet it is threaded through `SettlementMixin`, both result types' constructors (`complete=` arguments) and the `DeviceTask.partialResult` contract, and commit 1422f4f41 documents it as public.
- **Importance:** 2 — small, but it is public API, which is harder to remove later than to leave out now.
- **Action:** ask_human
- **Solutions:**
  - **F5.1** Remove `isComplete()`, `_complete` and the `complete` arguments. `SettlementMixin` then holds only `settlement()`.

### F6. Camera `_frameSettling()` turns a two-condition rule into a string enum with one caller

- **Where:** acq4/devices/Camera/Camera.py:788–831
- **Scope:** in-diff
- **Problem:** `partialResult()` asks `_frameSettling()` for `"fixed"`, `"exposure"` or `"timestamps"`, then branches on the string. `_frameSettling()` calls `_timedByExposure()`, which `_exposureOnsets()` has already called, and `onsets is not None` is exactly the `"exposure"` case. The rule fits in three lines: no frames when `fixedFrameCount` is set; otherwise `future.peekAtResult()`, cut to `len(onsets)` when `onsets is not None`.
- **Importance:** 2 — one method and a string protocol can go.
- **Action:** fix
- **Solutions:**
  - **F6.1** Inline it: `arrived = [] if self.fixedFrameCount is not None else future.peekAtResult()`, and `if onsets is not None: arrived = arrived[:len(onsets)]`. Delete `_frameSettling` and move its explanation into the `partialResult` docstring.

### F7. Two wake sources for the emitter at the same cadence

- **Where:** acq4/util/partial_results.py:80–104; acq4/Manager.py:1365–1367; acq4/devices/NiDAQ/nidaq.py `_onChunk` (outside listed paths)
- **Scope:** in-diff
- **Problem:** The emitter wakes on `notify()` and also `interval` seconds after its last wake. The NI-DAQ chunk size is derived from that same `updateInterval`, so DAQ chunks and the timer run at the same rate. The timer alone would deliver every partial, cameras included. `notify()` only cuts the delay before the first emission after each chunk (the description measured ~4–7 ms). In exchange it adds `Task.notifyPartialData()`, `PartialRun.notify()`, the reader-to-Task callback, and wake-merging semantics.
- **Importance:** 2 — a public Task method and a cross-layer callback for lower latency, which the intent doesn't ask for.
- **Action:** ask_human
- **Solutions:**
  - **F7.1** Drop `notify`/`notifyPartialData` and wake on the interval timer only. This accepts up to one interval of extra delay.
  - **F7.2** Keep it if low latency is a goal, and say so in the `Task` docstring.

### F8. `Task._partialLock` guards a list whose contract forbids concurrent use

- **Where:** acq4/Manager.py:1015–1019, 1344–1356, 1369–1372
- **Scope:** in-diff
- **Problem:** `addPartialResultHandler` is documented as "register before execute()", and `_resetPartialResults` copies the list into the run's `PartialRun`. The lock only guards against registration racing `execute()`, which the contract already excludes. The only caller (TaskRunner) registers before execute.
- **Importance:** 2 — a small extra lock and attribute.
- **Action:** fix
- **Solutions:**
  - **F8.1** Delete `_partialLock`, and append or copy the list directly.
