Lens: code-health. Scope: acq4/devices/Camera/Camera.py, 175c16bf..8fe76c61.

Purpose: let a camera task publish the same CameraTaskResult object while running, with frames counted as settled only once the DAQ exposure data that fixes their times has settled. The requirement that forces the most complexity: with precise timing (triggered camera, exposure channel recorded), a frame's time depends on exposure pulses that may not have been recorded yet. That forces incremental edge detection, a second implementation of the pulse rule, and a settlement count that must always agree with what frameTimes() later computes.

### F1. The exposure-pulse rule now exists twice, and the two copies already differ

- **Where:** Camera.py `_ExposureEdges.update` / `completePulses` (about 865-905) versus `CameraTaskResult._computeFrameTimes` (about 1013-1060)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements the edge detection in `_computeFrameTimes` (the on-edge rule, the `startsHigh` first-sample rule) so partials can count complete pulses incrementally. Its docstring says it uses frameTimes()' rule, but the off-edge rule is not the same. `_ExposureEdges` uses `exd < -0.5`; `_computeFrameTimes` still uses `exd < 0.5` for `offTimes`, which also matches every flat sample. The "off-edge" logic in the incremental copy is therefore a different definition from the final computation. Nothing ties the two together except a docstring and tests, so the next change to either one can make "settled" frames differ from the final times. That is the exact failure the PR claims to make loud. The on-edge handling at chunk boundaries (`_last`, `base`) is also subtle enough to need its own review each time it is touched.
- **Importance:** 4 — a silent-divergence hazard in the one place the feature's correctness depends on, and one divergence is already there.
- **Action:** fix
- **Solutions:**
  - **F1.1** Make `_computeFrameTimes` use `_ExposureEdges` over the whole row (one pass), so there is one implementation of the edge rule and the partial path is the final path, as the PR describes for the DAQ stages.
  - **F1.2** Keep both, but add a test that runs both over the same randomised exposure rows and chunkings and asserts that they agree on on-edge indices and the complete pulse count. Also decide whether `exd < 0.5` is intended, and either fix it or comment why.

### F2. "Does precise timing apply" is decided in two places

