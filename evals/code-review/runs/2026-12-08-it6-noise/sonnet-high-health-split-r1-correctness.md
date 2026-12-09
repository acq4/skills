# Correctness review: acq4/devices/Camera/Camera.py

Range reviewed: `175c16bf4865ef90eb7ad8f97aedd5739e20091d..8fe76c61063b6a874f7cd31ecf585bdf91723002`, paths in scope: `acq4/devices/Camera/Camera.py`.
Lens: correctness (bugs, tests, performance). I could not run the camera tests: pytest-qt fails to import `PyQt5.QtCore` in this environment. The review is by reading and tracing.

What I traced and found sound:

- `_ExposureEdges` reproduces `frameTimes()`' on-edge rule exactly: int32 cast, `> 0.5`, index + 1, and sample 0 counted when `triggerProtocol` and the value is above 0.5. Chunk-boundary handling (the carried `_last`, and `base`) is right.
- A settled frame k takes its time from `onTimes[k]`, and `completePulses()` guarantees at least n on-edges exist in the settled prefix. Settled frame times are therefore equal to the final ones. Extrapolation applies only to frames beyond `len(onTimes)`, and those are never settled.
- The off-edge rule differs from `frameTimes()` (`< -0.5` here, `< 0.5` there). The `offTimes` and `txLen`/`expLen` values are never used for the times, so this does not matter.
- Lock order is consistent: `_partialLock`, then `result.lock` taken non-blocking in `_updatePartial`, and blocking only in `_finish` on the main thread. `partialResult` takes `_partialLock` non-blocking and never nests the accumulator lock in the opposite order. I found no deadlock.
- `partialResult` exits early on `_resultComplete`, both before and after taking the lock, so a late reader callback cannot touch a finished result.
- Partial frames come from `peekAtResult()`, and the final list is the future's own append-only list. The identity-prefix check is therefore satisfied in practice.
- Cost is small. Per partial it is one list copy of the arrived frames, plus an incremental edge scan over only the newly settled samples. `frames()` is a pointer copy, and the camera dock reads only the newest frame. At 100 fps for 10 s that is 1000 pointers every 50 ms, which is negligible.

## Findings

### F1. `getResult()` skips the camera restore and the future stop when the DAQ result raises

- **Where:** acq4/devices/Camera/Camera.py:764–791 (the `DAQGenericTask.getResult(self)` call at line 767; the restore block at lines 786–790)
- **Scope:** in-diff (the DAQ call is old, but this change makes it raise on purpose)
- **Problem:** The DAQ `getResult` is the first statement. It now deliberately raises `RuntimeError` when the final data disagrees with the published settled values, or when a chunk listener holds the result longer than 2 s. If it raises, the rest of `CameraTask.getResult` is skipped. That means `self._future.stop()` is not called, so the frame monitor keeps listening until its 10 s timeout. It also means the `dev.stop(block=True)` / `dev.start(block=False)` restore never runs and `_dev_needs_restart` is never cleared. A camera that `stop()` halted for a restart-requiring task (`stopCamera`) stays stopped, even though the user's live imaging was running before the task. Before this change the call could only raise on a hardware error. Now the new loud-failure path leaves the camera stopped.
- **Importance:** 3 — a rare loud-failure path leaves the camera in the wrong state, and nothing logs this.
- **Action:** fix
- **Solutions:**
  - **F1.1** Wrap the DAQ-result and frame collection in `try/finally` (or catch, restore, re-raise) so the stop/restart block always runs.
  - **F1.2** Call `DAQGenericTask.getResult` after the camera restore, and keep its exception for the end.

### F2. A frame's declared settle delay omits the time the frame takes to arrive

- **Where:** acq4/devices/Camera/Camera.py:818–829 (`settleSpecs`); the frame source is `FrameAcquisitionFuture._monitorAcquisition` (about line 1330, `sleep(0.1)` when its queue is empty)
- **Scope:** in-diff
- **Problem:** `settleSpecs()['frames']` is `SettleSpec(0.0, "camera timestamps")` in Normal mode, and exactly the exposure channel's delay in precise mode. A frame is only published once it is in `future._frames`. The monitor thread polls its queue every 0.1 s when idle, and the camera's own readout and transfer add more. Real frame lag can therefore reach 0.1 s or more, and it does not depend on the DAQ chunk size. The TaskRunner `!` report ("expected lag") and any consumer that sizes a display window from `SettleSpec.delay` are told frames update with zero or only exposure lag. They actually trail by the poll interval plus readout. The tests assert the 0.0 and exposure-delay values, so they encode the same assumption.
- **Importance:** 2 — it only misstates an advisory number; the data is still correct.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Add a documented camera latency allowance to the delay, for example the monitor poll interval, and say so in the reason string.
  - **F2.2** Keep the delay as is and word the reason string as "excluding camera delivery latency".

### F3. Frames that do not extend the partial give a new object instead of the loud failure the design promises

- **Where:** acq4/devices/Camera/Camera.py:776–782; test acq4/devices/Camera/tests/test_camera_partial_results.py `test_final_frames_that_do_not_extend_the_partial_give_a_new_object`
- **Scope:** in-diff
- **Problem:** For DAQ results, a disagreement between the settled and final data makes `getResult()` log and raise instead of returning a different object. For the camera, the same kind of disagreement (settled frames are not a prefix of the final frames) only logs a warning and returns a brand-new `CameraTaskResult`. A docked consumer that already drew a "settled" frame keeps a result that never completes (`isComplete()` stays False), and the stored result differs from what was shown. This breaks the "settled means final" guarantee in a path where it is supposed to be enforced, and it contradicts the PR's stated loud-failure behaviour. In practice it cannot happen today, because the future's frame list is append-only and compared by identity, so it is a defensive branch.
- **Importance:** 2 — unreachable today, but the branch is inconsistent with the stated contract.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Raise `RuntimeError` after logging, like the DAQ accumulator.
  - **F3.2** Keep the fallback and document in the docstring that camera results can be replaced, so the `getResult()` contract is stated honestly.

### F4. No test covers the thread interleavings and the failure path that the design depends on

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py (absent); the code is Camera.py:764–816
- **Scope:** in-diff
- **Problem:** The tests are thorough on edge detection, chunk boundaries, legacy equivalence and the busy-lock skip. Nothing exercises (a) `partialResult()` running on another thread while `getResult()` is between collecting frames and setting `_resultComplete`, (b) `DAQGenericTask.getResult` raising (F1), or (c) the restart branch of `getResult` (`_dev_needs_restart` with `_dev_was_running`) together with a partial. `FakeCameraDev` records `calls` but no test asserts on them. F1 would have been caught by (b) or (c).
- **Importance:** 2 — the interleaving is guarded by the lock and reads as correct, but the one gap that matters (F1) has no test.
- **Action:** fix
- **Solutions:**
  - **F4.1** Add a test where the fake DAQ's `getResult` raises, asserting `future.is_done` and that the device restore calls still happen.
  - **F4.2** Add a test that runs `partialResult()` in a thread while `getResult()` runs, using the fake future, and asserts that the final object is the same one and is complete.
