# Correctness review: acq4/devices/Camera/Camera.py

Change: `mini-rig` 175c16bf4865 .. `claude/partial-task-results` 8fe76c61063b. Lens: correctness.

What I checked and found sound:

- **Settled frame times match the final ones.** `_ExposureEdges` uses the same on-edge rule as `frameTimes()`: an int32 diff greater than 0.5, plus a sample-0 edge under `triggerProtocol`. DAQ partials are zero-filled past the settled samples (`ResultAccumulator._allocate` uses `np.zeros`), so no false edge can show up earlier in the record. Settled frames n ≤ `completePulses()` ≤ the on-edges in the settled samples, so `times[:n] = onTimes[:n]` gives the same values in the partial and in the final result.
- **The prefix check holds.** `FrameAcquisitionFuture._frames` is only ever appended to, and `wait()` returns that same list. Fixed-count partials hold no frames.
- **No lock cycle.** I traced `getResult` → `ResultAccumulator._lock`, then `_partialLock`, then `result.lock`, against `partialResult`, which takes `_partialLock` without blocking and `result.lock` by `tryLock`. They cannot deadlock.
- **Tests.** I ran the non-GUI camera tests in the PyQt5 env with no bytecode or pytest cache written. 36 passed, then the run aborted in a Qt-dependent mock test in this headless environment.

### F1. The camera says its frames update live in tasks that can never deliver partials, so TaskRunner's `!` warning stays hidden

- **Where:** acq4/devices/Camera/Camera.py:818–829 (line 828). Related code: acq4/drivers/nidaq/SuperTask.py:346 and acq4/modules/TaskRunner/TaskRunner.py:33–57.
- **Scope:** in-diff
- **Problem:**
  - Partials only come from a NiDAQ chunk reader. That reader only starts when the task has buffered DAQ *input* channels (`if self._chunkHandler is not None and self.raw`).
  - In camera-timestamp mode, `CameraTask.settleSpecs()` always returns `frames: SettleSpec(0.0, "camera timestamps")`.
  - Take a camera-only task, or one where the DAQ only drives the camera trigger (do/ao) and records nothing. No partial ever arrives. But every spec it declares says it updates, so `partialUpdateReport()` returns `''` and the red `!` never shows.
  - The user sets "Update every", sees no live frames and gets no explanation. That is exactly the case the `!` report exists for. No data is harmed.
  - A related case: the DAQ has inputs but chunking is off because the interval is not shorter than the run. NiDAQ's `''` inf spec does show the `!`, but the camera line in the popup then reports an "expected lag", which contradicts it.
- **Importance:** 3. It breaks the PR's own warning in a plausible setup, though it only affects the warning.
- **Action:** fix
- **Solutions:**
  - **F1.1** When no device task declares an ai/di component, have `Manager.Task.settleSpecs()` (or TaskRunner) add a task-level `''` entry: `SettleSpec(inf, "no buffered DAQ input channels")`.
  - **F1.2** Have `CameraTask.settleSpecs()` report `frames` as inf unless some task in `parentTask().tasks` has buffered DAQ inputs. This ties the camera to NiDAQ internals, so F1.1 is cleaner.

### F2. `getResult()` quietly returns a different object when the final frames don't extend the partial, which breaks the PR's stated contract

- **Where:** acq4/devices/Camera/Camera.py:776–783
- **Scope:** in-diff
- **Problem:**
  - The PR says the partial result *is* the final result. It also says that when they disagree, `getResult()` "logs and raises instead of returning a different object". `ResultAccumulator._fail` does exactly that.
  - `CameraTask` instead logs a warning and builds a new `CameraTaskResult`. The published partial is dropped without `_setComplete()`, so anything holding it sees `isComplete()` stay False forever. The `DeviceTask.partialResult()` promise ("the object getResult() will return") is broken.
  - `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` locks this behaviour in.
  - With the futures in the tree this path can't be reached (see the prefix check above). So today the cost is the inconsistency, not wrong data.