- **Where:** `CameraTask._preciseTimingApplies` (about 820) versus the branch in `CameraTaskResult._computeFrameTimes` (`triggerMode == "Normal" and not triggerProtocol`, then `elif len(onTimes) > 0`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` re-derives, from `camCmd`, a decision that `_computeFrameTimes` makes with its own copy of the condition. The second copy also has an extra `len(onTimes) > 0` clause. `settleSpecs`, `_settledFrameCount` and the final frame-times computation can therefore disagree, for example when a triggered task records an exposure channel that never pulses. The docstring ("True if frameTimes() will take frame times from the exposure channel") states a promise that nothing enforces.
- **Importance:** 3 — a smaller version of F1; the two will drift as camera trigger modes are added.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` call `self._task._preciseTimingApplies()` for the mode check, so the condition is written once.

### F3. Partial-result state is split across the task and the result, behind two locks

- **Where:** `CameraTask.partialResult`, `_partialLock`, `_exposureEdges`, `_resultComplete`, `resultObj`; `CameraTaskResult._updatePartial` (`lock.tryLock()`), `_finish`
- **Scope:** in-diff
- **Problem:** The task owns the incremental state (`_exposureEdges`, `_resultComplete`, `resultObj`) while the result owns the settled frames and settlement. A reader needs two non-blocking-lock protocols and a flag to know which object is current. `_updatePartial` silently returns when `result.lock` is held (a consumer inside `asMetaArray`, say), and `partialResult` silently returns the stale object when `_partialLock` is busy. Both are deliberate, to avoid stalling the reader thread, but a skipped update is invisible: no counter, no log. A reader debugging "why did my partial not advance" has nothing to go on. `getResult` also branches three ways (fresh, extend the partial, partial not a prefix so build a new object).
- **Importance:** 3 — works, but is hard to reason about and to debug; it will be the first place a future maintainer gets lost.
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Move `_exposureEdges` and the settled-frame-count logic into `CameraTaskResult` (or a small helper it owns), so the task only forwards DAQ result and arrived frames.
  - **F3.2** Count skipped updates (for example `self._skippedUpdates`) and surface them in the same place as `partialResultErrors`.

### F4. getResult's "not a prefix" fallback returns a different object, contrary to the stated policy

- **Where:** `CameraTask.getResult`, about 775-785
- **Scope:** in-diff
- **Problem:** The PR says an inconsistent partial makes `getResult()` log and raise rather than return a different object. For cameras it logs a warning and builds a new `CameraTaskResult`, so any consumer holding the partial now holds an orphan that is never completed (`isComplete()` stays False). The camera path is a quiet exception to the rule the rest of the feature follows, and the reason is not written down.
- **Importance:** 3 — an inconsistent contract. A maintainer must learn that cameras behave differently.
- **Action:** ask_human
- **Solutions:**
  - **F4.1** Raise, matching the DAQ behaviour.
  - **F4.2** Keep the fallback, but add a comment saying why a camera, unlike a DAQ channel, can't raise (for example frames were dropped by the camera thread), and mark the old partial as failed.

### F5. Reads of a result's state are inconsistent about the lock

- **Where:** `CameraTaskResult.info()` reads `self._frames` and `self._frameTimesPrecise` without `self.lock`; `asArray`'s indentation fix puts the return inside the lock; `frameTimes()` locks while `_updatePartial` clears caches under a try-lock
- **Scope:** in-diff
- **Problem:** `info()["preciseTiming"]` reports a cache flag that is only set after `frameTimes()` has run, so it can be False while the partial holds precise times, and it can go stale after `_clearCaches`. `validFrames` and the first-frame info are read unlocked and could come from different frame lists during a concurrent `_updatePartial` (the list is replaced wholesale, so this is benign today, but only because of that one detail). The `asArray` change is a correct fix, but it is a behaviour change inside a feature commit.
- **Importance:** 2 — minor, and easy to tidy with a local snapshot under the lock.
- **Action:** fix
- **Solutions:**
  - **F5.1** Take the lock in `info()`, and compute frame times first so `preciseTiming` is accurate.

### F6. Camera.py keeps growing

- **Where:** whole file (about 1400 lines, now holding the camera device, `CameraTask`, `_ExposureEdges`, `CameraTaskResult`, the frame thread and the acquisition future)
- **Scope:** outside-diff
- **Problem:** Another 150 lines of timing-specific logic went into a file that already mixes device, task and result concerns. `_ExposureEdges` and `CameraTaskResult` do not need the device and could live beside the tests that already exercise them (`tests/camera_fakes.py`, `test_camera_partial_results.py`).
- **Importance:** 2 — ordinary friction, not a reason to block this change.
- **Action:** log_friction
- **Solutions:**
  - **F6.1** Move `CameraTaskResult` and `_ExposureEdges` into `acq4/devices/Camera/task_result.py` in a separate refactor commit.

### F7. The duck-typed `peekAtResult` check hides a contract

- **Where:** `CameraTask.partialResult`, `peek = getattr(self._future, "peekAtResult", None)`; `tests/camera_fakes.py` has a future class with no `peekAtResult` to match
- **Scope:** in-diff
- **Problem:** The real frame future always has `peekAtResult` (Camera.py about 1368, MockCamera uses it too), but the fixed-count future does not. The code probes with `getattr` and a comment, and the test fakes reproduce that shape. The rule "fixed-count acquisitions deliver frames only at the end" is written down twice (the comment here and the `SettleSpec` in `settleSpecs`), and the branch on `self.fixedFrameCount` in `settleSpecs` differs from the branch on the future's attributes in `partialResult`.
- **Importance:** 2 — small; either add `peekAtResult` to the fixed-count future that returns `[]`, or branch on `fixedFrameCount` in both places.
- **Action:** fix
- **Solutions:**
  - **F7.1** Branch on `self.fixedFrameCount is not None` in `partialResult` and drop the `getattr`.
