# Premises review: claude/partial-task-results (175c16bf..84a26ece)

Lens: premises. I looked for the requirements and contracts that add the most complexity, and followed each new type, method and control to the code that finally uses it.

The maintainer asked for one thing: a running Task can deliver results while it runs, opt-in per task. The implementing agent's description adds several contracts the maintainer did not ask for. The findings below cover the ones whose cost is out of proportion to what they buy.

### F1. "Settled values are final" is used to justify deleting NI-DAQ filtering, but the contract does not require that

- **Where:** acq4/devices/NiDAQ/accumulator.py:10–24 (`checkCommand`), acq4/devices/NiDAQ/nidaq.py:169, acq4/devices/NiDAQ/taskGUI.py:51–58, acq4/devices/NiDAQ/TaskTemplate.ui (filter/denoise controls removed), doc/source/userGuide/devices/NiDAQDevice.rst:46–65
- **Scope:** in-diff
- **Problem:**
  - **What was removed.** The description marks this as breaking. Bessel and Butterworth filtering and Pointwise denoise are gone from the NI-DAQ task and its dock. A command that still asks for them raises `ValueError`.
  - **Why it was removed.** The stated reason is that a filter "could not be made exact while streaming". That only rules out *settling* a filtered channel during the run. It does not rule out filtering the channel.
    - A filtered channel could stay unsettled (`nSettled = 0`) until `finalize()` filters the whole record. The "settled = final" promise would still hold.
    - The live view would simply show nothing for that channel. Every channel that is not filtered would still stream.
    - The settle-spec design that #706 removed handled exactly this case ("components that won't update during the run").
  - **Not in the maintainer's intent.** The intent is "deliver results while it runs … opt-in per task". Removing a feature for every user, including users who never turn on live updates, goes beyond it.
  - **Hazard with saved tasks.** `NiDAQTask.restoreState` calls `checkCommand(state)` before restoring anything. TaskRunner (TaskRunner.py:531–537) catches that error per dock and only logs it. So when a user loads a saved task that used a filter:
    - the whole NiDAQ dock keeps its defaults, including rate, downsample and trigger device, not just the filter setting;
    - the next run records at the default rate with no downsampling and no filter;
    - saving the task then overwrites the original settings.
- **Importance:** 4 — a breaking removal of a user feature, outside the stated intent and not needed by the contract given for it, with a silent wrong-settings path on load.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Keep filtering, applied in `DaqChannelAccumulator.finalize()` over the whole record. A filtered channel's accumulator does not settle during the run, so its live curve is simply absent. This keeps both the feature and the "settled = final" contract.
  - **F1.2** Weaken the contract for filtered channels: publish the unfiltered values as a preview, marked as not final. Docks draw them; `getResult()` returns the filtered record.
  - **F1.3** If the maintainer does want filtering removed, do it in its own PR with his sign-off. Make `restoreState` drop the filter and denoise keys with a warning and still restore rate, downsample and trigger, rather than refusing the whole dock state.

### F2. Requiring devices to tolerate a partialResult() call that outlives its run puts a hard-to-meet burden on every device, for a case nothing needs

- **Where:** acq4/util/partial_results.py:62–70, 130–149; acq4/Manager.py:994, 1253, 1278–1285, 1340–1356; acq4/devices/Device.py:322–337; acq4/devices/daq_result.py:34–78; acq4/devices/Camera/Camera.py:640–648, 788–808; acq4/drivers/nidaq/SuperTask.py:356–405
- **Scope:** in-diff
- **Problem:**
  - **The design.** `PartialRun.stop()` and `SuperTask._joinReader()` each wait 5 s for their thread, then log and continue with the thread still running. The new rule that comes with it ("a call may still be running during getResult() or the next configure(); the device must keep its state consistent across such overlaps", Device.py:331–336) now binds every `DeviceTask` implementer.
  - **What it costs.** That rule is why the following exist:
    - the lock in `ResultAccumulator` and its "any thread may call any method" contract;
    - Camera's `_resetRunState` and the local copies taken at the top of `partialResult()`;
    - SuperTask passing each run's buffers and events as thread arguments, and the "outlives its run" notes in both threads.
  - **Devices do not actually meet it.** `CameraTask.partialResult` keeps its own `edges` and `future`, but then calls `DAQGenericTask.partialResult(self)` and `_frameSettling()`, which read the *current* run's state. `ResultAccumulator._allocate()` caches `_cols` on its first call. If a leftover call from the previous run lands on a reused Task between `configure()` (`_resultAcc.reset()`, `bufferedChannels = []`, DAQGeneric.py:298–300) and `createChannels()`, it caches an empty column list. `getResult()` then returns `None` for the whole run, with no error. [INFERENCE: traced in the code, not run]
  - **Nothing needs the tolerance.** The only handler in the tree, `TaskThread._emitPartialFrame`, just emits a Qt signal. Device `partialResult()` calls are short copies under a lock. The SuperTask reader is limited by a 0.1 s read timeout. A thread still running after 5 s means a hung driver or a bug. AGENTS.md says to let such failures surface, not to keep going in a state no one can reason about.
  - **A second contract with no user.** `addPartialResultHandler` also promises that a handler "may call any method of this task, including isDone(), getResult() and stop()". That promise forced:
    - the `isDone()` rework that moves `stop(abort=True)` out from under `taskLock`;
    - `getResult()` dropping `taskLock`;
    - the `stop()`-from-the-emitter-thread special case.

    Its only purpose is early stop, which the description calls out of scope.