- **Importance:** 2. A design inconsistency on a path that can't currently be reached.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Log an error and raise, as `ResultAccumulator._fail` does, and update the test.
  - **F2.2** Keep the fallback, but document it in the `getResult()` docstring and in the PR's "Loud failures" section.

### F3. If completing the DAQ result raises, `CameraTask.getResult()` skips restoring the camera and throws away good frames

- **Where:** acq4/devices/Camera/Camera.py:766–791. Line 767 (`daqResult = DAQGenericTask.getResult(self)`) runs before frames are collected and before the restart block at 786–790.
- **Scope:** outside-diff. The ordering is unchanged, inside a function this PR modifies. The new ways to raise are in acq4/devices/DAQGeneric/resultAccumulator.py:173 (`_fail`) and `_FINISH_LOCK_TIMEOUT`.
- **Problem:**
  - `DAQGenericTask.getResult()` now raises `RuntimeError` in two new cases: settled values or layout disagree with the final data, or a chunk listener holds the result for more than 2 s.
  - `CameraTask.getResult()` calls it first, with no try/finally. If it raises, the `_dev_needs_restart`/`_dev_was_running` block never runs. For example, a camera that `stop()` halted with `stopCamera()` stays stopped, and the live view dies after the task.
  - The frames themselves are fine but are lost. `Manager.Task.stop` sets the camera result to None. With `storeData`, `CameraTask.storeResult()` calls `getResult()` again and raises again. Because the store loop at Manager.py:1320 has no guard, that aborts storage for the remaining devices.
  - This is rare. It could already happen on `getData` errors; the new loud-failure checks add more ways in.
- **Importance:** 2. Rare, but it leaves the camera in the wrong state.
- **Action:** fix
- **Solutions:**
  - **F3.1** Run the camera-restore block in a `finally`. Stop the future and collect the frames before re-raising the DAQ error.

### F4. The `frames` settle delay understates the real lag

- **Where:** acq4/devices/Camera/Camera.py:818–829
- **Scope:** in-diff
- **Problem:**
  - **Precise-timing mode:** a frame settles only after the falling edge of its exposure pulse has settled (`completePulses`) *and* the frame has arrived from the camera. Its lag is at least `exposure.delay` plus the exposure duration plus readout/transfer time. The declared delay is only `exposure.delay`.
  - **Camera-timestamp mode:** it declares 0.0, but frames only arrive after exposure and readout.
  - With exposures of 100 ms or more, which are common in fluorescence imaging, the "expected lag" in the `!` popup is off by more than the update interval. Only the report is wrong.
- **Importance:** 2. Only the report is affected, and the fix is easy.
- **Action:** fix
- **Solutions:**
  - **F4.1** Add the camera's exposure parameter to the declared delay in both modes, or put "plus exposure and readout time" in the reason.

### F5. The `_ExposureEdges` docstring misstates `frameTimes()`' off-edge rule

- **Where:** acq4/devices/Camera/Camera.py:865–871 vs 1048
- **Scope:** in-diff
- **Problem:**
  - The docstring says the class "Uses CameraTaskResult.frameTimes()' edge rule … (an off-edge, less by more than 0.5)".
  - `frameTimes()` actually takes `offTimes` from `exd < 0.5`, which is every sample that doesn't rise. That is an old slip, and it only feeds `txLen`/`expLen`, which nothing uses.
  - The on-edge rule, which is what sets frame times, does match. The off-edge test is this class's own "pulse complete" check.
  - A maintainer touching either function will rely on this docstring, so it should say exactly that.
- **Importance:** 2. The comment is wrong and the fix is trivial.
- **Action:** fix
- **Solutions:**
  - **F5.1** Reword it: the on-edge rule matches `frameTimes()`, and a pulse counts as complete once a later sample falls by more than 0.5. That check is this class's own and is not taken from `frameTimes()`.
