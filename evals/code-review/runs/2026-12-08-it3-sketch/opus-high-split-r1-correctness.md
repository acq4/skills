# Correctness review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: correctness. Scope: acq4/devices/Camera/Camera.py, with calls followed into DAQGeneric/ResultAccumulator, FrameAcquisitionFuture, Manager.Task partial emission, and the camera task dock.

Situations checked that behave as the intent says (no finding):
- Settled frame times equal the final ones. In precise mode a frame only settles once its pulse has a falling edge, so its time is always `onTimes[k]` and never the framePeriod extrapolation. Unsettled DAQ samples are zero-filled, so they cannot add a spurious on-edge before the real ones. The `startsHigh`/triggerProtocol rule in `_ExposureEdges` matches `frameTimes()`. Camera-timestamp mode depends only on the frames.
- The prefix property: `FrameAcquisitionFuture._frames` only ever grows (monitor, `_resolveOnStop`, stopWhen frame), so `peekAtResult()[:n]` is always a prefix of `wait()`. A fixed-count acquisition has no `peekAtResult`, so its partials stay empty and its settle spec is inf.
- Locking: the reader thread takes `_partialLock` non-blocking and `CameraTaskResult.lock` with tryLock. `getResult` blocks on both but only after `stop()` has joined the reader. I found no lock-order inversion with the GUI (which takes only `result.lock`).
- `_ExposureEdges.update` gives the same edges whatever the chunking (index bases for the first call and later calls both check out).

### F1. On a frame-prefix mismatch the camera falls back to a new result object with a warning; the intent says getResult() should log and raise

- **Where:** acq4/devices/Camera/Camera.py:776–784, 949–952
- **Scope:** in-diff
- **Problem:** The stated contract under "Loud failures" is that `getResult()` "logs and raises instead of returning a different object", and that "the partial result *is* the final result". `ResultAccumulator._finish` does this for DAQ data. `CameraTask.getResult` does the opposite: if the final frames do not extend the published ones, it logs a warning and returns a new `CameraTaskResult`. The partial object that handlers and docks were holding is then never `_finish`ed, so `isComplete()` stays False on it and its settled frames silently disagree with the stored result. The `getResult` docstring ("the object partialResult() returned, if any") is wrong in that case too. With today's append-only `FrameAcquisitionFuture` the branch can't be reached in practice, which is why this is not rated higher. But it is the exact case the intent promises to make loud, and `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` locks the opposite behaviour in.
- **Importance:** 3 — deviates from an explicitly stated invariant, though only on a path that is unreachable with the current future.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Log an error and raise `RuntimeError` like `ResultAccumulator._fail`, and update the test to match.
  - **F1.2** If falling back is deliberate for cameras, say so in the PR's "Loud failures" section and in the `getResult` docstring.

### F2. If the DAQ part of getResult() raises, the camera is never restored or stopped

- **Where:** acq4/devices/Camera/Camera.py:766–791 (with acq4/devices/DAQGeneric/resultAccumulator.py `_fail`)
- **Scope:** in-diff
- **Problem:** `DAQGenericTask.getResult()` now raises `RuntimeError` by design: when settled values or layout disagree, or a chunk listener holds the result for more than 2 s. `CameraTask.getResult` calls it first, with nothing protecting the rest. When it raises, `_future.stop()` and the restore block are both skipped (the restore block runs `dev.stop(block=True)` and then `dev.start()` if the camera had been running). The result: a camera that `stop()` halted with `stopCamera()` stays stopped, so the live view freezes; a camera the task started stays running; and `_dev_needs_restart` stays set. Before this change that call failed only on `getData` errors. Now it has more ways to fail on purpose.
- **Importance:** 2 — the new raise paths should be rare (the reader is joined first), but the hardware is left in the wrong state when they happen.
- **Action:** fix
- **Solutions:**
  - **F2.1** Put the frame wait, `_future.stop()` and the camera restore in a `try/finally` around the DAQ result, so the camera is restored before the error propagates.

### F3. The expected lag reported for frames in precise-timing mode is too short

- **Where:** acq4/devices/Camera/Camera.py:818–829, 852 (`_settledFrameCount` → `completePulses`)
- **Scope:** in-diff
- **Problem:** `settleSpecs()['frames']` reports the exposure channel's delay. A frame actually settles only when three things have happened: the exposure pulse's *falling* edge has settled, the frame has arrived from the camera, and a later DAQ chunk drives a partial. So the real lag is at least the exposure delay plus the exposure duration plus readout. The TaskRunner `!` report will therefore understate the lag for long exposures (for example, 100 ms exposures at 50 ms updates).
- **Importance:** 2 — only the informational lag figure is affected, not the data.
- **Action:** fix
- **Solutions:**
  - **F3.1** Make the reason say "after each exposure pulse ends and its frame arrives" instead of folding that into a precise delay. Or add the commanded exposure time to the delay when it is known from `camCmd['params']`.

### F4. The `_ExposureEdges` docstring claims to use frameTimes()' edge rule, but frameTimes() defines off-edges differently

- **Where:** acq4/devices/Camera/Camera.py:865–871 vs 1048
- **Scope:** in-diff
- **Problem:** The docstring says the class uses "CameraTaskResult.frameTimes()' edge rule" and gives the off-edge as "less by more than 0.5". `frameTimes()` actually computes `offTimes` with `exd < 0.5`, which matches nearly every sample. The settlement logic is right to use a real falling edge (`< -0.5`), and `frameTimes()` only uses on-edges for frame times. But the comment states an equivalence that isn't true, and a later reader who trusts it could "fix" one rule to match the other.
- **Importance:** 2 — a false rationale comment next to subtle timing code.
- **Action:** fix
- **Solutions:**
  - **F4.1** Say the on-edge rule matches `frameTimes()`, and that the off-edge is a true falling edge used only to gate settlement (frame times depend only on on-edges).

### F5. Per-run partial state is not reset when a task is configured again

- **Where:** acq4/devices/Camera/Camera.py:629–632, 646–720, 798–800
- **Scope:** in-diff
- **Problem:** `DAQGenericTask.configure()` calls `self._resultAcc.reset()` so that a task object can be executed again. `CameraTask.configure()` does not reset `resultObj`, `_resultComplete` or `_exposureEdges`. If a task is re-executed, `partialResult()` and `getResult()` return the previous run's completed result, now paired with a stale DAQ result, and the edge scanner keeps the old offsets. The stale `resultObj` was already a problem before this change. Re-execution is not otherwise clean either (`bufferedChannels` keeps growing), and I found no caller that re-executes a task.
- **Importance:** 2 — mostly pre-existing, and I found nothing that exercises it.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Reset the three fields at the top of `CameraTask.configure()`, to match the DAQ accumulator.
