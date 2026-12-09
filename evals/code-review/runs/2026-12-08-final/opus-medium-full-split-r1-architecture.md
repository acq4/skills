# Architecture review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

### F1. The "frame time is final" rule is implemented twice, in two classes, and the copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:832–850 (`CameraTask._preciseTimingApplies`, `_settledFrameCount`), 865–904 (`_ExposureEdges`), 1009–1080 (`CameraTaskResult._computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** Whether a frame counts as settled depends on how `_computeFrameTimes()` will derive its time. The change does not reuse that logic. It re-implements it on the task side: `_preciseTimingApplies()` restates the "triggered" test from `frameTimes()`, and `_ExposureEdges` restates the edge detection incrementally. Its docstring says it "uses frameTimes()' edge rule", but the off-edge rules already differ: `_ExposureEdges` uses `exd < -0.5`, while `_computeFrameTimes` uses `exd < 0.5` for `offTimes` (lines 1055–1056). The batch rule lives on `CameraTaskResult` and the incremental rule on `CameraTask`, so neither class owns the whole guarantee that settled frames have their final times. A later change to frame timing in `frameTimes()` (for example a fix to the off-edge rule, a different trigger-mode test, or a new precise-timing case) breaks that guarantee silently. Only a reader who knows the mirror exists would update `_ExposureEdges` and `_preciseTimingApplies` too. The "settled means final" promise in the PR depends on two copies staying in step, and nothing checks that they do.
- **Importance:** 4. The core invariant of the feature for cameras depends on duplicated logic that has already drifted.
- **Action:** fix
- **Solutions:**
  - **F1.1** Give `CameraTaskResult` one shared predicate for "precise timing applies" and one edge-detection helper, with incremental state allowed. `_computeFrameTimes()` and the settled-frame count both call them, so the batch and incremental paths cannot drift apart.
  - **F1.2** At least make `_computeFrameTimes()` call `_preciseTimingApplies()` instead of its own copy of the trigger test. Then fix the `_ExposureEdges` docstring, or the code, so the off-edge rule matches what `frameTimes()` really does.

### F2. Camera `getResult()` falls back to a different object with only a warning, unlike the DAQ tasks, which raise

- **Where:** acq4/devices/Camera/Camera.py:774–785
- **Scope:** in-diff
- **Problem:** The PR's contract (and `ResultAccumulator.getResult`, resultAccumulator.py:163–175) is that a result which cannot be completed as the published partial object is logged as an error and raises. That way a consumer never ends up holding a different object from the one `getResult()` returns. `CameraTask.getResult()` handles the same condition (final frames do not extend the published ones) by logging a warning and building a new `CameraTaskResult`. Docks and analysis modules holding the partial object are then left with an object that is never completed (`isComplete()` stays False) and whose frames differ from the stored ones. The task framework (Manager.Task, TaskRunner) cannot handle this case the same way for every device, because each device type now has its own failure policy. Anyone extending the partial-result framework has to know that cameras are the exception.
- **Importance:** 4. It breaks the cross-device contract the PR states, in the one place where a mismatch can actually happen without being noticed.
- **Action:** fix
- **Solutions:**
  - **F2.1** On a prefix mismatch, log an error and raise as the DAQ path does. Or, if the old behaviour of returning the final frames must be kept, put that policy in one place shared with `ResultAccumulator` instead of in each device.

### F3. Camera settle specs promise live frame updates that only DAQ chunks can drive

- **Where:** acq4/devices/Camera/Camera.py:793–830 (`partialResult`, `settleSpecs`)
- **Scope:** in-diff
- **Problem:** `CameraTask.partialResult()` runs only when a DAQ reader thread emits partials. The camera has no update trigger of its own: its partial cadence is tied to whichever DAQ task happens to be buffering. Even so, `settleSpecs()` reports `frames` as `SettleSpec(0.0, "camera timestamps")` whenever precise timing does not apply. It does this even when the task has no buffered DAQ channels and so will never receive a partial. TaskRunner's `!` report reads these specs to tell users which components will update during the run, so for a camera-only task it says frames will update, which is false. The task knows what drives partials, but the spec cannot say so. Users and maintainers then have to know about this hidden dependency, which the PR mentions only as a "known limit".
- **Importance:** 3. It is a misleading interface rather than a broken one, and the PR already documents that DAQ-less tasks get no partials.
- **Action:** fix
- **Solutions:**
  - **F3.1** In `settleSpecs()`, report `frames` as `SettleSpec(math.inf, "no buffered DAQ channels drive partial results")` when `self.bufferedChannels` is empty.
  - **F3.2** Longer term, have `Manager.Task` decide whether any partial source exists and annotate the specs itself, so that each device does not have to know what drives partials.

### F4. Concurrency on the shared result object relies on tryLock "skip if busy", a different policy from the DAQ path

- **Where:** acq4/devices/Camera/Camera.py:801–816 (`_partialLock.acquire(blocking=False)`), 933–947 (`_updatePartial` with `self.lock.tryLock()`), 951–961 (`_finish` blocking on `self.lock`)
- **Scope:** in-diff
- **Problem:** The camera adds two locks to make in-place mutation safe while consumers may be reading the same object. A partial update is dropped silently if either lock is busy, but `_finish()` waits on `result.lock` with no time limit. The DAQ accumulator uses a single lock and a bounded wait on finish (`_FINISH_LOCK_TIMEOUT`), and raises when that wait runs out. So a consumer holding a camera result's lock, for example while computing `asMetaArray()` on the GUI thread, stalls camera settlement with no record of it and can block `getResult()` indefinitely, where the DAQ path would fail loudly. Every new consumer of `CameraTaskResult` has to know these locking rules, and they differ from the rules for `TaskResultArray`.
- **Importance:** 3. It works today, but it is machinery that consumers and future maintainers must understand, and it differs from the framework's other result type.
- **Action:** ask_human
- **Solutions:**
  - **F4.1** Make `_finish()` acquire `result.lock` with the same bounded timeout and raise policy as `ResultAccumulator`, and record skipped partial updates (for example a counter or a debug log) so a stalled settlement can be diagnosed.
