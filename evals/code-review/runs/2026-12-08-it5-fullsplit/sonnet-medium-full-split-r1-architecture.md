Architecture review of acq4/devices/Camera/Camera.py (base 175c16b..head 8fe76c6), architecture lens.

### F1. The "when is a frame's time final" rule is encoded twice: once in `_ExposureEdges`/`_preciseTimingApplies`, once in `CameraTaskResult._computeFrameTimes`

- **Where:** acq4/devices/Camera/Camera.py:831-851 (`_preciseTimingApplies`, `_settledFrameCount`), :865-905 (`_ExposureEdges`), :1010-1090 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `CameraTask` re-implements the edge rule and the precise-timing condition (`triggerMode != Normal or triggerProtocol`, with `exposure` buffered) that `CameraTaskResult` uses to compute frame times. `_ExposureEdges` is a copy of the edge detection in `_computeFrameTimes`, including the `startsHigh` special case. The task now has to know the result's internal timing algorithm, and the two copies must change together. The docstrings admit the coupling ("CameraTaskResult.frameTimes()' edge rule"). The "Normal and no triggerProtocol" test inside `_computeFrameTimes` is also still written separately from `_preciseTimingApplies`. If the timing algorithm changes, for example to use more than on-edges, frames could be published as settled before their times are final. That would break the "settled means final" guarantee, and only the equality checks at `getResult()` would catch it.
- **Importance:** 4 — the settled-means-final guarantee rests on two copies of an algorithm staying in step.
- **Action:** fix
- **Solutions:**
  - **F1.1** Have `_computeFrameTimes` use `_ExposureEdges` (or a shared edge-detection function and a `usesExposureTiming` predicate) so that the settled count and the final times come from one implementation.
  - **F1.2** Put "how many frames have final times given N settled exposure samples" on `CameraTaskResult`, which owns the timing logic, and have the task call it.

### F2. Result state is protected by two locks with a try-lock protocol, so progress depends on lock contention

- **Where:** acq4/devices/Camera/Camera.py:629-632, :793-815 (`partialResult`), :935-947 (`_updatePartial`), :778-787 (`getResult`)
- **Scope:** in-diff
- **Problem:** `CameraTask._partialLock` guards the task's partial-result state, and `CameraTaskResult.lock` guards the result. `partialResult` takes the first non-blocking and `_updatePartial` takes the second with `tryLock`. Either silently skips the update if a reader (`frameTimes`, `asArray`) holds the lock. Frames that have arrived are then not published for that chunk, and the settled count lags for no reason a consumer can see. The reader thread must never block, but the result of that rule is a lossy side channel. Which lock protects which field is also unclear: `_frames` is read without the lock in `frames()` and `info()`, while `_updatePartial` replaces it under the lock. `getResult()` then takes `_partialLock` and `result.lock` in a nested order that `partialResult` avoids by trylocking, so the ordering is an unwritten rule. Anyone adding a method that touches the result must know it.
- **Importance:** 3 — works by convention, and a future change to lock ordering or readers is easy to get wrong.
- **Action:** log_friction
- **Solutions:**
  - **F2.1** Publish immutable snapshots (frames tuple plus settled count) by atomic reference swap, so the reader thread never needs a lock and readers see a consistent pair.
  - **F2.2** Document the lock order and which fields each lock guards in one place.

### F3. `CameraTask` reaches into the frame-acquisition future's internals and mutates caches across the class boundary

- **Where:** acq4/devices/Camera/Camera.py:808-812 (`getattr(self._future, "peekAtResult", None)`), :841-851, :922-928 (`_clearCaches`), :951-957 (`_finish`)
- **Scope:** in-diff
- **Problem:** The task probes the future for an optional method with `getattr` and treats a missing method as "frames arrive only at the end". That fixed-count behaviour is already declared separately in `settleSpecs` through `fixedFrameCount`, so it is encoded in two places and is discovered by duck typing. The task also reads `daqResult.asarray()` and `settlement()` and keeps `_exposureEdges` scan state on itself, so progress state for one result lives on the task. If `_updatePartial` skips (F2), `_exposureEdges` has already advanced, and the next call recovers only because the settled count is recomputed from state kept elsewhere. That is more machinery than the change needs.
- **Importance:** 2 — works today, but it is another implicit contract between the task, the future and the result.
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Give the acquisition future a declared `peekAtResult()` (empty for fixed-count) and drop the `getattr` and the `fixedFrameCount` special case.
  - **F3.2** Keep `_exposureEdges` on `CameraTaskResult` with the other settlement state.

### F4. `getResult()` mixes completion, hardware restart and result reconciliation

- **Where:** acq4/devices/Camera/Camera.py:765-791
- **Scope:** in-diff
- **Problem:** `getResult()` now waits for frames, checks the partial result is a prefix of the final frames, falls back to creating a new object, and also stops and restarts the camera. The fallback quietly breaks the contract that "the partial result is the final result", with only a warning. The method now carries four responsibilities and is harder to change safely, particularly for people working on camera restart behaviour.
- **Importance:** 2 — modest; extracting a helper would be enough.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Move prefix-check and finish into a `CameraTaskResult` method, e.g. `_completeWith(frames, daqResult)` returning the result to use, leaving `getResult()` to sequence the I/O.
