# Architecture review: acq4/devices/Camera/Camera.py

Change: `mini-rig` (175c16bf) .. `claude/partial-task-results` (8fe76c61), scoped to `acq4/devices/Camera/Camera.py`. Lens: architecture.

### F1. Frame settledness and frame timing are two separate copies of the exposure-edge rule, split between CameraTask and CameraTaskResult

- **Where:** acq4/devices/Camera/Camera.py:831–851 (`_preciseTimingApplies`, `_settledFrameCount`), 865–903 (`_ExposureEdges`), 1012–1085 (`CameraTaskResult._computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** "Settled means final" for camera frames depends on two things agreeing: (a) `CameraTask` decides how many frames are settled, using its own `_preciseTimingApplies()` predicate and an incremental `_ExposureEdges` scanner; (b) `CameraTaskResult._computeFrameTimes()` separately decides whether times are precise and recomputes on-edges from the whole exposure trace with its own `np.argwhere(exd > 0.5)` and `triggerProtocol`/`ex[0] > 0.5` handling. Nothing in code ties them together. The `_ExposureEdges` docstring says it "Uses CameraTaskResult.frameTimes()' edge rule", but the copies already differ: `_ExposureEdges` treats an off-edge as `exd < -0.5`, while `_computeFrameTimes` uses `exd < 0.5` (line 1048). Only the on-edge rule matters for the times today, so nothing breaks yet. Still, anyone who touches frame timing has to know that a second implementation in another class (and a third, the test oracle at tests/test_camera_partial_results.py:32) must change with it. The precise-timing condition (`triggerMode != "Normal" or triggerProtocol`, exposure recorded) is also written twice. The cost falls on whoever next changes how frame times are derived, for example the long-standing `Normal`-mode `pass` branch, or the off-edge bug. Unlike DAQ channels, there is no runtime check that published settled frame times equal the final ones (`getResult()` only checks frame identity), so if the copies drift, settled frames will silently carry times that the final result changes.
- **Importance:** 3 — the rule and its incremental twin live in different classes, held together only by a docstring that is already inaccurate.
- **Action:** fix
- **Solutions:**
  - **F1.1** Make `_ExposureEdges` the only on-edge detector: have `_computeFrameTimes()` run it over the full exposure row to get `onTimes`, and move the precise-timing predicate onto `CameraTaskResult`, so that `CameraTask._settledFrameCount` and `frameTimes()` both call the same code.
  - **F1.2** At minimum, correct the `_ExposureEdges` docstring so it no longer claims to share `frameTimes()`' off-edge rule, and add a comment at `_computeFrameTimes` pointing to `_ExposureEdges` as code that must change with it.

### F2. Camera getResult() breaks the cross-device "same object or raise" contract by silently swapping in a new result

- **Where:** acq4/devices/Camera/Camera.py:775–785
- **Scope:** in-diff
- **Problem:** The partial-result contract that `Device.partialResult()` documents, and that `ResultAccumulator.getResult()` enforces for DAQ devices, says the partial object *is* the final object; if it cannot be completed, `getResult()` logs an error and raises (the PR's "Loud failures"). When the final frames do not extend the published ones, `CameraTask.getResult()` instead logs a warning and returns a different `CameraTaskResult`. Any consumer that kept the partial object (the camera dock, an `AnalysisModule`, a programmatic handler) then holds a stale object that is never marked complete, while `storeResult` writes a different one. So consumers cannot rely on the contract device-agnostically; they would need camera-specific identity checks. This is enforced on purpose by `test_final_frames_that_do_not_extend_the_partial_give_a_new_object`, so it is a decision, but it conflicts with the stated intent.
- **Importance:** 3 — one device quietly weakens an invariant that every consumer of partial results depends on.
- **Action:** fix
- **Solutions:**
  - **F2.1** Do what `ResultAccumulator._fail` does: log an error and raise `RuntimeError` when `_isPrefixOf` fails, and update the test to match.
  - **F2.2** If the camera really needs the fallback, document it in `Device.partialResult()` as an allowed outcome and mark the abandoned partial object somehow (for example complete with an error flag), so consumers can detect the swap.

### F3. Two layered non-blocking locks silently drop camera partials, and the final completion waits without a timeout

- **Where:** acq4/devices/Camera/Camera.py:793–816, 933–947, 954–961
- **Scope:** in-diff
- **Problem:** A camera partial update has to win two non-blocking acquisitions in a row: `CameraTask._partialLock` (`acquire(blocking=False)`) and then `CameraTaskResult.lock.tryLock()`. That second lock is the consumer-facing read lock that `asArray()` and `frameTimes()` hold. If either acquisition fails, the update is dropped without any record (nothing in `partialResultErrors`, no log). The caller then gets the same object with an unchanged `settlement()['frames']`. In the other direction, `_finish()` takes `self.lock` with a blocking wait, so a consumer holding the lock during `getResult()` stalls task completion indefinitely. The DAQ side bounds that wait with `_FINISH_LOCK_TIMEOUT` and fails loudly. As a result, the consumer-facing `lock` is now part of the producer's protocol: a consumer that holds it for a long time (for example concatenating many frames in `asArray()` during a repaint) both starves partials and can hang the end of the task. A maintainer has to understand both locks, and how they differ from the DAQ accumulator, to reason about that.
- **Importance:** 2 — a skipped update only delays settlement by one chunk, but the unbounded wait in `_finish` is inconsistent with the DAQ contract.
- **Action:** ignore
- **Solutions:**
  - **F3.1** Give `_finish` a bounded wait on `self.lock` that fails the same way as the DAQ accumulator, and note in `_updatePartial` that consumers holding `lock` defer settlement.

### F4. partialResult() checks the future's type to detect fixed-count acquisition instead of using the existing fixedFrameCount check

- **Where:** acq4/devices/Camera/Camera.py:809–811, 818–822
- **Scope:** in-diff
- **Problem:** `partialResult()` uses `getattr(self._future, "peekAtResult", None)` to tell the `FrameAcquisitionFuture` path apart from the `asynch(driverSupportedFixedFrameAcquisition)` path, while `settleSpecs()` makes the same decision explicitly with `self.fixedFrameCount is not None`. So the "fixed-count frames don't settle" rule lives in two places in two different forms, and the partial path depends on which future class happens to come back. If someone later adds `peekAtResult` to the fixed-count future, or a driver returns a different future without it, partials and `settleSpecs()` will disagree without any warning.
- **Importance:** 2 — small and easy to fix; it ties settlement behaviour to future implementation types.
- **Action:** fix
- **Solutions:**
  - **F4.1** Branch on `self.fixedFrameCount is not None` (returning no frames), and call `self._future.peekAtResult()` directly otherwise.
