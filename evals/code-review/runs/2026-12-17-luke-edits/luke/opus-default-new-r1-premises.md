# Premises review: partial task results (mini-rig 175c16bf..84a26ece)

Lens: premises. Skill files used: `skill-new/SKILL.md`, `skill-new/premises.md`.

The goal Luke stated is only this: a running Task can deliver results while it runs, to TaskRunner docks, analysis modules and programmatic consumers, opt-in per task. All the contracts below were set by the implementer: "settled means final, bit for bit", "the partial result *is* the final result", bounded thread joins, adaptive repaint budget, and permanent `validSamples` metadata. For each one I followed what it introduces to the code that finally uses it:

- **Docks** (`DAQGenericTaskGui`, `MultiClampTaskGui`, `CameraTaskGui`): they draw the settled prefix or the newest frame. `handleResult` then removes the live curve and redraws everything from the final result (`DAQGeneric/taskGUI.py:144-149`).
- **Analysis modules:** none of them overrides `AnalysisModule.newPartialFrame`. Only a test does.
- **Programmatic consumers:** the only caller of `Task.addPartialResultHandler` is TaskRunner (`TaskRunner.py:1164`). Its handler only emits a Qt signal.

So no code in the repo relies on a partial being exact, on it being the same object as the final result, on `isComplete()`, or on `validSamples`/`validFrames`.

### F1. The "settled values are final, bit for bit" premise has no consumer, and it removed NI-DAQ filtering for every user and replaced the result path even for tasks that don't opt in

- **Where:** acq4/devices/NiDAQ/accumulator.py:10-24 (checkCommand), :47-166 (DaqChannelAccumulator); acq4/devices/NiDAQ/nidaq.py:169, :238-244, :295-302; acq4/devices/daq_result.py:22-139; acq4/devices/Device.py:322-338 (partialResult contract); acq4/drivers/nidaq/SuperTask.py:310-317, :414-429; doc/source/userGuide/devices/NiDAQDevice.rst:46; acq4/devices/DAQGeneric/taskGUI.py:137-149
- **Scope:** in-diff
- **Problem:**
  - **The cost.** The implementer's description says "settled means final; a published settled value is the stored value, bit for bit". To meet that, the change does three things:
    1. It deletes Bessel/Butterworth and Pointwise filtering from the NI-DAQ device task and its dock. That breaks things for every user, opted in or not: `checkCommand` raises `ValueError` at task creation, and saved protocols that use a filter no longer load.
    2. It replaces the old `getData()` with an incremental computation that both partial and final results share: `DaqChannelAccumulator`, `settledData()`, `channelLayout()`, and `ResultAccumulator` with its per-run buffer, fill counters and lock.
    3. Because that computation must be the only one, it moves every task, including ones with no `updateInterval`, onto the new raw-buffer/`readInto` read path (`SuperTask.start`/`read`). This contradicts "without it nothing changes" in the intent.
  - **No consumer relies on it.**
    - Docks only draw the settled prefix, then throw it away and redraw from the final result.
    - The camera dock shows an image, not values or times.
    - No analysis module consumes partials.
    - The only handler forwards to the GUI.
  - **Why a weaker contract would do.** A live display needs "these samples are the recorded samples so far", not "these equal the stored, filtered, downsampled result". The exactness buys a guarantee nobody reads, and pays for it with a user-facing feature and a second processing architecture.
  - **Weaker alternative.** Partials would be views of the scaled raw samples read so far, a preview. The final result would come from the old `getData()` path, filters included, so only opt-in tasks would read in chunks.
- **Importance:** 5 — it removes a user-facing capability from every user, justified only by a contract the implementer set themselves, with no consumer for it. A human has to decide this.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Weaken the contract: a partial is a preview of the samples recorded so far (mapped to device units, optionally decimated for display), with no promise that it equals the final result. Restore the old `getData()`, filters included, for the final result. Keep chunked reads only when `updateInterval` is set. This removes `DaqChannelAccumulator`'s role in the final result, `checkCommand`'s filter refusal, `settledData`/`channelLayout`, and `ResultAccumulator`'s shared-buffer machinery (see F2, F5, F8). It is listed first because it removes the cause; F1.2 keeps both mechanisms.
  - **F1.2** Keep exactness only where it is free. Unfiltered commands keep the incremental path. Commands that request a filter publish no partials, or partials flagged as unfiltered previews, and apply the filter at `getResult()`. Filtering comes back, but two paths stay.
  - **F1.3** Keep the change as it is, but only with Luke's explicit agreement that dropping filtering for all users is acceptable. The PR description currently records this only as the implementing agent's choice.

