# Correctness review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

I traced the whole settlement path: frame-to-pulse settlement against `frameTimes()`, the startsHigh rule, off-edge counting across chunk boundaries, monotonicity of the settled count, the identity prefix check, and the lock ordering between `partialResult()` (reader thread, `_partialLock` non-blocking, then `ResultAccumulator._lock`) and `getResult()` (DAQ `_finishLock`/`_lock` first, then `_partialLock`, then `result.lock`). I found no case where a published settled frame or frame time differs from the stored one, and no deadlock. Settled frame i always gets `onTimes[i]`, which is fixed once its rising edge is settled. Edges in the zero-filled or half-written unsettled tail can only land at indices >= n. The findings below are smaller. I could not run the camera tests here because pytest-qt fails at configure with `module 'PyQt5' has no attribute 'QtCore'`. That is an environment problem, not part of the change.

### F1. A failure in the DAQ result skips stopping and restoring the camera

- **Where:** acq4/devices/Camera/Camera.py:764–791
- **Scope:** in-diff
- **Problem:** `getResult()` calls `DAQGenericTask.getResult(self)` first. This change makes that call raise on purpose (`ResultAccumulator._fail`) when settled values, layout or dtype disagree, or when a chunk listener holds the result for more than 2 s. When it raises, everything after it is skipped, including the block that stops the camera (if the task started it) or restarts it (if `stop()` called `stopCamera()`). The camera is left streaming after the task, or left stopped when it was running before. Manager logs the error and stores `None`, so nothing else restores the camera state. `storeResult()` then calls `getResult()` again and retries the DAQ completion. Before this change only a DAQ `getData` error reached this path. The change adds several deliberate raise paths, and no test covers the camera side of any of them. The frame future does not leak: `stop()` already set `stopWhen`.
- **Importance:** 2 — the trigger is a "should never happen" invariant, but when it fires the camera hardware is left in the wrong state.
- **Action:** fix
- **Solutions:**
  - **F1.1** Wrap the result assembly in `try/finally` so the camera stop/restart block always runs, and add a test where the DAQ result raises.

### F2. The `_ExposureEdges` docstring claims an edge rule that `frameTimes()` does not use

- **Where:** acq4/devices/Camera/Camera.py:865–870 (compare with 1036–1040)
- **Scope:** in-diff
- **Problem:** The docstring says the class uses `frameTimes()`'s edge rule, with an off-edge being a value "less by more than 0.5". `frameTimes()` actually computes `offTimes` with `exd < 0.5`, which matches every sample that is not rising. Only the on-edge rule and the startsHigh rule match. The off-edge rule here is the class's own (and the right one), and it only decides when a pulse is complete. A reader who trusts the comment could "align" the two and break settlement, or assume `frameTimes()`'s `offTimes` is correct.
- **Importance:** 2 — an unsound rationale in a comment on code where partial and final results must agree exactly.
- **Action:** fix
- **Solutions:**
  - **F2.1** Say that the on-edge and startsHigh rules match `frameTimes()` (which is what makes the times final), and that the off-edge rule only marks pulse completion.

### F3. When the final frames do not extend the partial ones, the camera returns a different object

- **Where:** acq4/devices/Camera/Camera.py:775–785
- **Scope:** in-diff
- **Problem:** The stated intent says that when final data disagrees with what was published, `getResult()` "logs and raises instead of returning a different object". The camera instead logs a warning and returns a new `CameraTaskResult`. The partial object that docks and analysis modules were given never becomes `isComplete()`. The test `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` shows this is deliberate. It is still a different contract from the DAQ devices' contract, which consumers are told to rely on ("the partial result *is* the final result"). In practice the path is unreachable with `FrameAcquisitionFuture`, whose frame list only grows, so the cost is consistency rather than a live bug.
- **Importance:** 2 — the contract differs from the DAQ devices' for the same situation.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Raise (log error plus `RuntimeError`) like `ResultAccumulator._fail`, and update the test.
  - **F3.2** Keep the fallback, but state the camera exception in the PR description and the `CameraTask.getResult` docstring.

### F4. The frames settle spec and the `partialResult` docstring misstate when camera partials happen

- **Where:** acq4/devices/Camera/Camera.py:794–798, 818–829
- **Scope:** in-diff
- **Problem:** The `partialResult()` docstring says there are no partials "unless the task records buffered DAQ channels". In fact any DAQ device's reader thread in the task drives them: `test_no_daq_channels_settles_every_arrived_frame` exercises a camera with no channels of its own. The reverse case goes wrong. In a camera-only task (no DAQ device at all) with `updateInterval` set, `settleSpecs()` reports `frames` as `SettleSpec(0.0, "camera timestamps")`, an updating component, but no partial ever arrives. `partialUpdateReport` therefore keeps the `!` warning hidden, and the user sees no live image and no explanation. In the precise-timing case, the declared delay (`exposure.delay`) also leaves out the exposure-pulse width and frame transfer that a frame waits for, so the reported "expected lag" is too low.
- **Importance:** 2 — the live-update report shows misleading information in a plausible imaging-only setup. The data itself is not affected.
- **Action:** fix
- **Solutions:**
  - **F4.1** Correct the docstring, and report `frames` as not updating (`math.inf`, "no buffered DAQ channels in this task") when no task in the parent task has buffered DAQ channels.
