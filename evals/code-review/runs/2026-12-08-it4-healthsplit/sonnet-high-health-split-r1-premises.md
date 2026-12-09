# Review: acq4/devices/Camera/Camera.py, 175c16bf..8fe76c61 (premises lens)

Reviewed `mini-rig` @ 175c16bf4865ef90eb7ad8f97aedd5739e20091d..`claude/partial-task-results` @ 8fe76c61063b6a874f7cd31ecf585bdf91723002, scope `acq4/devices/Camera/Camera.py` (read with its callers: `acq4/util/partial_results.py`, `acq4/Manager.py` emit path, `DAQGeneric/resultAccumulator.py`, `Camera/taskGUI.py`, `Camera/tests/test_camera_partial_results.py`).

Housekeeping: at the start I ran `git checkout -q --detach` in the read-only worktree by mistake. The worktree was already detached at 8fe76c61 (`git rev-parse HEAD` printed that hash), so it should be a no-op, but it is a command I should not have run.

Premises considered, in order of the complexity each forces into Camera.py:

1. Frames are "settled" only when their final times are known (precise-timing mode). This forces `_ExposureEdges`, `_preciseTimingApplies`, `_settledFrameCount` and the `frames` settle spec, about 70 lines.
2. The partial result is the same object as the final result. This forces `_resultComplete`, `_partialLock`, `_updatePartial`'s `tryLock`/skip, `_clearCaches`, `_isPrefixOf`, `_finish`, the `complete=` constructor flag, and the lock reshuffle in `frameTimes`.
3. Partials are driven by DAQ chunks, with a generic "settled means final" contract per component.

### F1. Frame settlement is defined by final frame times, but the only consumer of camera partials ignores times

