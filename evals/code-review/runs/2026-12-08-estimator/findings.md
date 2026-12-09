### F1. A prefix mismatch in `getResult()` returns a different object instead of failing

- **Where:** [Camera.py:775–785](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R775-R785), [Camera.py:949–952](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R949-R952), [test_camera_partial_results.py:310](https://github.com/acq4/acq4/pull/652/files#diff-65283096291bb9ac2d003edab1730099b5d8e6748d55835dbd677353058c3bb5R310)
- **Problem:** When the final frames don't extend the published partial, `getResult()` logs a warning and builds a new `CameraTaskResult`. Anyone holding the partial (partial-result handlers, `CameraTaskGui`) keeps an object that never becomes complete. The PR's "loud failures" rule and `ResultAccumulator._fail` both raise in this situation. The case is also unreachable: `FrameAcquisitionFuture` only appends to the frame list, so the check guards nothing. A test locks the swap in.
- **Solutions:**
  - **F1.1** Log an error and raise `RuntimeError`, as `ResultAccumulator._fail` does, and update the test to expect the failure.
  - **F1.2** Delete the prefix check, or make it an assertion, because the append-only future means it can't fail.

### F2. The same-object contract is what makes the camera result a synchronization subsystem

- **Where:** [Camera.py:629–631](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R629-R631), [Camera.py:764–816](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R764-R816), [Camera.py:913–961](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R913-R961)
- **Problem:** Because the partial must be the same object `getResult()` returns, the reader thread mutates a `CameraTaskResult` that consumers are reading. Most of the new code exists to make that safe: `_partialLock`, the `tryLock` in `_updatePartial`, `_resultComplete`, `_finish`, `_isPrefixOf`, the new-object fallback, and cache invalidation. For the DAQ the rule pays off, because `TaskResultArray` is a buffer filled in place. A camera result is a list of `Frame` references, so nothing is filled in place. The only in-repo identity consumer is the camera dock's `_liveImageKey`, which uses it only to dedupe repaints.
- **Solutions:**
  - **F2.1** Drop identity for cameras: each partial returns a fresh `CameraTaskResult` snapshot, the dock dedupes on the settled frame count, and `TaskGui.handlePartialResult`'s docstring is softened.
  - **F2.2** Keep identity, but publish by swapping a reference instead of mutating under a lock; caches are keyed by frame count, and consumers work on a local snapshot.
  - **F2.3** Drop same-object contract from the entire design, refactor `ResultAccumulator` and all devices to return a new result object each time. This is a large change, but it would remove the locks and the `_isPrefixOf` check, and make the partial/final logic simpler.

### F3. Camera re-implements `ResultAccumulator`'s partial/final logic inline, with the opposite failure rule

- **Where:** [Camera.py:629–631](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R629-R631), [Camera.py:764–816](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R764-R816), [Camera.py:933–961](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R933-R961), [resultAccumulator.py](https://github.com/acq4/acq4/pull/652/files#diff-fda8543ad7f8b65b12d27c5cef3beec620b570c00c9bcbcf60db6ccf502a8aed)
- **Problem:** DAQ devices keep the reader-thread lock, the complete flag and "finish the object `partialResult()` returned" in one owner, `ResultAccumulator`, separate from the published `TaskResultArray`. Camera spreads the same machinery across `CameraTask` and producer-only private methods on `CameraTaskResult`, so the result class is both accumulator and consumer-facing object. The two copies have opposite failure rules (see 1), and a fix to one won't reach the other.
- **Solutions:**
  - **F3.1** Move the camera's partial/final logic into a small owner next to `ResultAccumulator`, or a shared base, that fails the way `ResultAccumulator._fail` does; `CameraTask` delegates to it.

### F4. Three code paths set a result's frames, DAQ result, caches and settlement

- **Where:** [Camera.py:913–925](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R913-R925), [Camera.py:933–947](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R933-R947), [Camera.py:954–961](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R954-R961), [Camera.py:780–783](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R780-R783), [Camera.py:807–808](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R807-R808)
- **Problem:** `_updatePartial`, `_finish` and the constructor's `complete=True` branch each set frames, set the DAQ result, clear caches, set the settled count and optionally mark complete. The constructor's `complete=True` default means a bare `CameraTaskResult(...)` silently means "final", and callers branch on `resultObj is None` to pick a path.
- **Solutions:**
  - **F4.1** Merge `_updatePartial`, `_finish` and the `complete=` constructor path into one `_update(frames, daqResult, complete)`.
  - **F4.2** Create the result object up front in `configure()`, which removes `complete=` and the `resultObj is None` branches.

### F5. `_resultComplete` duplicates `resultObj.isComplete()`

- **Where:** [Camera.py:630](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R630), [Camera.py:766](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R766), [Camera.py:785](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R785), [Camera.py:799–805](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R799-R805)
- **Problem:** `CameraTask._resultComplete` is a second copy of `resultObj.isComplete()`, kept in step by hand. `partialResult()` checks it twice, before and after the try-acquire, which is only needed because of the locking in 13.
- **Solutions:**
  - **F5.1** Remove the flag and use `self.resultObj is not None and self.resultObj.isComplete()`.

### F6. Per-run state isn't reset in `configure()`

- **Where:** [Camera.py:629–632](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R629-R632), [Camera.py:646 (`configure`)](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/devices/Camera/Camera.py#L646)
- **Problem:** `Manager.Task.execute()` can re-configure and re-run a task, and `DAQGenericTask.configure()` calls `_resultAcc.reset()` for that. `CameraTask` never resets `resultObj`, `_resultComplete` or `_exposureEdges`, so a second run would return the first run's completed result. Not resetting `resultObj` predates the PR. The bug is latent: every in-tree caller creates a fresh task for each run.
- **Solutions:**
  - **F6.1** Reset `resultObj`, `_resultComplete` and `_exposureEdges` in `configure()`.
  - **F6.2** Create the result object up front in `configure()` (as in 4.2).

### F7. `_clearCaches` repeats the four cache assignments in `__init__`

- **Where:** [Camera.py:913–931](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R913-R931)
- **Problem:** `__init__` and `_clearCaches` both assign `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise`.
- **Solutions:**
  - **F7.1** Have `__init__` call `_clearCaches()` instead of repeating the assignments.

### F8. The `len(frames) > len(self._frames)` guard in `_updatePartial` is defensive

- **Where:** [Camera.py:940–942](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R940-R942)
- **Problem:** Settled frames only ever grow, so the guard covers a case that can't happen. If it ever did, the guard would hide the problem rather than surface it.
- **Solutions:**
  - **F8.1** Drop the guard.

### F9. `changed = daqResult is not self._daqResult` is effectively dead

- **Where:** [Camera.py:938](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R938)
- **Problem:** `DAQGenericTask.partialResult()` returns the same `TaskResultArray`, filled in place, every time, so the check is only true on the first partial. It reads as if new DAQ data clears the frame-time cache, which it doesn't; correctness actually depends on publishing only frames whose pulses are settled.
- **Solutions:**
  - **F9.1** Drop the check, or comment the invariant that correctness really depends on.

### F10. `SettlementMixin` on `CameraTaskResult` is a second copy of the frame count

- **Where:** [Camera.py:906–925](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R906-R925)
- **Problem:** `settlement()['frames']` always equals `len(frames)`, kept in step by three `_setSettled` calls. Nothing outside the tests calls `isComplete()`, and each dock reads `settlement()` in a device-specific way. A uniform settlement API for analysis modules is the only argument for keeping it.
- **Solutions:**
  - **F10.1** Drop `SettlementMixin` from `CameraTaskResult`, unless a uniform API for analysis modules is wanted.

### F11. `validFrames` in `info()` carries no information

- **Where:** [Camera.py:967–977](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R967-R977)
- **Problem:** `validFrames` always equals the number of frames, which is already the stored array's Time-axis length. It also sits in a dict documented as the first frame's meta-info. It mirrors the DAQ's `validSamples`, which is there for a future early-stop feature.
- **Solutions:**
  - **F11.1** Drop `validFrames` from `info()`.

### F12. A zero-frame result's `info()` omits `validFrames`

- **Where:** [Camera.py:972–974](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R972-R974)
- **Problem:** With no frames, `info()` returns `{}`, so the newly promised `validFrames` key is missing exactly when an aborted acquisition might want to report zero. No test covers a zero-frame completion. This concern conflicts with 11.
- **Solutions:**
  - **F12.1** Return `{"preciseTiming": False, "validFrames": 0}` when there are no frames, and add a zero-frame completion test.

### F13. Two nested try-and-skip locks are more than the threading model needs

- **Where:** [Camera.py:799–816](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R799-R816), [Camera.py:933–947](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R933-R947), [Camera.py:1008–1010](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R1008-R1010)
- **Problem:** A partial update passes a non-blocking `_partialLock.acquire` in `partialResult()`, then a `tryLock` on the result in `_updatePartial`; either can silently drop the update, and their order is documented in two docstrings. `Manager.Task` already serializes `partialResult()` calls (`_partialEmitLock`), and `Task.stop()` joins the DAQ readers before `getResult()` runs, so `_partialLock` only matters when `SuperTask._joinReader` times out. The `tryLock` does have a job: it keeps the reader thread from waiting while the GUI holds the result lock in `asMetaArray()`.
- **Solutions:**
  - **F13.1** Consolidate the two locks, or document their order in one place (`partialResult`).
  - **F13.2** Drop `_partialLock`, because Manager already serializes `partialResult()` and `stop()` joins the reader; keep the result's `tryLock` so the reader never waits on the GUI.
  - **F13.3** Keep only the result's lock.
  - **F13.4** Remove both lock layers, through snapshots (2.1) or by fixing their upstream causes.
  - **F13.5** Upstream: make `SuperTask._joinReader` raise on timeout instead of carrying on, so `_partialLock` can go.
  - **F13.6** Build the caches only once the result is complete, which removes the need for `tryLock`.
  - **F13.7** With snapshots (2.1), drop the lock that `asArray()` and `frameTimes()` gained, because a snapshot never changes.

### F14. `_finish` waits on the result lock with no timeout

- **Where:** [Camera.py:954–956](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R954-R956), [resultAccumulator.py:190](https://github.com/acq4/acq4/pull/652/files#diff-fda8543ad7f8b65b12d27c5cef3beec620b570c00c9bcbcf60db6ccf502a8aedR190)
- **Problem:** `_finish` takes `result.lock` with a blocking `Mutex.lock()` while holding `_partialLock`. A consumer that holds the lock for a long time (a slow `asMetaArray()` on a large partial, say) stalls `getResult()` and hardware release indefinitely. The DAQ side gives up after `_FINISH_LOCK_TIMEOUT` and raises. No in-tree consumer does this today, and the existing busy-result test releases the lock before calling `getResult()`.
- **Solutions:**
  - **F14.1** Use a bounded `tryLock(timeout)` and raise on timeout, as `ResultAccumulator` does, with a test that holds the lock during `getResult()`.

### F15. A skipped partial update leaves no trace

- **Where:** [Camera.py:801–802](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R801-R802), [Camera.py:935–936](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R935-R936)
- **Problem:** When either try-lock skips, the new frames and DAQ result are dropped without any record, so "why didn't my partial update" is invisible when debugging.
- **Solutions:**
  - **F15.1** Record or log the skipped update.

### F16. The `SettlementMixin` docstring says "from any one thread", which the producers contradict

- **Where:** [partial_results.py:37](https://github.com/acq4/acq4/pull/652/files#diff-291b2995c75cbe0c979a1116c6f9178cc346540879409574430229c1f4783c5dR37)
- **Problem:** The docstring says producers call `_setSettled` and `_setComplete` "from any one thread". Camera calls them from the reader thread (`_updatePartial`) and from the `getResult` thread (`_finish`), and `ResultAccumulator` does the same.
- **Solutions:**
  - **F16.1** Reword the docstring to "serialized by the producer".

### F17. `_ExposureEdges` re-implements `frameTimes()`' edge rule, and the two already disagree

- **Where:** [Camera.py:865–903](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R865-R903), [Camera.py:1036–1048](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/devices/Camera/Camera.py#L1036-L1048), [test_camera_partial_results.py:36–40](https://github.com/acq4/acq4/pull/652/files#diff-65283096291bb9ac2d003edab1730099b5d8e6748d55835dbd677353058c3bb5R36-R40)
- **Problem:** "Settled" for frames is defined by an incremental copy of the pulse detection in `_computeFrameTimes`, which is what actually produces the published times. Its docstring says it uses `frameTimes()`' rule, but it finds off-edges with `exd < -0.5` where `frameTimes()` uses `exd < 0.5`, and it adds an "on-edge followed by off-edge" rule that `frameTimes()` doesn't have. The test helper copies the rule a third time. A future change to frame timing has to find every copy, or "settled means final" breaks silently.
- **Solutions:**
  - **F17.1** Extract one shared exposure-edge helper and use it in both `frameTimes()` and the settled-frame count.
  - **F17.2** Fix the `_ExposureEdges` docstring, which claims it uses the same rule as `frameTimes()`.

### F18. The incremental, stateful `_ExposureEdges` class is more machinery than the problem needs

- **Where:** [Camera.py:865–903](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R865-R903), [Camera.py:845–850](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R845-R850), [Camera.py:632](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R632)
- **Problem:** The class carries `_scanned`, `_last`, two different `base` offsets for first and later calls, `_lastOff`, and a `bisect` over a growing list, plus per-task state caching a row index. It exists so each partial only scans new samples. It is the hardest part of the diff to check by eye. The reviewers estimate a full rescan of the settled prefix at about 0.1 ms for 100k samples; that estimate is not profiled, and this is a critical path.
- **Solutions:**
  - **F18.1** Make it stateless: rescan the settled prefix with the shared helper (17.1) on each partial.
  - **F18.2** Keep it incremental, but as a running count plus a scan offset.

### F19. Frames wait for their pulse's off-edge, which final frame times don't use

- **Where:** [Camera.py:901–903](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R901-R903), [Camera.py:1065–1071](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/devices/Camera/Camera.py#L1065-L1071)
- **Problem:** `completePulses()` counts only on-edges followed by an off-edge, so a frame settles one exposure later than it needs to. `frameTimes()` sets `times[i] = onTimes[i]`, so frame *i*'s time is final as soon as on-edge *i* is in the settled samples. The extra wait is also why the reported settle lag (30) is too low.
- **Solutions:**
  - **F19.1** Settle frames on on-edges only: `min(nArrived, number of on-edges in the settled prefix)`.

### F20. `frameTimes()` computes off-edges with a buggy `< 0.5` rule, then never uses them

- **Where:** [Camera.py:1048–1055](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/devices/Camera/Camera.py#L1048-L1055)
- **Problem:** `exd < 0.5` matches every sample that isn't a rising edge, not just falling edges. The resulting `offTimes` only feed `txLen` and `expLen`, which are computed and never used. The code predates the PR, is untested, and sits in the critical frame-timing path.
- **Solutions:**
  - **F20.1** Delete the dead `offTimes`/`txLen`/`expLen` block.
  - **F20.2** Fix `< 0.5` to `< -0.5` as a separate change, because it changes final results.

### F21. Partial `frameTimes()` scans the unsettled zeros of the exposure row

- **Where:** [Camera.py:1029–1031](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R1029-R1031)
- **Problem:** On a partial, `frameTimes()` runs over the whole preallocated exposure row, including samples not yet recorded. That is correct only because zeros can't create an on-edge.
- **Solutions:**
  - **F21.1** Pass only the settled prefix to the edge detection.

### F22. Partial frames may not need final timestamps at all

- **Where:** [Camera.py:839–850](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R839-R850)
- **Problem:** Partials publish only frames whose times are final, which is what requires the exposure-edge tracking. The only partial consumer, the camera dock, never reads frame times.
- **Solutions:**
  - **F22.1** Let "settled" mean "arrived" for frames, which removes most of the settlement machinery.

### F23. `framePeriod` divides 0 by 0 on early partials

- **Where:** [Camera.py:1073–1077](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/devices/Camera/Camera.py#L1073-L1077), [test_camera_partial_results.py:23–27](https://github.com/acq4/acq4/pull/652/files#diff-65283096291bb9ac2d003edab1730099b5d8e6748d55835dbd677353058c3bb5R23-R27)
- **Problem:** With one settled frame and one on-edge, a common first partial, `(times[-1] - times[0]) / (len(times) - 1)` divides 0 by 0 and warns. This path used to run only on final results; now it runs on every early partial. The new tests hide the warnings with an autouse fixture that suppresses `RuntimeWarning`.
- **Solutions:**
  - **F23.1** Compute `framePeriod` only when it is used, i.e. when `len(times) > len(onTimes)`.

### F24. No test compares partial frame times with final ones when the DAQ time axis is rebuilt

- **Where:** [Camera.py:1008–1031](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R1008-R1031), [Camera.py:1040](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/devices/Camera/Camera.py#L1040)
- **Problem:** `frameTimes()` reads `expose.xvals("Time")`. In real runs `ResultAccumulator._finish` replaces the time axis built at allocation with one built from `getData()`'s rate and point count, so any difference (with downsampling, say) would make published settled times differ from final ones. The test that checks partial times uses `SyntheticDaq`, which never replaces its info, and on the mock rig no frame settles on the precise path.
- **Solutions:**
  - **F24.1** Add a mock-rig or fake-DAQ test where frames settle on the precise path and the DAQ info is rebuilt at finish, asserting that each partial's frame times match the final ones.

### F25. The "precise timing" condition is written in more than one place

- **Where:** [Camera.py:831–837](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R831-R837), [Camera.py:1057–1059](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/devices/Camera/Camera.py#L1057-L1059), [Camera.py:663–670](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/devices/Camera/Camera.py#L663-L670)
- **Problem:** `_preciseTimingApplies()` restates, inverted, the `triggerMode == "Normal" and not triggerProtocol` test inside `_computeFrameTimes()`, and its docstring promises it matches `frameTimes()`. Nothing links them, so a new trigger mode added to one would make settle gating and actual timing drift apart silently. A related trigger-mode check also appears in `configure()`.
- **Solutions:**
  - **F25.1** Keep one predicate on the task (for example `_isTriggered()`) and call it from both `_preciseTimingApplies()` and `_computeFrameTimes()`.
  - **F25.2** Use the same predicate for the trigger-mode check at lines 663–670.

### F26. The two "is exposure recorded" checks key on different things

- **Where:** [Camera.py:837](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R837), [Camera.py:843](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R843), [Camera.py:1030](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R1030)
- **Problem:** `_preciseTimingApplies()` checks `"exposure" in self.bufferedChannels`, while `frameTimes()` checks `daqResult.hasColumn("Channel", "exposure")`. These are different conditions maintained by hand.
- **Solutions:**
  - **F26.1** Decide which one is the source of truth and use it in both places.

### F27. `_settledFrameCount` re-checks `hasColumn("exposure")` after the predicate established it

- **Where:** [Camera.py:843–844](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R843-R844)
- **Problem:** `_preciseTimingApplies()` has already established that exposure is a buffered channel, so the `hasColumn` check can't miss. Only the `daqResult is None` case is real.
- **Solutions:**
  - **F27.1** Drop the `hasColumn` guard and keep only the `daqResult is None` case.

### F28. `settleSpecs` falls back to an infinite delay when the exposure spec is missing

- **Where:** [Camera.py:823–826](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R823-R826), [resultAccumulator.py:71–76](https://github.com/acq4/acq4/pull/652/files#diff-fda8543ad7f8b65b12d27c5cef3beec620b570c00c9bcbcf60db6ccf502a8aedR71-R76)
- **Problem:** `specs.get("exposure")` with a `math.inf` fallback covers a case that only happens because `ResultAccumulator.settleSpecs()` swallows exceptions and returns `{}`. The defensive lookup hides that upstream failure.
- **Solutions:**
  - **F28.1** Index `specs["exposure"]` directly.
  - **F28.2** Fix `ResultAccumulator.settleSpecs()` upstream so it stops swallowing exceptions and returning `{}`.

### F29. `partialResult()` detects fixed-count mode by duck-typing the future

- **Where:** [Camera.py:809–811](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R809-R811), [Camera.py:731](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/devices/Camera/Camera.py#L731)
- **Problem:** `getattr(self._future, "peekAtResult", None)` stands in for "is this a fixed-count acquisition?", which the task already knows as `self.fixedFrameCount` and `settleSpecs` branches on directly. Fixed-count mode stores a generic `asynch(...)` future, which has no `peekAtResult`. If a future type later gains or loses that method, behaviour changes silently, and the comment above the line describes a different condition from the one tested.
- **Solutions:**
  - **F29.1** Branch on `self.fixedFrameCount is not None` instead of probing the attribute.
  - **F29.2** Call `peekAtResult()` directly.
  - **F29.3** Don't build frame partials at all in fixed-count mode.

### F30. The frames delay reported by `settleSpecs` is understated

- **Where:** [Camera.py:818–829](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R818-R829)
- **Problem:** In precise mode the frames spec reports only `exposure.delay`, but a frame can't settle until its pulse's off-edge (see 19) and the frame's arrival; in camera-timestamp mode it reports `0.0` despite transfer latency. TaskRunner shows `updateInterval + spec.delay` as "expected lag", so users see a lag that is too small. It only affects what is displayed.
- **Solutions:**
  - **F30.1** Say in the reason text that the delay is a lower bound.
  - **F30.2** Add the exposure time and camera transfer time to the reported delay.
  - **F30.3** Settle frames on their rising edge (19.1), which removes the exposure-length part of the gap.

### F31. `getResult()` skips camera restoration when the DAQ result raises

- **Where:** [Camera.py:764–791](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R764-R791)
- **Problem:** `DAQGenericTask.getResult()` runs first, and the PR adds deliberate raise paths to it (settled values or layout disagreeing, the 2 s lock timeout). When it raises, the rest is skipped: the future isn't stopped, the partial is never completed, and a camera that was running and needed a restart stays stopped. The same was already true for older failures. Nothing tests `getResult()` when the DAQ part raises.
- **Solutions:**
  - **F31.1** Put the future stop and the camera stop/start block in a `try/finally` around the result assembly, and add a test for that path.

### F32. Each partial copies the frame list twice

- **Where:** [Camera.py:810–813](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R810-R813), [Camera.py:1368 (`peekAtResult`)](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/devices/Camera/Camera.py#L1368)
- **Problem:** `peekAtResult()` copies every arrived frame reference, then `arrived[:n]` copies the prefix again, on the DAQ reader thread for every partial. These are copies of references at about 20 partials per second, so the cost is linear and small.
- **Solutions:**
  - **F32.1** Add a delta or range API to `FrameAcquisitionFuture` (for example `peekAtResult(n)`) and append only new frames.

### F33. Every partial clears the caches, so `asArray()` per partial re-concatenates all frames

- **Where:** [Camera.py:943–945](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R943-R945), [Camera.py:979–984](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R979-R984)
- **Problem:** Each partial that adds frames clears `_arr` and `_marr`. A consumer calling `asArray()` or `asMetaArray()` on every partial re-concatenates every frame each time, which grows quadratically over a run. No current consumer does this: the dock reads only `frames()[-1]`. It is a trap for the first `AnalysisModule.newPartialFrame` consumer that does.
- **Solutions:**
  - **F33.1** Extend `_arr` incrementally instead of rebuilding it.
  - **F33.2** Document that partial consumers should use `frames()`.

### F34. The `all(a is b ...)` prefix check is O(n)

- **Where:** [Camera.py:949–952](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R949-R952)
- **Problem:** `_isPrefixOf` compares every frame by identity. It runs once, at the end of the task.
- **Solutions:** none proposed.

### F35. The `frameTimes()`/`_computeFrameTimes()` split adds diff noise

- **Where:** [Camera.py:1008–1012](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R1008-R1012)
- **Problem:** The split moves the whole body into a new method so it runs under the lock. `self.lock` is recursive, so widening a `with self.lock:` around the existing body would do the same with a much smaller diff.
- **Solutions:**
  - **F35.1** Wrap the existing body in `with self.lock:` instead of splitting the method.

### F36. A pre-existing `try: ... except: raise` is a no-op

- **Where:** [Camera.py:1020–1023](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R1020-R1023)
- **Problem:** The `try`/`except: raise` around the frame-time list does nothing; it predates the PR but sits in code the PR touched.
- **Solutions:**
  - **F36.1** Remove it.

### F37. `asArray()` used to return outside its lock

- **Where:** [Camera.py:979–984](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R979-R984)
- **Problem:** Before the PR, `asArray()` returned `self._arr` after releasing the lock. The PR moves the `return` inside the lock, which is correct.
- **Solutions:**
  - **F37.1** Keep the fix; no change needed.

### F38. Methods take the result lock by hand

- **Where:** [Camera.py:1008–1010](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R1008-R1010)
- **Problem:** Several `CameraTaskResult` methods wrap their whole body in `with self.lock:`.
- **Solutions:**
  - **F38.1** Use a decorator for the lock.

### F39. The `asArray()` fix isn't called out in the commit message

- **Where:** [Camera.py:979–984](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R979-R984)
- **Problem:** The PR fixes a pre-existing bug (37) without mentioning it in the commit message.
- **Solutions:**
  - **F39.1** Mention the `asArray()` fix in the commit message.