### F2. Bounded joins leave emitter and reader threads running into the next run, which forces every device to handle overlapping calls and lets the DAQ be stopped mid-read

- **Where:** acq4/util/partial_results.py:130-149; acq4/Manager.py:994, :1279-1285; acq4/drivers/nidaq/SuperTask.py:19, :356-405, :445-458; acq4/devices/Device.py:331-335; acq4/devices/daq_result.py:35-45; acq4/devices/Camera/Camera.py:640-646, :788-800, :868-893
- **Scope:** in-diff
- **Problem:**
  - **What the code does.** `PartialRun.stop(5 s)` and `SuperTask._joinReader(5 s)` log an error on timeout and carry on with the thread still alive.
  - **What that forces:**
    - The base `DeviceTask.partialResult` docstring now requires every implementer to "keep its state consistent" while a stale call overlaps `getResult()` or the next `configure()`.
    - `ResultAccumulator` needs a lock that exists only for that overlap. After an unbounded join, partialResult/getResult/reset never run at the same time.
    - `CameraTask.partialResult` captures `_exposureEdges`/`_future` into locals so a stale call touches the right run, and `_ExposureEdges` carries its own lock.
    - `_readChunks` hands per-run buffers to the thread and re-checks `stop` to keep a stale reader from acting on the next run. Its docstring admits that "a handler call already in progress when the join times out is not covered".
    - `SuperTask.stop` documents that NI tasks may be stopped and unreserved while the reader is still inside a DAQmx read.
  - **What it guards against.** A handler or device that hangs. The only handler emits a Qt signal. The only chunk handler (`NiDAQTask._onChunk`) copies a chunk. The reader's DAQmx reads time out every 0.1 s.
  - **The project rule.** AGENTS.md says failures should surface rather than be stepped around. Here a hang becomes a logged message plus a thread that may corrupt the next run or race DAQmx teardown.
- **Importance:** 4 — a hypothetical hang puts a concurrency obligation on every DeviceTask implementer, adds locks to two classes, and permits a DAQmx teardown race. Its only payoff is avoiding a visible hang the project would rather see.
- **Action:** fix
- **Solutions:**
  - **F2.1** Join without a timeout in both places, or raise on timeout instead of continuing. Then drop the overlap clause from `DeviceTask.partialResult`, the `ResultAccumulator` and `_ExposureEdges` locks, the per-run argument threading and stale-run stop checks in `_readChunks`, and the "may still be in a read" caveat. This removes the cause. Documenting the overlap, the current approach, only describes it.
  - **F2.2** If a hang guard is truly wanted, put it where hangs can actually happen: a timeout on the TaskRunner handler's own work, which is already queued to the GUI thread. Keep the device-facing join unbounded.

### F3. Two consumers each read one settled count, yet every result type now carries a per-component settlement map and must be the final object itself; Laser gets no live display because of it

- **Where:** acq4/util/partial_results.py:20-60; acq4/devices/daq_result.py:97-108, :110-139; acq4/devices/Camera/Camera.py:896-924; acq4/devices/Laser/Laser.py:908-909; acq4/devices/DAQGeneric/DaqChannelGui.py:216-220; acq4/devices/DAQGeneric/taskGUI.py:137-142; acq4/devices/Device.py:322-330
- **Scope:** in-diff
- **Problem:**
  - **The contract.** "The partial result *is* the final result": devices publish the object `getResult()` will return, sharing its buffer, and tagged with `settlement()` per component. It introduces:
    - `SettlementMixin`;
    - `TaskResultArray`, a MetaArray subclass whose slices and copies silently become plain MetaArray;
    - a `row()` workaround for MetaArray's copying indexers;
    - per-run buffer allocation so that old results aren't overwritten.
  - **What the end uses read.**
    - `DAQGenericTaskGui` reads one count per displayed input channel.
    - `OutputChannelGui.showLiveData` is a no-op, so output columns being settled from the first partial is never displayed.
    - MultiClamp reads only `'primary'`.
    - The camera dock reads only `'frames'`.
  - **Who it excludes.** Devices whose final result is a new object cannot meet the contract. `LaserTask.partialResult` returns None, so the Laser dock shows nothing live, which falls short of the intent.
  - **A weaker version.** A partial could be a plain MetaArray view of `buffer[:, :n]` (still zero-copy) with `n` the common settled length, and the camera's partial could be a frame list. No settlement API or result subclass would be needed, and Laser could publish its DAQ channels.