- **Importance:** 3 — this concurrency contract spans five files, devices already break it in ways that silently lose data, and it pays off only in a hang case that should fail loudly anyway.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Join the emitter and reader threads without a timeout (or with a long timeout that *raises* from `stop()`). Drop the overlap clause from `DeviceTask.partialResult`, the camera's local copies, and SuperTask's per-run thread arguments. A hang then shows as a hang, with a stack trace to debug.
  - **F2.2** Keep the timeout, but have `Task.execute()` refuse to start while the previous run's emitter is still alive. That limits overlap to the same run, which the accumulator lock already covers.
  - **F2.3** Narrow the handler contract to "must not call back into the task" until early stop exists. Then the `isDone()` and `getResult()` changes to `taskLock` can be reverted.

### F3. Holding camera frames back until their exposure edge settles serves no consumer: the dock only shows the newest frame's pixels

- **Where:** acq4/devices/Camera/Camera.py:640–645, 788–851 (`partialResult`, `_timedByExposure`, `_frameSettling`, `_exposureOnsets`), 853–891 (`exposureOnsets`, `_ExposureEdges`), 894–921; acq4/devices/Camera/taskGUI.py:120–134
- **Scope:** in-diff
- **Problem:**
  - **What it does.** A frame counts as settled only once the DAQ exposure samples that fix its time have settled.
  - **What that requires.**
    - `_ExposureEdges`: a locked, incremental edge scanner whose state is shared between `partialResult()` and `getResult()`, so the final frame times now depend on state built up during the run;
    - a three-way `_frameSettling` mode ('fixed' / 'exposure' / 'timestamps');
    - `onsets` passed into `CameraTaskResult`;
    - the rule that fixed-count acquisitions publish no frames at all.
  - **Who uses it.** The only end use is `CameraTaskGui.handlePartialResult`, which calls `result.frames()[-1].data()`. Nothing in the tree reads `frameTimes()`, `asMetaArray()` or onsets of a *partial* camera result. A frame's pixels are final the moment it arrives; only its time could change.
  - **What it costs the user.** In exposure-timed mode, the live image lags by up to one DAQ chunk for no visible gain.
- **Importance:** 3 — roughly 60 lines plus a cross-thread lock and a shared state machine exist only to make a value final that nobody reads during the run.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Make partial camera results hold `future.peekAtResult()` as-is, with `settlement()['frames'] = len(frames)`. State that frame times are final only in the final result, or don't offer `frameTimes()` on a partial. Compute onsets once from the final `daqResult` in `getResult()`. This removes `_ExposureEdges`, `_frameSettling` and the onsets plumbing; `exposureOnsets()` stays as the one-pass helper.
  - **F3.2** Keep the gating only if the maintainer names a consumer that needs final frame times mid-run, such as an analysis module.

### F4. The adaptive repaint budget re-sends every Paint event through an event filter and adds a TaskGui method, on top of a rate cap the UI already enforces

- **Where:** acq4/util/repaint_throttle.py:11–66 (`RepaintBudget`, `_PaintTimer`), 69–124; acq4/devices/Device.py:466–476 (`liveDisplayWidgets`); acq4/modules/TaskRunner/TaskRunner.py (`_partialRepaint`, spin bound `1 / MAX_REPAINT_RATE`)
- **Scope:** in-diff
- **Problem:**
  - **The premise.** "Costly live displays get fewer, not slower, repaints." To meet it, the change adds:
    - a shared `RepaintBudget`;
    - `_PaintTimer`, an event filter that re-sends each Paint event to its own widget so it can time it. Its docstring admits that later filters see each Paint event twice;
    - `TaskGui.liveDisplayWidgets()`, a new method every dock inherits.
  - **The rate cap is enforced twice.** TaskRunner's "Update every" spin cannot go below `1 / MAX_REPAINT_RATE`, so partial results already arrive at 20 Hz or less. `RepaintThrottle` caps docks at the same 20 Hz again. What actually protects the GUI is the throttle's "keep only the newest pending" merging, plus charging `fn`'s own call time.
  - **What needs paint timing.** Live curves already use peak downsampling and `clipToView`. Only the camera `ImageItem` render is a plausible heavy paint that `fn`'s time does not include.
