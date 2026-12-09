# Bugs review: acq4/devices/Camera/Camera.py

Change: `mini-rig` 175c16bf4865ef90eb7ad8f97aedd5739e20091d .. `claude/partial-task-results` 8fe76c61063b6a874f7cd31ecf585bdf91723002, limited to `acq4/devices/Camera/Camera.py`.

What I checked and found sound:

- **Frame settling matches `frameTimes()`.** `_ExposureEdges` finds on-edges at the same sample indices and with the same int32 / >0.5 rule as `frameTimes()`, including the `triggerProtocol` sample-0 case. The scan carries correctly across chunk boundaries. `completePulses()` never decreases, and the frame count only ever grows. A settled frame k always gets `onTimes[k]` from settled samples. The zero-filled unsettled tail of the DAQ array cannot add an earlier on-edge, so published frame times equal the final ones.
- **`_preciseTimingApplies()` matches the precise branch of `frameTimes()`.** Both read `camCmd`, and `'exposure' in bufferedChannels` is true exactly when the DAQ result has an exposure column.
- **Locking.** Order is `_partialLock` → accumulator `_lock` in `partialResult()`. `getResult()` only takes `_partialLock` after `DAQGenericTask.getResult()` has released the accumulator lock, so the two cannot deadlock. `_updatePartial` uses `tryLock`, so the reader thread never waits on a consumer. Reading `asarray()` before `settlement()` is safe while another board's reader is filling the row, because data is written before the settled count goes up.
- **The final list extends the partial list.** `FrameAcquisitionFuture._frames` only grows (monitor thread, `_resolveOnStop`). So with the real future, the partial frames are always a prefix of `wait()`'s list.

### F1. If the final frames don't extend the partial, `getResult()` swaps in a new object with only a warning

- **Where:** acq4/devices/Camera/Camera.py:774–785
- **Scope:** in-diff
- **Problem:** The PR says: on a mismatch, `getResult()` "logs and raises instead of returning a different object". It also says "the partial result *is* the final result". `ResultAccumulator._finish` follows this by calling `_fail`. `CameraTask.getResult()` does not: it logs a warning, builds a fresh `CameraTaskResult` and returns that. The object already given to partial handlers and docks is left as it was: `isComplete()` stays False forever and `settlement()['frames']` stops moving. A programmatic consumer that kept the live object, as the API invites, waits forever or reads stale frames, and only a warning-level log line explains why. The real `FrameAcquisitionFuture` cannot trigger this branch; only the fakes do (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`). So in production this is a silent stand-in for an "impossible" state rather than an alarm. Raising would cost the camera data for that run, because Manager sets the result to None. That trade-off is a choice for the author.
- **Importance:** 2 — contradicts the stated loud-failure contract, but only on a path the production future cannot reach.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Do what `ResultAccumulator` does: log at error level and raise `RuntimeError`, and update the test to expect that.
  - **F1.2** If keeping the camera data matters more, keep the fallback but log at error level, record it in `Task.partialResultErrors`, and correct the PR text and the `getResult()` docstring, which says it returns "the object partialResult() returned".

### F2. A loud failure in the DAQ part of `getResult()` skips the camera's restore

- **Where:** acq4/devices/Camera/Camera.py:767, 786–791 (with acq4/devices/Camera/Camera.py:742–757)
- **Scope:** in-diff
- **Problem:** `CameraTask.getResult()` calls `DAQGenericTask.getResult()` first. That call now raises `RuntimeError` on purpose in new cases: settled values, layout or dtype disagree, or the 2 s finish-lock timeout. Nothing in `CameraTask.getResult()` catches it, so a raise skips everything after it:
  - `self._future.stop()`: the frame future is left to time out after 10 s if `stop()` already stopped the camera.
  - The restore block: a camera that was running and needed a restart stays stopped (`stop()` called `dev.stopCamera()`), so the user's live view stays dead. A camera the task started is never stopped.
  - Completing the partial object: `_resultComplete` stays False, so the partial `CameraTaskResult` is never completed.

  Manager catches the exception and sets the camera result to None, so the failure is logged. The hardware is still left in the wrong state. The unguarded structure was already there, but this change adds raise paths that exist precisely to fire.
- **Importance:** 2 — rare, since it needs one of the new failure conditions, but when it fires it leaves the camera stopped or running against the user's setup.
- **Action:** fix
- **Solutions:**
  - **F2.1** Put the DAQ result, frame collection and completion in a `try:` and the existing `_dev_needs_restart` / `_dev_was_running` restore (and `self._future.stop()`) in its `finally:`, so the camera is put back even when the DAQ result raises.
