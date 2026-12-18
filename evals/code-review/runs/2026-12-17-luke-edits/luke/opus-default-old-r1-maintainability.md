# Maintainability review: claude/partial-task-results (175c16bf..84a26ece)

Lens: maintainability. I assume the code works and ask what the next person to read, debug or change it will get wrong.

### F1. The PR description documents APIs and guarantees that no longer exist

- **Where:** PR description (sections "How it works", "API", "TaskRunner", "Loud failures"); compare acq4/Manager.py:1341–1370, acq4/util/partial_results.py:62–149, acq4/devices/daq_result.py:111–139
- **Scope:** in-diff (PR text that becomes the merge record)
- **Problem:** The description still talks about several things that are gone. Handlers are described as running "on the DAQ reader thread", but they now run on a Task-owned emitter thread (`PartialRun`). It describes `Task.partialResultErrors`, `DeviceTask.settleSpecs()`/`SettleSpec`, the `info[-1]['DAQ'][ch]['partialsFailed']` flag and the red `!` button, and none of them exist. It says failing handlers are "isolated". In fact any handler or device exception ends partial results for the whole run (`PartialRun._run`). It also says `getResult()` "logs and raises" when settled values, layout or dtype disagree with the final data. `ResultAccumulator.getResult()` only checks that each column is fully settled. Someone who reads the merge commit or PR to learn the feature will look for symbols that don't exist and will believe there is a consistency check that is gone (see F2). `grep` for any of those names finds nothing in the tree.
- **Importance:** 3: this text is the main explanation of a 950-line feature, and it gets the error model and the API wrong.
- **Action:** fix
- **Solutions:**
  - **F1.1** Rewrite the description before merge to match the code: the emitter thread, "an exception ends partials for the run, logged", no consistency check, and none of the removed APIs.

### F2. Nothing checks "a partial's settled part equals the final result, bit for bit", and a subclass can break it silently

- **Where:** acq4/devices/Device.py:322–337; acq4/devices/Laser/Laser.py:908–909; acq4/devices/DAQGeneric/DAQGeneric.py:429–431 (outside the paths in scope)
- **Scope:** in-diff (Device.py, Laser.py); outside-diff (DAQGeneric.py)
- **Problem:** `DeviceTask.partialResult()` says the settled part "equals the values getResult() will return, bit for bit". Since #704/#706 removed the comparison, nothing verifies this. `DAQGenericTask.partialResult()` returns the accumulator buffer no matter what a subclass's `getResult()` does. `LaserTask` gets this right only by overriding `partialResult()` to return `None`. Its comment says what `getResult()` does ("appends the power or switch waveform") but not the rule that requires the override: a subclass whose `getResult()` changes the values or layout must not publish the base partial. The next person who writes a `DAQGenericTask` subclass that rescales or adds a row will copy the `MockClampTask` pattern (only `getResult()` overridden) and publish partials that differ from the final data. Nobody will see an error. They may also "simplify" Laser by deleting an override that looks like it does nothing.
- **Importance:** 3: this is the feature's core contract, and only one comment guards it; that comment states the symptom, not the rule.
- **Action:** fix
- **Solutions:**
  - **F2.1** In the `DAQGenericTask.partialResult()` docstring (and briefly in `DeviceTask.partialResult()`), say that a subclass whose `getResult()` changes values or rows must override `partialResult()`, and reword the Laser comment to give that reason, e.g. "final result has an extra row, so the base partial would not match it".
  - **F2.2** Weaken the contract instead: say the partial matches the accumulator's columns, and that subclasses may extend the final result, so consumers know not to assume identical layout.

### F3. `validSamples` and `validFrames` are stored on every record but always equal a count already stored

- **Where:** acq4/devices/daq_result.py:30–34, 125; acq4/devices/Camera/Camera.py:901–903, 931–937; doc/source/userGuide/devices/NiDAQDevice.rst:65
- **Scope:** in-diff
- **Problem:** `validSamples` is set to `len(res['data'])`. The same info dict already holds `numPts`, which `DaqChannelAccumulator.finalize` sets to `numOutput`, the same number. The docs admit it is "currently always the full record". `validFrames` is always `len(frames)`, the frame count of the array stored next to it. These are permanent fields in data files, kept for a possible future early stop. Until then, someone writing analysis code sees two sample counts in the same dict, can't tell which one is authoritative, and may write code that relies on `validSamples` < `numPts` meaning something. Once files exist, the field can't be removed or redefined without breaking compatibility. The implementer made this choice and the stated intent doesn't ask for it.
- **Importance:** 3: it puts redundant, currently meaningless metadata into every stored DAQ and camera record, and that is hard to undo.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Drop `validSamples`/`validFrames` until early stop exists, and add them together with the behaviour that gives them meaning.
  - **F3.2** Keep them, but document them in `numPts`'s doc entry as "≤ numPts; differs only when a task is stopped early (not yet possible)", so readers know which field is authoritative.

