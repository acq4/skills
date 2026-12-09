# Architecture review: acq4/devices/Camera/Camera.py (175c16b..8fe76c6)

### F1. Exposure-edge rule lives in two places that already disagree

- **Where:** acq4/devices/Camera/Camera.py:866-905 (`_ExposureEdges`), acq4/devices/Camera/Camera.py:1030-1060 (`CameraTaskResult._computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** The settle logic (`_settledFrameCount`) must decide which frames have final times, which depends on exactly how `frameTimes()` finds exposure pulses. The change reimplements the edge detection in a separate class instead of sharing it with `_computeFrameTimes`. The docstring says it "uses frameTimes()' edge rule", but the two differ. `frameTimes()` finds off-edges with `exd < 0.5`, which also matches flat samples. `_ExposureEdges` uses `exd < -0.5`. So `completePulses()` can disagree with the pulses `frameTimes()` ends up using. Frames could be called settled that the final computation later times differently, or the reverse. The "settled means final" guarantee for frames then depends on two copies staying in sync. Anyone changing exposure timing must edit both and keep them equivalent, and nothing enforces it.
- **Importance:** 4 — the settle contract depends on two hand-synced copies of one rule, and they already differ
- **Action:** fix
- **Solutions:**
  - **F1.1** Move edge detection into one helper used by both `_ExposureEdges` and `_computeFrameTimes`, and have `frameTimes()` consume that helper's on/off edge lists.
  - **F1.2** If the `< 0.5` off-edge behaviour in `frameTimes()` is a latent bug, fix it there and add a test that runs both paths on the same exposure trace. Otherwise document the intended difference.

### F2. CameraTask embeds a result-completion state machine and lock protocol that belongs with the result

- **Where:** acq4/devices/Camera/Camera.py:626-632, 765-792, 793-815 (`CameraTask.getResult`, `partialResult`, `_partialLock`, `_resultComplete`); acq4/devices/Camera/Camera.py:932-962 (`CameraTaskResult._updatePartial`, `_finish`, `_isPrefixOf`)
- **Scope:** in-diff
- **Problem:** Synchronisation is split across two locks, `CameraTask._partialLock` and `CameraTaskResult.lock`. Completion state is also split across two flags, `_resultComplete` on the task and `_setComplete` on the result. `_updatePartial` silently skips work when `lock.tryLock()` fails, and `partialResult` skips when `_partialLock` is busy, so partial updates are dropped under contention. The task reaches into the result's private methods (`_isPrefixOf`, `_finish`, `_updatePartial`, `_exposureEdges` state held on the task). Changing the locking, or what "complete" means, now requires reasoning about both classes and the DAQ reader thread. `_exposureEdges` is incremental state tied to the result's settled prefix but is held on the task.
- **Importance:** 3 — works, but couples the task and result and adds non-trivial locking machinery to a class that had none
- **Action:** log_friction
- **Solutions:**
  - **F2.1** Make `CameraTaskResult` own its completion and settle state (including the `_ExposureEdges` instance) and expose one public `advance(frames, daqResult)` / `finish(frames, daqResult)` pair. The task would hold a single lock and no flag duplicating `isComplete()`.
  - **F2.2** Use `self.resultObj.isComplete()` in place of `_resultComplete` to remove the duplicate state.

### F3. Camera task now depends on the DAQ task's private chunk/reader-thread model and a duck-typed future API

- **Where:** acq4/devices/Camera/Camera.py:793-815 (`partialResult`), 810 (`getattr(self._future, "peekAtResult", None)`)
- **Scope:** in-diff
- **Problem:** `partialResult()` is only ever called from DAQ reader threads, so camera frames are delivered only when buffered DAQ channels exist. That is an implicit coupling between the camera and the DAQ reader, documented only in a docstring. The camera's acquisition future is probed with `getattr(..., "peekAtResult")` and falls back to `[]` on a miss, so a camera backend that lacks the method fails quietly with no partial frames and no error. The interface between the camera task and its frame source is not declared, and the fixed-count case relies on a missing attribute as its signal.
- **Importance:** 2 — a minor interface looseness; `settleSpecs` does report `math.inf` for the fixed-count case
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Give the frame-acquisition future an explicit `peekAtResult()` that returns `[]` for fixed-count acquisitions, and drop the `getattr` probe.
