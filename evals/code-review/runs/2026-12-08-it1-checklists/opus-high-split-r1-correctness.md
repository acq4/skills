# Correctness review: acq4/devices/Camera/Camera.py

Range: `mini-rig` 175c16bf..`claude/partial-task-results` 8fe76c61. Paths in scope: `acq4/devices/Camera/Camera.py`. I read the callers and collaborators this file depends on: `ResultAccumulator`, `SettlementMixin`/`TaskResultArray`, `FrameAcquisitionFuture`, `Manager.Task.emitPartialResults`/`settleSpecs`, the camera dock's `handlePartialResult`, and the camera tests.

I checked that settled frame times equal final times. `_ExposureEdges` uses the same on-edge rule and index base as `frameTimes()`, including the `triggerProtocol` sample-0 case. A frame counts as settled only once its on-edge sits in settled samples. Unsettled DAQ samples are zero-filled (`np.zeros` in `ResultAccumulator._allocate`), so the partial `onTimes[:n]` equals the final `onTimes[:n]`. Settled counts only grow. The lock order (`_partialLock`, then accumulator `_lock`, then `result.lock` with tryLock on the reader thread) has no cycle. `_isPrefixOf` compares by identity, and that works because `peekAtResult()` and `resolve()` hand out the same `Frame` objects. I could not run the tests: neither local env imports the worktree (`acq4-torch` has no `PyQt5.QtCore`, `acq4` has no `gentletask`).

### F1. `asMetaArray()` can return None for a non-empty result because the reader thread clears caches concurrently

- **Where:** acq4/devices/Camera/Camera.py:986–1002 (`return self._marr` at 1002, outside `with self.lock`); clearer at 933–947 (`_updatePartial` → `_clearCaches`) and 954–961 (`_finish`)
- **Scope:** outside-diff (unchanged lines, but the change is what makes the race reachable)
- **Problem:** `asMetaArray()` builds `_marr` under `self.lock`, releases the lock, and only then reads `self._marr`. Before this change nothing mutated a `CameraTaskResult` after construction. Now `_updatePartial()` runs on the DAQ reader thread at every partial (about 20 Hz) and `_finish()` runs on the getResult thread. Either one can take the lock in that gap and set `_marr = None`. A consumer reading the live object then gets `None` and typically crashes with `AttributeError`/`TypeError`; `AnalysisModule.newPartialFrame` explicitly invites reading the live object. The same diff already moved `asArray()`'s `return` inside the lock for this reason, but missed the method right below it.
- **Importance:** 3 — an intermittent crash in public-API consumers during runs; rare, but a one-line fix.
- **Action:** fix
- **Solutions:**
  - **F1.1** Indent `return self._marr` into the `with self.lock:` block, as was done for `asArray()`.
  - **F1.2** Add a test that holds a partial result, calls `asMetaArray()` in a loop on one thread while `partialResult()` grows the frames on another, and asserts the return value is never None.

### F2. Camera `getResult()` returns a different object with a warning, where the stated contract says to log and raise

- **Where:** acq4/devices/Camera/Camera.py:774–784
- **Scope:** in-diff
- **Problem:** The PR says "If settled values, layout or dtype disagree with the final data … `getResult()` logs and raises instead of returning a different object", and `ResultAccumulator` does raise. The camera instead logs a warning and builds a fresh `CameraTaskResult` when the final frames do not extend the published settled frames. Anyone holding the partial object (dock, analysis modules, handlers) keeps an object that never becomes `isComplete()`. Frames that were published as settled are silently dropped from the stored result. `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` pins this behaviour, so it looks deliberate. Either the code or the PR description is wrong. In practice the branch is close to unreachable: partial frames are always a prefix of `FrameAcquisitionFuture._frames`, which only appends.
- **Importance:** 2 — a contract mismatch on a near-unreachable path; it matters because "settled means final" is the feature's core promise.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Make it consistent with the DAQ path: log an error and raise `RuntimeError`, and update the test.
  - **F2.2** Keep the fallback and change the PR description and `getResult()` docstring to say the camera returns a new object on mismatch.

### F3. The `'frames'` SettleSpec understates the lag in precise-timing mode

- **Where:** acq4/devices/Camera/Camera.py:818–829 (line 826)
- **Scope:** in-diff
- **Problem:** In precise-timing mode, frame k settles only once (a) its exposure pulse's falling edge is in settled DAQ samples (`completePulses` requires an off-edge after the on-edge) and (b) the frame itself has arrived from the camera. The declared delay is just the exposure channel's delay (`exposure.delay`), which leaves out the exposure duration and the readout/transfer time. With a 500 ms fluorescence exposure, the TaskRunner `!` report would give an expected lag near the DAQ chunk delay, while frames actually trail by at least 500 ms plus readout. That is misleading, though not a data error.
- **Importance:** 2 — the report text is wrong; the data is not.
- **Action:** fix
- **Solutions:**
  - **F3.1** Add the commanded exposure time (from `camCmd['params']` or `dev.getParam('exposure')`) to the delay, and say in the reason that readout latency comes on top.
  - **F3.2** Change the reason string to "waits for each exposure pulse to end and its frame to arrive", so the number is not read as the whole lag.

### F4. `'frames'` is declared as updating even when the task has no DAQ input to drive partials

- **Where:** acq4/devices/Camera/Camera.py:827–828; consumed by `Manager.Task.settleSpecs` and the TaskRunner `!` report
- **Scope:** in-diff
- **Problem:** Partials are emitted only from DAQ reader threads (`emitPartialResults`). A task with `updateInterval` set whose only recorded device is the camera never calls `partialResult()`. `settleSpecs()` still returns `SettleSpec(0.0, "camera timestamps")`, so the `!` indicator, whose job is to list components that won't update, stays hidden while the camera dock never updates. The PR lists "no buffered DAQ channels → no partials" as a known limit, but the indicator does not surface it. The camera alone cannot decide this, because another device's DAQ chunks also drive camera partials. The check belongs at task level.
- **Importance:** 2 — a silent no-update in a documented-limit case that the UI exists to explain.
- **Action:** log_friction
- **Solutions:**
  - **F4.1** In `Manager.Task.settleSpecs` (or the TaskRunner report), mark every component as not updating when no device task has buffered DAQ input channels.

### F5. A failed DAQ `getResult()` skips the camera's frame collection and restart, and the PR adds new ways for it to fail

- **Where:** acq4/devices/Camera/Camera.py:766–791 (`DAQGenericTask.getResult(self)` at 767, before `_future.stop()` and the restart block at 786–790)
- **Scope:** in-diff (the ordering itself predates this PR)
- **Problem:** `ResultAccumulator.getResult()` now raises `RuntimeError` when settled values or layout disagree, or when a chunk listener holds the result for more than 2 s. `CameraTask.getResult()` calls it first, so on that path the camera future is never stopped and collected. The restart block also never runs: if the camera was running before the task and needed a restart, `stop()` called `stopCamera()`, and nothing starts it again. The live view stays dead after a failed task. Retrying hits the same raise, because `_resultComplete` stays False and the accumulator re-checks.
- **Importance:** 2 — rare (it fires only on the loud-failure paths), but it leaves the device in the wrong state.
- **Action:** fix
- **Solutions:**
  - **F5.1** Wrap the body after `DAQGenericTask.getResult` in `try/finally` so the restart/stop block always runs. Alternatively, collect frames and restore the camera before re-raising the DAQ error.
