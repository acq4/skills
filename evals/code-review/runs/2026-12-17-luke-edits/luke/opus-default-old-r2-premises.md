# Premises review: claude/partial-task-results (175c16bf..84a26ece)

Lens: premises. Which requirements and contracts push the most complexity into the change, who relies on them, and whether what they buy is worth the cost.

Luke's stated intent: results delivered while a task runs, to TaskRunner docks, analysis modules and programmatic consumers, opt-in per task. Everything else below (bit-exact settlement, removing filters, reentrant handlers, tolerating abandoned threads, adaptive paint budgets, permanent `validSamples` metadata) is a choice made by the implementer, and each one is judged against that intent.

Consumers that exist in the repo after the change (non-test code):
- `TaskRunner` passes partials to the device docks. `DAQGenericTaskGui`, `MultiClampTaskGui` and `CameraTaskGui` draw them.
- `AnalysisModule.newPartialFrame` is a no-op hook. No analysis module overrides it.
- There is no programmatic consumer beyond `TaskRunner._emitPartialFrame`.
- Nothing reads `isComplete()`, `validSamples`, `validFrames` or `liveDisplayWidgets()` overrides, apart from tests and the defaults.

### F1. The "settled = final, bit for bit" contract removes NI-DAQ filtering for every task, including tasks that never opt in

- **Where:**
  - acq4/devices/NiDAQ/accumulator.py:10–24 (`checkCommand`)
  - acq4/devices/NiDAQ/nidaq.py:169 (task creation raises)
  - acq4/devices/NiDAQ/taskGUI.py:51–57 (`restoreState` raises)
  - acq4/devices/NiDAQ/TaskTemplate.ui (filter/denoise controls deleted)
  - acq4/devices/Device.py:322–337 (the contract)
  - doc/source/userGuide/devices/NiDAQDevice.rst:46–48
- **Scope:** in-diff
- **Problem:** `DeviceTask.partialResult()` promises that the settled part "equals the values getResult() will return, bit for bit". Commit 7059952f4 says this is why Bessel/Butterworth lowpass and Pointwise denoise were dropped. Only exact stages could stay, so that one incremental computation produces both partial and final data.
  - **Who pays:** every acq4 user, not only tasks that set `updateInterval`.
    - A command with `filterMethod`/`denoiseMethod` other than `'None'` raises `ValueError` at task creation.
    - A saved protocol whose NiDAQ dock stored a filter now fails in `restoreState`.
    - The doc says filtering is "to be reimplemented per channel, downstream", but nothing replaces it, so users lose the capability now.
    - This contradicts the opt-in intent, and the implementer's own line "without it nothing changes".
  - **Who relies on bit-exactness:** no consumer.
    - Docks only draw curves and images.
    - `newPartialFrame` has no implementers.
    - Early stop on partial data is explicitly out of scope, and a decision made on a preview does not need bit identity with the stored record either.
  - **Even under the contract, not all filtering had to go.** The one-directional (`besselBidirectional: False`) IIR path is `lfilter` over a stream, with the leading pad taken from the first 100 samples and the trailing pad discarded. It can be computed chunk by chunk with carried filter state (`zi`) in the same operation order. Only the bidirectional filters and Pointwise denoise (which uses the whole-record derivative stdev) are truly non-streamable.
  - Removing a user-facing processing feature is a product decision for the maintainer. The stated intent does not cover it.
- **Importance:** 5. An unrequested breaking removal of user functionality, caused by a self-imposed contract that no consumer needs.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Refuse non-streamable filtering only when the task requests partial results (`updateInterval` set). Tasks that don't opt in run the old `getData()` filter path unchanged. This restores the filter UI and keeps the opt-in promise. The cost is two code paths in `NiDAQ.Task.getData` and keeping the old filter helpers.
  - **F1.2** Weaken the contract per channel: a filtered channel's partial is a provisional preview (scaled and downsampled, unfiltered), marked as such. The final result applies the filter into its own array, not the shared buffer. Filtering keeps working with live updates. `ResultAccumulator` needs a final-copy branch for filtered columns.
  - **F1.3** Keep the contract, but restore causal (one-directional) Bessel/Butterworth as an exact incremental stage with carried `lfilter` state. Refuse only bidirectional filters and denoise, and ideally only under F1.1's condition.
  - **F1.4** Keep the removal if Luke explicitly accepts it. Then add a migration message that names the affected protocol and dock, and say in the changelog what replaces it.

