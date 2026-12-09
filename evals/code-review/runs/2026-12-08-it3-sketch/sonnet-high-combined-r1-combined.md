# Review: acq4/devices/Camera/Camera.py, mini-rig@175c16bf..claude/partial-task-results@8fe76c61

Lens: combined (correctness + code health). No files changed, nothing committed.
Worktree: /tmp/claude-1000/s/503268760237/scratchpad/fixture652/worktree (HEAD 8fe76c610, detached/read-only use).

Situations considered for correctness: frame settling in Normal, triggered, triggerProtocol, and fixed-count modes; frames arriving before or after their exposure pulse; pulses straddling chunk boundaries; getResult racing a reader-thread partialResult; DAQ finish raising; partial object consumed by GUI while final completes; repeated getResult. The settle-count logic itself (monotonic, min(arrived, completed pulses), first-frame startsHigh handling, shared Frame identity between peekAtResult and the final list) held up.

### F1. Edge-detection rule is duplicated in `_ExposureEdges` and `_computeFrameTimes`, and the docstring claims they agree when the off-edge rule differs

- **Where:** acq4/devices/Camera/Camera.py:865-905 (`_ExposureEdges`), :1030-1048 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` says it "uses frameTimes()' edge rule ... an off-edge, less by more than 0.5". `_computeFrameTimes` actually computes off times with `exd < 0.5`, which matches nearly every non-rising sample. The on-edge rule and the startsHigh rule are the same in both places, but they are two hand-kept copies. "Settled frame times are final" depends on the on-edge copies agreeing exactly, and nothing in the code ties them together (tests do, but only for today's rule). The incremental scanner (~40 lines, with `_last`, `_scanned`, `_lastOff` state) is also more machinery than needed: with 200 partials of a 10 s record, rescanning the settled prefix each time is cheap and would remove the state.
- **Importance:** 3 — works today and is tested; the false comment and the sync burden are the cost.
- **Action:** fix
- **Solutions:**
  - **F1.1** Extract one module-level helper (`exposureOnEdges(ex, startsHigh)`) used by both `_computeFrameTimes` and the settled-frame count, and recompute over the settled prefix instead of keeping incremental state.
  - **F1.2** If the incremental scanner stays, correct its docstring (on-edges match frameTimes; the off-edge rule is deliberately different and only decides pulse completeness).

### F2. Fallback in `getResult` returns a different object after a warning, contradicting the "partial is the final result" guarantee

- **Where:** acq4/devices/Camera/Camera.py:775-782, `_isPrefixOf` at ~:950
- **Scope:** in-diff
- **Problem:** If final frames do not extend the partial's frames, `getResult` logs a warning and builds a fresh `CameraTaskResult`. The intent says disagreement must log and raise instead of returning a different object (the DAQ side does). Here, consumers holding the partial (TaskRunner dock, analysis modules) keep an object that is never completed (`isComplete()` stays False) while storage and `getResult()` callers get another. `_isPrefixOf` also relies on object identity of Frames, so any future change that copies frames in the monitor/resolve path silently routes every run through this branch.
- **Importance:** 3 — likely unreachable today (list copies share Frame objects, final is a superset), but the failure mode is silent divergence.
- **Action:** fix
- **Solutions:**
  - **F2.1** Log an error and raise RuntimeError, matching the DAQ result's behaviour.
  - **F2.2** Keep the fallback but also mark the abandoned partial (e.g. `_setComplete()` after logging) so holders are not left waiting; document it.

### F3. A raising `DAQGenericTask.getResult` now skips camera restore and future teardown

- **Where:** acq4/devices/Camera/Camera.py:765-791
- **Scope:** in-diff (consequence of the new loud-failure path)
- **Problem:** `getResult` calls `DAQGenericTask.getResult(self)` first. The DAQ accumulator can now deliberately raise RuntimeError (settled values or layout disagree, chunk listener holds result too long). When it does, `self._future.stop()`, `self.dev.stop/start` and `_dev_needs_restart = False` are never run, so a camera that the task stopped or restarted (triggered runs) stays in the wrong state and the frame future keeps collecting. Previously the DAQ call had no such raise path.
- **Importance:** 3 — rare failure, but it leaves a shared device in an unexpected state.
- **Action:** fix
- **Solutions:**
  - **F3.1** Wrap the DAQ result fetch in try/finally (or capture the exception, do the camera teardown, then re-raise).

### F4. Completion state and locking are layered more heavily than the sketch needs

- **Where:** acq4/devices/Camera/Camera.py:629-632 (`_resultComplete`, `_partialLock`), :765-790, :798-816, `_updatePartial` ~:932-945
- **Scope:** in-diff
- **Problem:** Simplest version: the result object carries its own state and one lock. The change has three primitives (`CameraTask.lock`, `_partialLock`, `CameraTaskResult.lock`), skip-if-busy at two levels (non-blocking acquire of `_partialLock`, then `tryLock` on the result lock), and `_resultComplete` which duplicates `resultObj.isComplete()`. Two skip levels mean a partial can return a result that was not updated this round without saying so, and a reader has to prove the lock ordering (`_partialLock` -> result lock) to trust it. It is correct as written, but costly to maintain.
- **Importance:** 2 — correct today; maintenance cost only.
- **Action:** log_friction
- **Solutions:**
  - **F4.1** Drop `_resultComplete` and test `self.resultObj is not None and self.resultObj.isComplete()`.
  - **F4.2** Use the result's own lock for both partial update and finish, with a single skip-if-busy point, and drop `_partialLock`.

### F5. "Does precise timing apply" is decided in two places

- **Where:** acq4/devices/Camera/Camera.py:834-840 (`_preciseTimingApplies`), :1050-1056 (`_computeFrameTimes`, inline `triggerMode == "Normal" and not triggerProtocol` branch)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` says it is true when `frameTimes()` will use the exposure channel, but `frameTimes()` re-derives the same predicate inline (in negated form) and additionally requires `len(onTimes) > 0` and `hasColumn('exposure')` in the result rather than `bufferedChannels`. If the two drift, frames would be released with times that later change. The `len(onTimes) == 0` case (triggered, exposure never pulses) holds every frame back until the end, which is conservative but not stated.
- **Importance:** 2 — consistent now; easy to share.
- **Action:** fix
- **Solutions:**
  - **F5.1** Have `_computeFrameTimes` call `self._task._preciseTimingApplies()` instead of its inline test (keeping the existing `pass` branch only as the else).