- **Importance:** 3 — a base-interface shape (methods on every result type, plus the identity contract) that its consumers don't use, and it keeps one device out entirely.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Make `partialResult()` return a plain view of what has been recorded so far: a MetaArray over the common settled prefix, or a frame list for cameras. Drop `SettlementMixin`, `TaskResultArray`, the identity requirement, and Laser's opt-out.
  - **F3.2** Keep per-component settlement but drop the "same object as final" requirement. Laser can then publish, and `getResult()` no longer has to wrap the shared buffer.

### F4. Camera frames are held back until exposure edges settle, but nothing reads partial frame times

- **Where:** acq4/devices/Camera/Camera.py:640-646, :788-850 (partialResult, _timedByExposure, _frameSettling, _exposureOnsets), :853-893 (exposureOnsets, _ExposureEdges), :896-1004 (CameraTaskResult onsets plumbing); acq4/devices/Camera/taskGUI.py:120-135
- **Scope:** in-diff
- **Problem:**
  - **What the camera code does.** To make a partial's frame times final, a frame counts as settled only after the DAQ exposure samples that time it have settled. This needs:
    - a three-mode `_frameSettling` ('fixed' / 'exposure' / 'timestamps');
    - an incremental, locked `_ExposureEdges` scanner shared by partial and final results;
    - `onsets` threaded into `CameraTaskResult`.
  - **What reads it.** The camera dock shows `frames()[-1].data()` and never reads times. No analysis module consumes partials. The gating therefore only delays the image the user sees: by up to one DAQ chunk, and for the whole run under a fixed frame count.
  - **What it rests on.** The gating exists only to serve F1's exactness premise.
- **Importance:** 3 — a camera-specific mechanism (about 100 lines plus a lock) whose only effect a user can see is a later image.
- **Action:** ask_human
- **Solutions:**
  - **F4.1** Publish arrived frames (`future.peekAtResult()`) and compute frame times only for the final result from the full exposure trace. `_ExposureEdges`, `_frameSettling`, and the shared-onsets plumbing then go. This follows naturally from F1.1.
  - **F4.2** Keep the gating but drop `_ExposureEdges` incremental scanning and its lock in favour of a scan over the settled prefix on each call. This is cheaper in code, but it keeps the premise.

### F5. Adaptive repaint budget: a paint-timing event filter and a new `TaskGui.liveDisplayWidgets()` hook, with a tuning knob and hook override nobody uses

- **Where:** acq4/util/repaint_throttle.py:11-67 (RepaintBudget, _PaintTimer), :70-124; acq4/devices/Device.py:466-476; acq4/modules/TaskRunner/TaskRunner.py:900-908
- **Scope:** in-diff (TaskRunner.py is outside the listed paths, but in the same diff)
- **Problem:**
  - **What it is.** `RepaintBudget` charges GUI time against an `idleFactor` (default 2.0, never set by any caller). To time paints it installs `_PaintTimer`, which re-sends every Paint event through the widget's whole filter chain. Its own docstring warns that filters installed later see each Paint twice.
  - **What it adds to the base class.** `liveDisplayWidgets()` on every `TaskGui`, with "override to name other live views" guidance. No device overrides it.
  - **What already handles the problem.** The live displays already limit their own cost: `LiveCurve` uses peak downsampling and `setClipToView`, and `RepaintThrottle` merges submissions at 20 Hz.
  - **The docs promise too much.** They present the budget as keeping "costly paints from saturating the GUI thread" for any dock. In practice it is a heuristic whose knob nobody tunes, built on an event re-dispatch trick, and it is a foundation other widgets are invited to plug into.
