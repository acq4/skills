# Bugs review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

I checked the core claim, that frames are published as settled only once their times are final, and it holds. `_ExposureEdges` detects on-edges the same way `frameTimes()` does, including the `triggerProtocol` sample-0 case. The settled count only grows, and the frames are a prefix of the final list. In precise mode, each settled frame `i` gets `onTimes[i]` from settled samples, and the unsettled zero tail cannot add an on-edge. The locking between the reader-thread `partialResult()` and `getResult()` has no deadlock: `getResult()` takes `_partialLock` only after the DAQ reader is joined, and partials never block on it. The existing camera tests pass (36 passed). The findings below are what remains.

### F1. When the DAQ part of `getResult()` raises, the frames are dropped and the camera is left in the wrong state

- **Where:** acq4/devices/Camera/Camera.py:764–791 (getResult), 748–753 (stop's `stopCamera()`)
- **Scope:** in-diff
- **Problem:** `getResult()` calls `DAQGenericTask.getResult()` first, and nothing after it sits in a try/finally. This PR makes that call raise on purpose (`ResultAccumulator._fail`): when published settled values differ from the final data, when layout or dtype don't match, or when a chunk listener holds the lock too long. If it raises:
  - `_future.stop()`/`wait()` never run. The frames don't depend on the DAQ mismatch, but they are thrown away anyway: `Manager.Task.stop` records the camera result as `None`.
  - The restore block never runs. A camera that `stop()` halted with `stopCamera()` (`_dev_needs_restart and _dev_was_running`) stays stopped, so live view stays dead. A camera started only for this task (`not _dev_was_running`) keeps running.
  - `_resultComplete` stays False, so the partial object held by docks never completes. With `storeData`, `storeResult()` calls `getResult()` again and it raises again. That exception escapes `Manager.Task.stop`'s storeResult loop, which has no guard, so devices after the camera in `self.tasks` are never stored.

  I checked this with the PR's own fakes: after a raising DAQ `getResult()`, `dev.calls == []`, the future is not stopped, and `partial.isComplete()` is False on every retry. The code was already shaped like this, but the PR adds a designed failure path that now goes through it.
- **Importance:** 3: the PR's loud-failure path, when it fires, takes valid frames and camera hardware state down with it.
- **Action:** fix
- **Solutions:**
  - **F1.1** Catch the DAQ exception, still collect the frames and run the camera stop/restart (in a `finally`), then re-raise.
  - **F1.2** Alternatively, finish the result with the frames and `daqResult=None`, log the DAQ error, and restore the camera as normal.

### F2. The camera falls back to a new result object where the stated contract says it should raise

- **Where:** acq4/devices/Camera/Camera.py:776–783
- **Scope:** in-diff
- **Problem:** If the final frames do not extend the published partial frames, `getResult()` logs a *warning* and returns a new `CameraTaskResult`. The PR says that when settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object", and `ResultAccumulator` does raise. Anyone who received the partial object is left with an object that never becomes `isComplete()`: TaskRunner docks, `addPartialResultHandler` consumers, `AnalysisModule.newPartialFrame`. That object advertised frames as final that are not the stored ones, and only a warning-level log records it. Today the branch is practically unreachable, because the frame future only appends. `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` locks in the fallback.
- **Importance:** 2: contradicts the stated failure contract, but no current path reaches it.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Log at error and raise, matching `ResultAccumulator._fail`.
  - **F2.2** Keep the fallback on purpose and document it as the camera's exception to the loud-failure rule.

### F3. `settleSpecs()` reports frames as updating even when nothing will drive camera partials

- **Where:** acq4/devices/Camera/Camera.py:818–829
- **Scope:** in-diff
- **Problem:** Except for fixed-count runs, `'frames'` always gets a finite delay: 0 s ("camera timestamps") or the exposure channel's delay. But camera frames are only published when some device's DAQ reader emits a chunk. In a task with no buffered DAQ channels, such as a camera-only task with "Update every" on, `partialUpdateReport` sees every component as updating. The `!` button stays hidden and the user gets no live frames and no explanation. In precise mode the reported lag also leaves out the wait for each pulse's falling edge, which is up to one exposure time. The PR lists "tasks with no buffered DAQ channels get none" as a known limit.
- **Importance:** 1: a known, documented limit, and only the report text is wrong.
- **Action:** ignore
- **Solutions:**
  - **F3.1** Have `Manager.Task.settleSpecs()` mark every component as not updating when no task in it has buffered DAQ channels.

### F4. `frameTimes()` on early partial results emits RuntimeWarnings

- **Where:** acq4/devices/Camera/Camera.py:1052–1055, 1077 (reached through `partialResult()` at 793–816)
- **Scope:** outside-diff
- **Problem:** `CameraTaskResult` is now handed to consumers while it holds only a short settled prefix. Calling `frameTimes()`/`asMetaArray()` on it takes `.mean()` of empty slices (`txLen`/`expLen`, which are never used). With exactly one pulse and one frame settled, it also computes `framePeriod = 0/0`. Both emit "Mean of empty slice" and "invalid value encountered in scalar divide" RuntimeWarnings. I confirmed this with a probe: it happens on the first precise partial with 1 settled frame, and on the first Normal-mode partial before any pulse. The returned times are still correct. The PR's tests silence this with an autouse `RuntimeWarning` filter.
- **Importance:** 1: log noise only; values are right.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Drop the unused `txLen`/`expLen` and guard the `framePeriod` division when `len(times) == 1`.

### F5. Per-run partial-result state is never reset on re-execution

- **Where:** acq4/devices/Camera/Camera.py:629–632, 646 (configure)
- **Scope:** in-diff
- **Problem:** `resultObj`, `_resultComplete` and `_exposureEdges` are set only in `__init__`. Re-running the same Task is supported elsewhere: `DAQGenericTask.configure()` resets its accumulator for each run, `Manager.Task.execute()` resets partial state on each execute, and TestPulse re-executes its task. A re-executed camera task would return run 1's completed result from both `partialResult()` and `getResult()`, skipping run 2's frame collection and camera restore. The old `resultObj is None` gate had the same effect, and no in-tree caller re-executes a task that contains a camera.
- **Importance:** 1: inherited behaviour that no current path reaches.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Reset the three fields at the top of `configure()`.
