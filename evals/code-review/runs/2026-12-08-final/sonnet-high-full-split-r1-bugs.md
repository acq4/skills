# Bugs lens review: acq4/devices/Camera/Camera.py

Range: mini-rig@175c16bf4865ef90eb7ad8f97aedd5739e20091d .. claude/partial-task-results@8fe76c61063b6a874f7cd31ecf585bdf91723002

Method: read the diff and the surrounding code (CameraTask, CameraTaskResult, FrameAcquisitionFuture, DAQGenericTask, ResultAccumulator, Manager.emitPartialResults, Camera taskGUI). I checked `_ExposureEdges` against the brute-force edge rule used in `frameTimes()` on 2000 random exposure traces, random chunk boundaries, both `startsHigh` values. Pulse counts and on-edge lists matched every time. I could not run the repo's pytest suite (pytest-qt could not import PyQt5.QtCore in this environment). Lock ordering was traced: `_partialLock` -> `ResultAccumulator._lock` in `partialResult`, never nested the other way, and `_updatePartial` only try-locks the result lock, so I found no deadlock.

### F1. A raise from the DAQ half of getResult() leaves the camera future running and the camera never restored

- **Where:** acq4/devices/Camera/Camera.py:765–791
- **Scope:** in-diff
- **Problem:** `getResult()` first calls `DAQGenericTask.getResult(self)`. This change adds new ways for that call to raise: `ResultAccumulator._fail` raises RuntimeError when settled values, layout or dtype disagree, or when a chunk listener holds the result lock for more than 2 s. When it raises, `getResult()` exits before `self._future.stop()`, before the frames are collected, and before the `_dev_needs_restart` / `_dev_was_running` block. The camera was stopped in `stop()` when `_dev_needs_restart and _dev_was_running`, so it stays stopped with the user's previous acquisition not resumed. For a camera that was not running, `dev.stop(block=True)` is never called, so the camera keeps running. The `acquireFrames` future (a thread connected to `sigNewFrame`) is never stopped either, and it keeps collecting frames until its timeout. A retry of `getResult()` calls `DAQGenericTask.getResult` again, and for the same loud failure it raises again (`_complete` is only set on success). The state change is "camera left half-restored" after a failure the change deliberately makes loud.
- **Importance:** 3 — failure is rare, but it leaves the shared camera device stopped or running and leaks a frame-collecting thread
- **Action:** fix
- **Solutions:**
  - **F1.1** Wrap the DAQ call so the future stop and the camera restore block run in a `finally`, then re-raise. Alternatively, collect the camera frames first and call `DAQGenericTask.getResult` last, so a DAQ failure cannot skip the camera cleanup.

### F2. When final frames do not extend the partial result, getResult() silently hands back a different object

- **Where:** acq4/devices/Camera/Camera.py:775–782
- **Scope:** in-diff
- **Problem:** If `_isPrefixOf(frames)` fails, a warning is logged and a new `CameraTaskResult` is returned. The stated contract is that the partial result is the final result and that a mismatch raises. Consumers that kept the partial object (TaskRunner dock, analysis modules) now hold an object that never becomes complete, while the final one is a different object. This contradicts the "loud failure" design and the DAQ side, which raises. It is probably unreachable today, because both lists come from the same `FrameAcquisitionFuture._frames` and the stop path only appends. It is therefore a latent defect, not a live one.
- **Importance:** 2 — unreachable with the current future implementation, and inconsistent with the stated contract
- **Action:** log_friction
- **Solutions:**
  - **F2.1** Raise (after logging) as the DAQ side does, or document the fallback as intentional in the contract.

### F3. `_ExposureEdges` docstring claims to follow `frameTimes()`' off-edge rule, but the rules differ

- **Where:** acq4/devices/Camera/Camera.py:865–872, and the unchanged off-edge code in `_computeFrameTimes` (about line 1060)
- **Scope:** in-diff, outside-diff for the existing rule
- **Problem:** `frameTimes()` collects off times with `exd < 0.5`, which matches nearly every sample. `_ExposureEdges` uses `exd < -0.5`, a true falling edge. This does not make frame times wrong, because the off times in `frameTimes()` only feed the unused `txLen`/`expLen` averages and the pulse counting here needs only real falling edges. The docstring is wrong where it says the rule is the same, and the old `< 0.5` is probably a pre-existing typo.
- **Importance:** 1 — documentation accuracy only
- **Action:** ignore
- **Solutions:**
  - **F3.1** Reword the docstring to say only on-edges are shared with `frameTimes()`.