### F4. `Task.stop()` says "must not be called with taskLock held", but `execute()` does exactly that

- **Where:** acq4/Manager.py:1279–1285; acq4/Manager.py:1111–1113, 1203–1213
- **Scope:** in-diff
- **Problem:** The new `stop()` docstring forbids calling it while holding `taskLock`. If configure or start fails, `execute()`'s `except:` calls `self.abort()` → `stop()` while `holdingTaskLock` is still True. That is safe only because the emitter starts after every device has started, so `PartialRun.stop()` has no thread to join. Nothing says so. A reader will either decide `execute()` has a deadlock bug and restructure it, or decide the rule is loose. If someone later moves `_partialRun.start()` earlier, they will create the real hang without noticing.
- **Importance:** 2: misleading, and it hides the ordering that the safety depends on, but the fix is one sentence.
- **Action:** fix
- **Solutions:**
  - **F4.1** State the real rule ("must not hold taskLock once the emitter may be running"), and add a comment at the `except:` in `execute()`: the emitter starts last, so `abort()` there never joins it.

### F5. `isDone()`'s timeout path is a flag that falls through past the `with` block

- **Where:** acq4/Manager.py:1228–1254
- **Scope:** in-diff
- **Problem:** To call `stop()` outside `taskLock`, the timeout case now sets `timedOut = True`, and every other path inside the lock must `return`. Code after the `with` block runs `stop(abort=True); raise self._done` without checking why it got there. Anyone who later adds a branch inside the lock that doesn't return (a log line, a new status) will abort the task and raise whatever `_done` holds, possibly `False`. The coupling is invisible. Only the trailing comment hints at it, and it explains the lock, not the fall-through.
- **Importance:** 2: a trap for the next edit in a central method, and easy to make explicit.
- **Action:** fix
- **Solutions:**
  - **F5.1** After the `with` block, write `if timedOut: self.stop(abort=True); raise self._done`, so the abort path is stated rather than implied by every other branch returning.

### F6. Three Camera names for "exposure onsets" have different signatures and meanings

- **Where:** acq4/devices/Camera/Camera.py:814, 833–838, 853–865, 880–891
- **Scope:** in-diff
- **Problem:** The module-level `exposureOnsets(exposure, start, stop, startsHigh)` scans a raw slice. `CameraTask._exposureOnsets(edges, daqResult)` decides whether frames are exposure-timed and returns `None` if not. `_ExposureEdges.onsets(daqResult)` does the incremental scan. `_timedByExposure`'s docstring says "(see exposureOnsets)" without saying which one. A reader jumping by name will land in the wrong function, and a change meant for one (e.g. the rising-edge threshold) is easy to make in another. The module-level function is public, but nothing outside this file uses it.
- **Importance:** 2: friction when debugging frame timing, and renaming fixes it.
- **Action:** fix
- **Solutions:**
  - **F6.1** Rename by role, e.g. `_risingEdges(trace, start, stop, startsHigh)` for the scanner and `_frameOnsets(edges, daqResult)` for the method, and point the docstring reference at the right one.

### F7. `SuperTask.read()` returns `(data, nPts)` pairs whose second element is always `self.numPts`

- **Where:** acq4/drivers/nidaq/SuperTask.py:414–429, 474
- **Scope:** in-diff
- **Problem:** `read()` was rewritten to return views of the run's raw buffers, but it keeps the old driver `Task.read()` shape `{key: (data, nPts)}`. The second element is now the constant `self.numPts`, and the only caller (`getResult`) uses `[0]`. A reader of the docstring will think `nPts` can differ per task or be shorter than the buffer, e.g. after a partial read, and handle a case that can't happen.
- **Importance:** 2: small and misleading, and the fix is local.
- **Action:** fix
- **Solutions:**
  - **F7.1** Return `{key: data}` and drop the `[0]` in `getResult()`.

### F8. `_READER_JOIN_TIMEOUT`'s comment promises a bound nothing enforces

- **Where:** acq4/drivers/nidaq/SuperTask.py:19
- **Scope:** in-diff
- **Problem:** "covers one read tick plus one chunk-handler call" suggests that a join timeout means a hung reader. The chunk handler (accumulator update plus `notifyPartialData`) has no time limit. With `finish=True`, the reader reads all remaining samples before exiting, which can take several ticks. Someone who sees the "did not exit within 5 s" error will look for a hang that may not exist.
- **Importance:** 1: an inaccurate rationale comment, unlikely to cause harm.
- **Action:** ignore
- **Solutions:**
  - **F8.1** Reword to "generous allowance for a read tick and a handler call; not a guarantee".