- **Importance:** 3 — a fragile Qt mechanism and a new public method on every TaskGui buy a refinement that a simpler throttle mostly provides. A reviewer may reasonably keep it for camera images.
- **Action:** fix
- **Solutions:**
  - **F4.1** Keep `RepaintThrottle` with its newest-only merging and charge only `fn`'s call time. Drop `_PaintTimer`, `chargePaintsOf` and `TaskGui.liveDisplayWidgets`.
  - **F4.2** If camera paint cost is the real concern, handle it in the camera dock, for example by skipping a frame while the previous `setImage` render is pending, or by using a lower live rate for images. Don't build a general paint-timing mechanism.
  - **F4.3** Pick one place for the 20 Hz bound: the spin's lower bound or the throttle's `maxRate`, not both.

### F5. `validSamples` and `validFrames` are permanent stored metadata with no reader, added for an early-stop feature that is out of scope

- **Where:** acq4/devices/daq_result.py:32–35, 125; acq4/devices/Camera/Camera.py:901–902, 931–937; doc/source/userGuide/devices/NiDAQDevice.rst:65
- **Scope:** in-diff
- **Problem:**
  - **What is added.** Every stored DAQ channel gets `validSamples`, documented as "currently always the full record". Camera `info()` gets `validFrames`, which equals the frame count that the array shape already gives.
  - **No reader.** Nothing in the tree reads either key. The description says it is so early stop "can be added later".
  - **Nothing is lost by deferring.** An absent key can just as well mean "full record" once early stop exists.
  - **What keeping it costs.** File-format and documentation surface that every future reader must handle, for a value that today carries no information.
- **Importance:** 2 — small code, but a permanent format commitment that currently tells nobody anything.
- **Action:** fix
- **Solutions:**
  - **F5.1** Drop both keys and the rst line. Add them together with early stop, defining "absent = full record".

### F6. "The partial result is the object getResult() will return, shaped like it" shuts LaserTask out of live display; `isComplete()` has no caller

- **Where:** acq4/devices/Laser/Laser.py:908–909; acq4/devices/Device.py:322–329; acq4/util/partial_results.py:36–38
- **Scope:** in-diff
- **Problem:**
  - **Laser gets no live data.** `LaserTask.partialResult()` returns `None` because its `getResult()` appends a power or switch row to the DAQ result. As a result, a laser dock shows nothing live even though its DAQ channels are being recorded and settled. `DAQGenericTask.partialResult()` would serve the docks as-is: they loop over `listColumns()` and `settlement()`, so a missing component is harmless. Only the docstring's "otherwise shaped like getResult()'s" forbids it.
  - **`isComplete()` is unused.** It is documented as "Public API" but has no caller. Partial and final results already arrive by different paths (handler vs `getResult()`).
- **Importance:** 2 — a minor loss of coverage and a small piece of API with no use.
- **Action:** fix
- **Solutions:**
  - **F6.1** Weaken the shape rule to "its components are a subset of getResult()'s". Delete `LaserTask.partialResult` so the DAQ channels stream.
  - **F6.2** Remove `isComplete()` until something needs it.

### F7. `AnalysisModule.newPartialFrame` still describes error-only frames that #706 removed

- **Where:** acq4/modules/TaskRunner/analysisModules/AnalysisModule.py:24–32
- **Scope:** in-diff (outside the listed paths)
- **Problem:** The docstring says "A frame is also sent when an error is reported, so it may omit devices or repeat unchanged results." `partialResultErrors` is gone, and `PartialRun.emit` skips frames whose settlement did not change. An analysis-module author, one of the consumers named in the intent, would write defensive code for a case that no longer happens.
- **Importance:** 2 — misleading API documentation for a named consumer; the fix is trivial.
- **Action:** fix
- **Solutions:**
  - **F7.1** Replace that sentence with the real rule: frames come only when some device's settlement changed, and include every device whose `partialResult()` returned one.