- **Where:** acq4/devices/Camera/Camera.py:815-850 (`settleSpecs`, `_preciseTimingApplies`, `_settledFrameCount`), :865-905 (`_ExposureEdges`); consumer acq4/devices/Camera/taskGUI.py:117-136
- **Scope:** in-diff
- **Problem:** The premise is that a frame is published only once the exposure data fixing its timing has settled. The one in-tree consumer of camera partials is the camera dock. Its `_showLiveImage` shows `frames[-1].data()` and never reads `frameTimes()` or `info()`. For that consumer, held-back frames are pure cost: in triggered mode with an exposure channel the dock is deliberately held back, and it only shows frames that have already arrived and whose pulse has completed. The premise buys a guarantee (a published frame's time never changes) that nobody currently uses. It costs a second, hand-written statement of the frame-time rules (`_ExposureEdges`) that must stay in step with `_computeFrameTimes`. The two already disagree. `_computeFrameTimes` finds off-times with `exd < 0.5`, which matches nearly every sample, while `_ExposureEdges` and its docstring use `exd < -0.5` and claim to follow "`frameTimes()`' edge rule". Pulse completeness is also stricter than the timing rule needs: `_computeFrameTimes` sets frame i's time from on-edge i alone, so the off-edge requirement only adds lag. Without the premise, or with a weaker one such as "frames publish as they arrive and are flagged `timesFinal=False` until the task ends", all of `_ExposureEdges` (about 45 lines) and `_settledFrameCount` go away and the `frames` spec becomes `SettleSpec(0.0, 'camera timestamps')` in every mode. The cost is that an analysis module reading partial `frameTimes()` sees provisional times. No such module exists in the diff.
- **Importance:** 4. This is the largest block of new logic in the file, it duplicates timing logic that already disagrees with it, and it serves a guarantee with no current consumer.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Ask whether any consumer needs final frame times in partials. If not, publish frames on arrival with camera timestamps, mark times provisional in `info()`, and delete `_ExposureEdges`.
  - **F1.2** If the guarantee stays, derive both the partial and the final timing from one shared edge-detection function, so the two rules cannot drift, and fix the "frameTimes()' edge rule" docstring so it matches what `_computeFrameTimes` actually does.

### F2. "The partial result is the final result" is advertised as a guarantee, but the camera path quietly breaks it

- **Where:** acq4/devices/Camera/Camera.py:775-786 (`getResult` prefix fallback), :915-968 (`_updatePartial`, `_isPrefixOf`, `_finish`)
- **Scope:** in-diff
- **Problem:** The stated intent says that when settled values or layout disagree, `getResult()` "logs and raises instead of returning a different object". The DAQ side does this (`resultAccumulator._fail` raises `RuntimeError`). `CameraTask.getResult` does the opposite. If the final frames do not extend the partial, it logs a warning, discards the partial and returns a new `CameraTaskResult`. A dock or handler holding the old object then never sees `isComplete()` become true, and its settled frames are not the final frames. That is exactly what the premise says cannot happen, and the contract is now enforced inconsistently across device types. The identity premise is also expensive here: a `_resultComplete` flag, a non-blocking lock acquire that can hand back a stale `resultObj`, a `tryLock`-and-skip in `_updatePartial`, cache clearing, and a lock restructure in `frameTimes`. Consumers need only that settled counts are monotonic and that final data extends partial data; they do not need the same Python object. The fallback branch is also evidence that the identity guarantee is not load-bearing for the camera.
- **Importance:** 3. The inconsistency is real and the fallback is probably unreachable in practice, because `peekAtResult` copies a list the final result extends. It is defensive code that contradicts the documented contract.
- **Action:** fix
- **Solutions:**
  - **F2.1** Make the camera mismatch path log and raise, as the DAQ path does, so the contract is the same everywhere.
  - **F2.2** Or state in the docs that cameras guarantee only "final extends partial", and drop the identity requirement for `CameraTaskResult`. That removes `_isPrefixOf` and the fallback; the object can then be rebuilt at the end.

### F3. Camera-only tasks declare a live `frames` component that cannot update

- **Where:** acq4/devices/Camera/Camera.py:815-826 (`settleSpecs`), :795-805 (`partialResult` docstring)
- **Scope:** in-diff
- **Problem:** Partials are driven by DAQ reader-thread chunks, so a camera task with no buffered DAQ channels gets none. Yet `settleSpecs()` reports `frames` with `SettleSpec(0.0, 'camera timestamps')`, i.e. "updates with no lag". The TaskRunner uses `settleSpecs()` to tell the user which components will and will not update during a run. For a camera-only task the report is wrong, because the camera dock will not update until the task ends. The test `test_no_daq_channels_settles_every_arrived_frame` calls `partialResult()` directly and so never exercises this. The premise "partials are driven by DAQ chunks" (a listed limit in the intent) is honoured in the docstring but not in the declared contract.
- **Importance:** 3. It is a misleading report on a feature whose purpose is to tell users what will update, but it is easy to correct.
- **Action:** fix
- **Solutions:**
  - **F3.1** When `bufferedChannels` is empty, return `SettleSpec(math.inf, 'no buffered DAQ channels drive partial updates')` for `frames`.
  - **F3.2** Or drive camera partials from the frame stream, so a camera-only task also updates. This is a larger change and arguably out of scope.

### F4. Skipped updates make "every partial reaches every dock" untrue for camera frames

- **Where:** acq4/devices/Camera/Camera.py:938-952 (`_updatePartial` `tryLock` skip), :805 (`_partialLock.acquire(blocking=False)`)
- **Scope:** in-diff
- **Problem:** The intent promises that every partial reaches every dock. For the camera, a partial is silently skipped while a UI thread holds `result.lock`, for example inside `frameTimes()` or `asArray()`. `partialResult()` also returns a stale `resultObj` when `getResult` holds `_partialLock`. This is a deliberate trade-off to avoid stalling the DAQ reader (a test covers it), and the stale/skipped state is recoverable on the next chunk. It does mean the "settled count only moves forward at each chunk" premise is really "usually". The last chunk before the task ends can be skipped, which is harmless only because `getResult` finishes the object.
- **Importance:** 2. The behaviour is safe, but the contract should say it.
- **Action:** log_friction
- **Solutions:**
  - **F4.1** Document in the partial-result contract that a device may skip an update when its result is in use by a reader.

### Considered and dropped

- The `getattr(self._future, "peekAtResult", None)` fallback for fixed-count acquisitions is correct. Fixed-count tasks use `driverSupportedFixedFrameAcquisition` via `asynch`, not `FrameAcquisitionFuture`, so there is nothing to peek at.
- `validFrames` in `info()` is cheap and matches the DAQ `validSamples` premise.