### F2. Promising that kept partials stay readable, and that devices tolerate an abandoned emitter call, spreads per-run isolation through every layer

- **Where:**
  - acq4/util/partial_results.py:62–149 (`PartialRun` per run, stop checks between every device and handler, bounded join that leaves the thread running)
  - acq4/Manager.py:994, 1279–1285
  - acq4/devices/Device.py:330–335 (the contract on every `DeviceTask`)
  - acq4/devices/daq_result.py:36–46 (lock "because a call the Task stopped waiting for may still be running")
  - acq4/devices/Camera/Camera.py:640–646, 788–808 (captures `_exposureEdges`/`_future` first, "touches only that run's state")
  - acq4/drivers/nidaq/SuperTask.py:250–259, 313, 356–405 (reader gets its run's buffers/events/error list as arguments; new raw buffers and Events per run; `_joinReader` on `start()` for a leftover reader)
- **Scope:** in-diff
- **Problem:** Two contracts drive this design:
  - (a) `Task.stop()` waits only `_EMITTER_JOIN_TIMEOUT` and then leaves a hung handler or device call running, so every device must stay consistent while such a call overlaps `getResult()` or the next `configure()`.
  - (b) A handler may keep partials and read them "from any thread at any time", so each run must allocate fresh buffers rather than reuse the previous run's.

  Contract (a) is now an obligation on every `DeviceTask` implementer (Device.py docstring). The `ResultAccumulator` lock, Camera's capture-first pattern, SuperTask's argument-passing of run state and `start()`-time join, and `PartialRun`'s per-run object exist mainly for the timeout case. The only things that can hang there are buggy handler or device code: DAQ reads tick every 0.1 s, so they always exit. AGENTS.md prefers a loud failure to running on in an uncertain state. A hung handler that stalls `stop()`, or an error raised after the timeout, is the acq4 norm. Leaving a live thread behind and making all devices defend against it is not.

  Contract (b) benefits no in-repo consumer. Docks draw immediately, and `TaskRunner` keeps only the newest partial per dock.
- **Importance:** 3. A broad, permanent concurrency obligation on all device tasks, for a failure mode that only buggy code reaches.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Join the emitter without a timeout, or raise if it does not finish. Drop the "may overlap getResult()/configure()" clause from `DeviceTask.partialResult`. Then simplify the Camera capture pattern, SuperTask's per-run argument passing and its start-time join, and `PartialRun`'s stop checks between devices.
  - **F2.2** Narrow (b) to "valid until the next run starts", so buffers can be reused across runs.
  - **F2.3** Keep both, and document why in the user-facing API, if Luke has a real consumer that keeps partials across runs.

### F3. "A handler may call any Task method, including stop() and getResult()" restructures Manager.Task locking for a use the change puts out of scope

- **Where:**
  - acq4/Manager.py:1229–1253 (`isDone` rewritten so `stop()` runs after leaving `taskLock`)
  - acq4/Manager.py:1279–1285 (`stop()` must not be called with `taskLock` held)
  - acq4/Manager.py:1340–1342 (`getResult()` no longer holds `taskLock`)
  - acq4/Manager.py:1344–1356 (contract)
  - acq4/util/partial_results.py:141 (self-join skip)
- **Scope:** in-diff
- **Problem:** The handler contract allows a handler to call `isDone()`, `getResult()` and `stop()` from the emitter thread. Since `stop()` joins the emitter and those methods take `taskLock`:
  - `stop()` can no longer be called under `taskLock`, which is a new rule for every caller.
  - `isDone()` was restructured to call `stop()` after leaving the lock.
  - `getResult()` dropped its lock.
  - `PartialRun.stop` needs a "called from my own thread" escape.

  The only handler in the repo (`TaskThread._emitPartialFrame`) just emits a Qt signal. Stopping a task based on a partial result ("early stop") is listed as out of scope.
- **Importance:** 3. It changes the core Task locking discipline for every task to serve a speculative reentrancy use.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Document that handlers must not call blocking Task methods (`stop`, `getResult`). Have `stop()` set the emitter's stop flag and join inside or outside the lock as before, and revert the `isDone`/`getResult` restructuring.
  - **F3.2** Keep the reentrancy contract, but add it together with the early-stop feature that needs it, with that feature's tests.

### F4. Camera frames held back until their exposure edge settles, so partial frame times are final, though no consumer reads partial frame times

- **Where:** acq4/devices/Camera/Camera.py:640–646, 788–846 (`partialResult`, `_timedByExposure`, `_frameSettling` with three modes, `_exposureOnsets`), 853–891 (`exposureOnsets`, `_ExposureEdges` with lock and incremental scan), 894–925 (`onsets` threaded into `CameraTaskResult`)
- **Scope:** in-diff
- **Problem:** "Settled means final" applied to cameras requires a frame's time to be final before the frame may be published. That adds:
  - a thread-safe incremental edge scanner,
  - three settling modes, including `'fixed'`, which publishes no frames at all during the run,
  - holding frames back to a later partial,
  - an `onsets` parameter threaded through `CameraTaskResult`.

  The end use is `CameraTaskGui.handlePartialResult`, which shows the newest frame's pixels and never reads frame times. No analysis module consumes partial frames. Without the premise, a partial would simply be the frames from `future.peekAtResult()` with provisional camera-timestamp times, and the final result would compute exposure-based times once, as the old code did. Sharing one exposure-timing rule between partial and final results is a fair cleanup, but the incremental scanner and the gating exist only for the premise.
- **Importance:** 3. A sizeable, concurrency-sensitive mechanism, with 384 lines of dedicated tests, that serves no consumer and delays and suppresses live frames.
- **Action:** ask_human
- **Solutions:**
  - **F4.1** Publish arrived frames in partials, with times documented as provisional until `isComplete()`. Compute onsets only in `getResult()` and drop `_ExposureEdges`, `_frameSettling` and the gating.
  - **F4.2** Keep the gating only for `'exposure'` mode, without the incremental scanner: rescan the settled exposure prefix per emission, which is cheap at ≤20 Hz.

### F5. An adaptive paint-time budget, with a Paint-event re-delivery hack and a new TaskGui API, on top of a fixed 20 Hz throttle

- **Where:**
  - acq4/util/repaint_throttle.py:11–66 (`RepaintBudget`, `_PaintTimer`)
  - acq4/devices/Device.py:466–476 (`TaskGui.liveDisplayWidgets`)
  - acq4/modules/TaskRunner/TaskRunner.py:121, 901–908
- **Scope:** in-diff
- **Problem:** Repaints are already capped at `MAX_REPAINT_RATE` per dock, and the "Update every" spin cannot go below 1/20 s. On top of that, the change:
  - charges each dock's paint time to a shared budget by installing an event filter that intercepts every Paint event of every pyqtgraph view in each dock and re-sends it via `sendEvent`. Filters added later see paints twice.
  - never removes that filter, so all later paints, including user pans and final plots, are timed and charged.
  - adds a public `TaskGui.liveDisplayWidgets()` method that no dock overrides.

  The live curves already use peak downsampling and clip-to-view, and the camera dock shows one frame. No measured case on the rig needed adaptive pacing. The only consumer is TaskRunner.
- **Importance:** 3. Fragile Qt event plumbing and a new device-GUI API for a protection the fixed throttle mostly already gives.
- **Action:** fix
- **Solutions:**
  - **F5.1** Keep `RepaintThrottle` at a fixed rate, charging only the time of its own `fn` calls (or nothing). Drop `_PaintTimer`, `chargePaintsOf` and `liveDisplayWidgets`.
  - **F5.2** If adaptive pacing is wanted, measure the paint cost from the throttle's call to the next idle (`QTimer.singleShot(0)`) instead of intercepting paint events.

### F6. The no-copy premise hands consumers full-length arrays whose unsettled tail is uninitialized memory

- **Where:**
  - acq4/devices/daq_result.py:75 (`np.empty`), 97–108
  - acq4/util/partial_results.py:41–59
  - acq4/modules/TaskRunner/analysisModules/AnalysisModule.py:24–32
- **Scope:** in-diff
- **Problem:** To avoid copies, every partial is a full-length `TaskResultArray` over the run's buffer. Values past `settlement()` are "undefined", and the buffer comes from `np.empty`. Anyone who uses the object like the final MetaArray gets plausible-looking garbage and no error: `result['Channel': 'primary'].mean()`, plotting `result['primary']`, or code written against `newFrame` and reused for `newPartialFrame`. The analysis-module and programmatic consumers named in the intent are exactly the ones who will do this. The in-repo docks are safe only because each one slices by settlement by hand.
- **Importance:** 3. A silent-wrong-answer trap in the public partial API that AGENTS.md specifically warns against, and it is cheap to close.
- **Action:** fix
- **Solutions:**
  - **F6.1** Allocate float buffers with `np.full(..., np.nan)`, once per run, so unsettled reads are visibly NaN. Keep integer dtypes as they are, or document them.
  - **F6.2** Hand out a view truncated to the minimum input settlement, or copy the settled prefix per emission (cheap at ≤20 Hz). This gives up the "partial is the final buffer" identity, which no consumer relies on.

### F7. Permanent stored metadata and API for an out-of-scope feature: `validSamples`, `validFrames`, `isComplete()`

- **Where:**
  - acq4/devices/daq_result.py:32–34, 125
  - acq4/devices/Camera/Camera.py:901, 931–937
  - acq4/util/partial_results.py:36–38
  - doc/source/userGuide/devices/NiDAQDevice.rst:64–65
- **Scope:** in-diff
- **Problem:** `validSamples` is written into every stored record's DAQ info, and `validFrames` into camera info, both "currently always the full record". The stated purpose is a future early-stop feature that is out of scope. Once files are written with them, the fields can't be withdrawn, and today they carry no information. `isComplete()` is public, but nothing outside tests reads it: handlers only ever get partials, and `handleResult` only gets finals.
- **Importance:** 2. A small cost now, but a permanent file-format commitment with no consumer.
- **Action:** fix
- **Solutions:**
  - **F7.1** Drop `validSamples`/`validFrames` (and the doc lines) until early stop exists and defines their meaning.
  - **F7.2** Drop `isComplete()`, or keep it only if F4.1 or F6 needs it to mark provisional data.

### F8. `newPartialFrame` still promises frames sent for error reports that no longer exist

- **Where:** acq4/modules/TaskRunner/analysisModules/AnalysisModule.py:24–32 (in the diff, but outside the listed paths); acq4/util/partial_results.py:106–128
- **Scope:** in-diff
- **Problem:** The analysis-module contract says "A frame is also sent when an error is reported, so it may omit devices or repeat unchanged results". The error path was removed in #706, and `PartialRun.emit` now skips frames whose settlement did not change. Authors of the first analysis module to implement the hook would code against a contract that is no longer true.
- **Importance:** 2. A stale public contract with an easy, obvious fix.
- **Action:** fix
- **Solutions:**
  - **F8.1** Rewrite the docstring: a frame comes only when some device's settlement changed, and it holds every device whose `partialResult()` returned a result.
