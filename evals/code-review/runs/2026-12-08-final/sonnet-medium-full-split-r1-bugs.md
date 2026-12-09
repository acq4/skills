# Bugs lens review: acq4/devices/Camera/Camera.py (mini-rig@175c16b..claude/partial-task-results@8fe76c6)

I traced `partialResult`/`getResult`/`_settledFrameCount`/`_ExposureEdges`/`CameraTaskResult` against `frameTimes()`, the frame future and the settlement mixin. The settled-frame logic is consistent with the final computation. Edge indices, the startsHigh case, and frame/pulse pairing all match `_computeFrameTimes`. The locking is sound: `partialResult` only try-locks, and `getResult` takes the blocking lock only around object finalisation. Only minor issues survived.

### F1. Fixed-frame-count acquisitions publish partial frames although the settle spec says they will not

- **Where:** acq4/devices/Camera/Camera.py:809-813, 818-819 (and `FrameAcquisitionFuture.peekAtResult`, ~1368)
- **Scope:** in-diff
- **Problem:** `settleSpecs()` reports `frames` as `SettleSpec(math.inf, "fixed frame count: frames arrive when acquisition ends")`. The comment in `partialResult` says the same. The real `FrameAcquisitionFuture.peekAtResult()` exists for every acquisition and returns `_frames[:]`, which fills up during a fixed-count run. The `getattr(..., None)` guard therefore only skips fixed-count in the test fake. On hardware, fixed-count tasks will publish frames mid-run. The `!` report in TaskRunner will then wrongly say the camera will not update during the run. Published frames are still final, so no data is wrong.
- **Importance:** 2 — the report is misleading and the claim is untested against the real future, but the data is correct.
- **Action:** fix
- **Solutions:**
  - **F1.1** Branch on `self.fixedFrameCount is not None` in `partialResult` (use `[]`) instead of on the future's attributes, so behaviour matches `settleSpecs()`.
  - **F1.2** Or drop the inf spec and report fixed-count frames like the others.

### F2. Partial frame-time computation hits empty-slice means on the first precise partial

- **Where:** acq4/devices/Camera/Camera.py:1026-1036 (`_computeFrameTimes`), reached from partials via `asMetaArray()`/`frameTimes()`
- **Scope:** in-diff (the arithmetic is pre-existing; the new partial path makes it routine)
- **Problem:** `completePulses()` is typically 1 on the first precise-timing partial, so `onTimes` has one entry. Then `expLen = (offTimes[1:len(onTimes)] - ...).mean()` is a mean of an empty slice. `framePeriod` is a 0/0 numpy float when `len(times) == 1`. Both give RuntimeWarnings (nan), not exceptions. With warnings-as-errors, a dock or consumer calling `asMetaArray()` mid-run would raise. Otherwise it is log noise on the polled path. `txLen` and `expLen` are also never used.
- **Importance:** 2 — warning noise or a rare exception, with no wrong output.
- **Action:** fix
- **Solutions:**
  - **F2.1** Delete the unused `txLen`/`expLen` computation.
  - **F2.2** Or guard the means with length checks.

### F3. `_updatePartial` silently skips an update when the lock is contended, and the settled count lags

- **Where:** acq4/devices/Camera/Camera.py:~935-948
- **Scope:** in-diff
- **Problem:** If a consumer holds `result.lock` (for example during `asMetaArray`/`frameTimes` on a large frame list), `tryLock` fails and the update is dropped. The result is still returned from `partialResult` with the old settled count. The next chunk catches up, so the final result is unaffected. During the last chunks of a run before `getResult`, frames can show up only in the final object. This is the intended throttling, but nothing records it, and the "every partial reaches every dock" statement does not hold for the camera.
- **Importance:** 1 — self-healing and intended, but undocumented.
- **Action:** ignore
- **Solutions:**
  - **F3.1** Note it in the docstring or in `partialResultErrors`.