### F6. Newly reachable numpy warnings in `_computeFrameTimes` for results with one settled frame

- **Where:** acq4/devices/Camera/Camera.py:1038-1075 (unchanged lines reached by the new partials)
- **Scope:** outside-diff (existing code, newly reachable from the diff)
- **Problem:** In precise mode the first partial that settles a frame has one on-edge. Then `expLen = (offTimes[1:len(onTimes)] - onTimes[1:len(offTimes)]).mean()` is a mean of an empty slice (RuntimeWarning, NaN) and `framePeriod = (times[-1]-times[0])/(len(times)-1)` divides by zero on a numpy float (warning, NaN). `txLen`/`expLen` are never used afterwards. Any dock calling `asMetaArray()`/`frameTimes()` on early partials emits these warnings every update until two pulses settle; tests that require pristine output may trip.
- **Importance:** 2 — noise, not wrong data (the NaNs are not used for times of settled frames).
- **Action:** ask_human (touches unrelated pre-existing lines)
- **Solutions:**
  - **F6.1** Delete the unused `txLen`/`expLen` computations and guard the single-frame `framePeriod` case.

### F7. Settled-frame `SettleSpec` understates lag

- **Where:** acq4/devices/Camera/Camera.py:822-826 (`settleSpecs`)
- **Scope:** in-diff
- **Problem:** The 'frames' spec reuses the exposure channel's delay, but a frame settles only after its pulse's falling edge, camera readout and arrival. The TaskRunner "expected lag" report will say frames lag by the exposure channel delay alone, which is a lower bound by at least one exposure period plus transfer.
- **Importance:** 1 — informational display only.
- **Action:** ignore
- **Solutions:**
  - **F7.1** Add a clause to the `reason` string ("plus exposure and transfer time"), or leave as is.