- **Importance:** 3 — a reusable utility and a base-class hook whose adaptive part has no demonstrated need, and its mechanism alters Qt event delivery for the widgets it watches.
- **Action:** fix
- **Solutions:**
  - **F5.1** Keep `RepaintThrottle` at a fixed maximum rate. Drop `RepaintBudget`, `_PaintTimer` and `TaskGui.liveDisplayWidgets()`.
  - **F5.2** If the GUI really needs pacing that adapts to load, charge only the time of the throttled `fn` call (no event filter and no new TaskGui hook). Also remove `idleFactor` from the public signature until someone tunes it.

### F6. `validSamples` / `validFrames` are permanent stored, user-documented metadata that always equal the full record and have no reader

- **Where:** acq4/devices/daq_result.py:32-34, :125; acq4/devices/Camera/Camera.py:901-902, :931-937; doc/source/userGuide/devices/NiDAQDevice.rst:65
- **Scope:** in-diff
- **Problem:**
  - **What they store.** Every DAQ device result now stores `info[-1]['DAQ'][ch]['validSamples']`, which the docs describe as "currently always the full record". Camera results store `validFrames`, which is `len(frames)`.
  - **Who reads them.** Nobody, outside tests.
  - **What justifies them.** Early stop on a partial-result decision, which the description explicitly puts out of scope.
  - **The cost.** Fields written into data files are a format commitment that lasts forever, and the user guide documents them now. When early stop is designed, it may want different semantics, for example per-channel valid ranges or a flag.
- **Importance:** 3 — a permanent data-format and documentation commitment for an out-of-scope feature, carrying no information today.
- **Action:** fix
- **Solutions:**
  - **F6.1** Drop both fields and the doc line. Add them together with the early-stop feature that gives them meaning.

### F7. `isComplete()` and the `complete` flag are labelled "Public API" but nothing outside tests calls them

- **Where:** acq4/util/partial_results.py:27-38; acq4/devices/daq_result.py:136-139; acq4/devices/Camera/Camera.py:908-924
- **Scope:** in-diff
- **Problem:** Partial and final results already reach consumers through different paths: `partialResult()` vs `getResult()`, `handlePartialResult` vs `handleResult`, `sigPartialFrame` vs `sigNewFrame`. Nothing outside the tests asks a result whether it is complete. The flag adds a constructor argument and a public method to every result type.
- **Importance:** 2 — small, but it is surface area on a base interface that invites reliance without a use.
- **Action:** fix
- **Solutions:**
  - **F7.1** Remove `isComplete()` and the `complete` argument. Tests that check it should check the delivery path instead.

### F8. Allowing handlers to call any Task method, `stop()` included, forced `Task.isDone`, `getResult` and `stop` to be restructured around `taskLock`

- **Where:** acq4/Manager.py:1229-1254 (isDone moves stop outside taskLock), :1279-1285, :1340-1356; acq4/util/partial_results.py:138-141
- **Scope:** in-diff
- **Problem:**
  - **The promise.** `addPartialResultHandler` promises that a handler "may call any method of this task, including isDone(), getResult() and stop()".
  - **What it forced:**
    - `stop()` joins the emitter before taking `taskLock`;
    - `isDone()`'s timeout path was rewritten to call `stop()` after releasing the lock;
    - `getResult()` lost its lock;
    - `PartialRun.stop` special-cases being called on the emitter thread.
  - **Who uses it.** The only handler (TaskRunner) calls no Task method. It emits a signal, and the GUI thread acts later.
  - **A weaker version.** "Handlers must not call back into the Task synchronously; queue to another thread" would let the old lock structure stand.
- **Importance:** 2 — moderate restructuring of `Manager.Task` locking for a capability no caller uses. The restructuring is already done and is small.
- **Action:** ask_human
- **Solutions:**
  - **F8.1** Narrow the handler contract to "must not call into the Task synchronously". Restore the original `isDone`/`getResult` locking and drop the current-thread special case.
  - **F8.2** Keep the permission, and accept the current restructuring as the cost of supporting future early-stop handlers.
