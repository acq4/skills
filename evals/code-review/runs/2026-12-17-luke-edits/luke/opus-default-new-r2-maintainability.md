# Maintainability review — claude/partial-task-results (175c16bf..84a26ece)

Lens: maintainability. Line numbers are at head (84a26ece).

### F1. CameraTask.partialResult claims a leftover call "touches only that run's state", which is false, and the overlap contract that makes the claim necessary is passed on to every device

- **Where:** acq4/devices/Camera/Camera.py:788–806 (docstring line 792); acq4/devices/Device.py:322–338 (the "bounded time … must keep its state consistent across such overlaps" paragraph); acq4/util/partial_results.py:130–149 (`PartialRun.stop`, "Device tasks must tolerate that call overlapping their getResult()"); acq4/drivers/nidaq/SuperTask.py:356–386 (`_readChunks`, "A handler call already in progress when the join times out is not covered")
- **Scope:** in-diff
- **Problem:** `Task.stop()` and `SuperTask._joinReader()` give up after 5 s and leave the thread running. As a result, every `DeviceTask.partialResult()` (and the NI-DAQ chunk handler) has to stay correct while it overlaps `getResult()` and the next run's `configure()`. CameraTask says it meets this because it snapshots `_exposureEdges` and `_future` at entry. But it then calls `DAQGenericTask.partialResult(self)`, which reads the shared `_resultAcc`. `DAQGenericTask.configure()` resets `_resultAcc` (DAQGeneric.py:298), so a call that outlasts its run allocates and reads the **next** run's buffer and combines it with the old run's edges and frames. `_frameSettling()` and `_timedByExposure()` also read live task attributes. Anyone debugging a stale or mixed partial would trust the docstring and look in the wrong place. Anyone writing a new device gets a contract that its most complex implementer does not meet, and nothing tests it. The docs record the hazard in four places but don't remove it.
- **Importance:** 3 — a false correctness claim about concurrency, plus a contract every device author must reason about.
- **Action:** ask_human (this challenges the implementer's choice of a bounded join that leaves the thread running)
- **Solutions:**
  - **F1.1** Remove the overlap: have `Task.stop()` wait for the emitter's in-progress call with no timeout. The SuperTask reader can do the same once the handler has returned. A hung handler then hangs `stop()` visibly, which fits AGENTS.md ("let it bubble"). Then delete the overlap paragraphs in Device.py, partial_results.py, daq_result.py, Camera.py and SuperTask.py. This is better than F1.2 or F1.3 because each device no longer has to defend against a case that nothing tests.
  - **F1.2** Keep the bounded join, but make stale calls unable to reach later runs: `PartialRun` passes a per-run token or state object into `partialResult()`, and devices refuse it once a new run starts. Then the docstring claim is enforced rather than just asserted.
  - **F1.3** If both are declined, fix the Camera docstring to say what an overlapping call can actually read (the next run's DAQ buffer). This only describes the problem and leaves it in place.

### F2. `Task.stop()` documents "Must not be called with taskLock held", and `execute()` breaks that rule on its own error path

- **Where:** acq4/Manager.py:1279–1286 (docstring), 1204–1208 (`except:` → `self.abort()` while `holdingTaskLock` is still True after a configure or start failure)
- **Scope:** in-diff
- **Problem:** The rule is stated without exceptions, but `execute()` calls `abort()`→`stop()` with taskLock held whenever a device fails to configure or start. Today this is safe only because the emitter starts after the last device starts, so `_partialRun.stop()` finds no thread. A reader either thinks `execute()` has a deadlock bug, or misses that the error path depends on the emitter starting late. Moving `_partialRun.start()` earlier, or adding a step that can fail after it but before the unlock, would bring back a 5 s stall followed by a logged error, and nothing points to the cause. Nothing checks the rule.
- **Importance:** 3 — a stated invariant that the class's own code breaks, where the safety depends on unrelated ordering.
- **Action:** fix
- **Solutions:**
  - **F2.1** In `execute()`'s `except:`, release taskLock (set `holdingTaskLock = False`) before calling `abort()`, so the docstring rule holds everywhere.
  - **F2.2** Otherwise, state the actual rule in the docstring ("…while the emitter may be running; execute()'s error path calls it before the emitter starts") and add a comment at the `abort()` call.

### F3. `validSamples` / `validFrames` are documented as "currently always the full record" and carry no information

- **Where:** doc/source/userGuide/devices/NiDAQDevice.rst:65; acq4/devices/daq_result.py:31–34, 125; acq4/devices/Camera/Camera.py:898–903, 931, 937
- **Scope:** in-diff
- **Problem:** The lens calls this out directly: "currently always" is something true today, written into user docs and a docstring. Analysis code will either assume the value always equals the full length (and break when early stop arrives), or add handling for shorter records that no code path produces now. `validFrames` is defined as "every frame it holds", which is just `len(frames)` stored a second time. The fields exist for a feature the description says is out of scope ("validSamples is permanent metadata so it can be added later"). Until then they are written to every stored record and promise something that has no defined meaning yet.
- **Importance:** 3 — permanent stored metadata with documented semantics that only describe the present.
- **Action:** ask_human (this challenges the implementer's decision to add the field before early stop exists)
- **Solutions:**
  - **F3.1** Drop `validSamples` and `validFrames` until early stop exists, and add them with real semantics in that change.
  - **F3.2** If the fields stay, delete ", currently always the full record" and "i.e. every frame it holds" from the docs and docstrings rather than rewording them, and keep only the definition ("number of valid samples in this record").

### F4. The NI-DAQ user guide keeps a paragraph about the removed filter and denoise features

- **Where:** doc/source/userGuide/devices/NiDAQDevice.rst:46
- **Scope:** in-diff
- **Problem:** The user guide describes features that no longer exist and how they are refused. The `ValueError` from `accumulator.checkCommand` and the task GUI's restore already names the setting and tells the user to filter downstream, so this paragraph repeats the error message and goes stale on its own. Readers of the guide learn about controls they will never see.
- **Importance:** 2 — easy deletion; user docs should describe what exists.
- **Action:** fix
- **Solutions:**
  - **F4.1** Delete the sentence starting "The NiDAQ device does not filter or denoise data: …". Put the change in the CHANGELOG/release notes instead.

### F5. `TaskGui.handlePartialResult` promises a delivery rate

- **Where:** acq4/devices/Device.py:455–464 ("at most a few tens of times per second")
- **Scope:** in-diff
- **Problem:** The rate comes from today's `MAX_REPAINT_RATE` and repaint budget in TaskRunner, not from any contract a dock may rely on. Dock authors will size their per-call work to it, or treat it as a guarantee, and it changes whenever the throttle is tuned. The rest of the docstring (GUI thread, newest partial only, taskStarted first, may end without handleResult) is behaviour docks should rely on.
- **Importance:** 2 — a timing claim in an API docstring.
- **Action:** fix
- **Solutions:**
  - **F5.1** Delete ", at most a few tens of times per second". Keep "with the newest partial result; intermediate partials may be skipped".

### F6. `RepaintThrottle._wait()` returns a duration and does not wait

- **Where:** acq4/util/repaint_throttle.py:105–107, 110, 115
- **Scope:** in-diff
- **Problem:** The name says it acts (blocks) but it returns the seconds left before a paint is allowed. `if self._wait() > 0:` reads as if it were blocking inside a GUI-thread timer callback. This is the lens's own example.
- **Importance:** 2 — misleading name, easy fix.
- **Action:** fix
- **Solutions:**
  - **F6.1** Rename to `_delayUntilAllowed()` or `_remainingWait()`.

### F7. Three different things are called `exposureOnsets` / `onsets` in Camera.py

- **Where:** acq4/devices/Camera/Camera.py:808–838 (`_timedByExposure` says "see exposureOnsets"; method `CameraTask._exposureOnsets(edges, daqResult)`), 853–866 (module function `exposureOnsets(exposure, start, stop, startsHigh)`), 868–892 (`_ExposureEdges.onsets(daqResult)`)
- **Scope:** in-diff
- **Problem:** The module function scans a trace range. The `_ExposureEdges.onsets` method caches incremental scans. The `CameraTask._exposureOnsets` method returns `None` unless frames are timed by exposure. The method and the function differ only by a leading underscore, and "see exposureOnsets" could mean either one. Someone tracing why `onsets` is `None` for a triggered camera can easily read the wrong function.
- **Importance:** 2 — confusable names in code that is hard to follow already.
- **Action:** fix
- **Solutions:**
  - **F7.1** Rename the method to say what it decides, e.g. `_frameOnsetsOrNone()`, or inline it at its two call sites. Change the cross-reference to "see exposureOnsets()" (the module function).

### F8. The end of `Task.isDone()` only runs after a timeout, and nothing in the code says so

- **Where:** acq4/Manager.py:1220–1254
- **Scope:** in-diff
- **Problem:** `self.stop(abort=True); raise self._done` sits after the `with self.taskLock:` block, and only the `timedOut` path reaches it. To confirm that, a reader has to check that every other branch inside the block returns or raises. The comment explains why it is outside the lock but not that only a timeout gets there. Adding a branch that falls through (for example a new early-out without `return`) would silently abort the task.
- **Importance:** 2 — control flow that is easy to break by accident.
- **Action:** fix
- **Solutions:**
  - **F8.1** Return or raise explicitly inside the block for every non-timeout outcome and put the tail under `if timedOut:` with a final `raise self._done`, or move the timeout check into a helper that returns the error, and call `stop()` and `raise` right after the `with` block under an explicit `if`.

### F9. `_PaintTimer` re-sends Paint events, which its name hides

- **Where:** acq4/util/repaint_throttle.py:31–41, 43–66
- **Scope:** in-diff
- **Problem:** The class is an event filter that consumes each Paint event and re-delivers it with `sendEvent` so it can time the call. As a side effect, any filter installed later sees each Paint event twice. That is documented in two docstrings, but the name ("timer") suggests it only observes. Someone debugging duplicate paint handling in a dock will not suspect it.
- **Importance:** 2 — a surprising side effect behind an innocent name.
- **Action:** fix
- **Solutions:**
  - **F9.1** Rename it to say what it does (e.g. `_PaintRedispatcher`), so the side effect shows up wherever it is used.

### F10. Public methods that only tests call

- **Where:** acq4/drivers/nidaq/SuperTask.py:293–295 (`samplesRead()`); acq4/util/repaint_throttle.py:102–103 (`isPending()`, no docstring); acq4/util/live_curve.py:21–25 (`show(..., params)`; `params` is not described: it is the sequence-parameter dict passed to `PlotItem.plot`)
- **Scope:** in-diff
- **Problem:** `samplesRead()` and `isPending()` have no production callers. `rawChannelData`'s docstring makes `samplesRead()` look like part of the reader protocol, when the chunk handler actually gets `nRead`. `LiveCurve.show`'s `params` gives no hint of what it is for.
- **Importance:** 1 — fine to notice.
- **Action:** ignore
- **Solutions:**
  - **F10.1** Fold the `samplesRead()` reference in `rawChannelData`'s docstring into "samples before the handler's *nRead*". Describe `params` in `LiveCurve.show`.
