# Bugs review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

### F1. A mismatch between partial and final frames is logged and a new object returned, not raised

- **Where:** acq4/devices/Camera/Camera.py:774–785
- **Scope:** in-diff
- **Problem:** When the partial result's frames are not a prefix of the final frames, `CameraTask.getResult()` logs a warning, builds a fresh `CameraTaskResult`, and returns it. The stated intent says the opposite: "If settled values, layout or dtype disagree with the final data ... `getResult()` logs and raises instead of returning a different object", and `ResultAccumulator._finish` does raise in the same situation. Every consumer that kept the partial object (TaskRunner docks, analysis modules, programmatic handlers that were told "the partial result *is* the final result") is left holding an object that never completes: `isComplete()` stays False and `settlement()['frames']` stays at its last partial value. Frames those consumers already showed as settled may also be missing from, or different in, what gets stored. The camera is the one device where this contract fails quietly.
- **Importance:** 3. The prefix property normally holds, because the future only appends to its list, so this is unlikely to trigger. When it does, it silently breaks the API's central promise.
- **Action:** fix
- **Solutions:**
  - **F1.1** Log an error and raise `RuntimeError` here, as `ResultAccumulator._fail` does, instead of substituting a new object.

### F2. A DAQ getResult failure skips the camera's restore and the future's stop

- **Where:** acq4/devices/Camera/Camera.py:764–791
- **Scope:** in-diff
- **Problem:** `getResult()` first calls `DAQGenericTask.getResult(self)`. This PR adds deliberate raise paths to that call: settled values differ, layout mismatch, or a chunk listener holds the lock for more than 2 s. When it raises, the rest of the camera `getResult()` is skipped:
  - `self._future.stop()` never runs.
  - The camera stop/restart block (`_dev_needs_restart or not _dev_was_running`) never runs, so a camera that was not running before the task keeps running. A camera that was running in free-run mode and was restarted for the task is not restarted in its original mode.
  - `_resultComplete` stays False, so a retry fails the same way.
  
  The exception path existed before, but the PR makes it an expected outcome ("loud failures"). The camera then stays in task state after the error.
- **Importance:** 3. A new expected error path leaves hardware in the wrong state.
- **Action:** fix
- **Solutions:**
  - **F2.1** Run the frame collection and device restore in a `try/finally` around the DAQ `getResult()`, then re-raise the DAQ error.

### F3. Partial results with a single exposure pulse make frameTimes() emit numpy RuntimeWarnings

- **Where:** acq4/devices/Camera/Camera.py:1056–1068 (frameTimes, reached through `_updatePartial` partial objects at 933–946)
- **Scope:** in-diff
- **Problem:** The settled frame count is capped at `completePulses()`, and the unsettled tail of the DAQ row is zeros. So the first partials that hold any frames typically have one settled frame and one detected on-edge. For that input, `frameTimes()` / `asMetaArray()` hit two numpy warnings:
  - `expLen = (offTimes[1:1] - onTimes[1:...]).mean()` gives "Mean of empty slice" and "invalid value encountered in scalar divide".
  - The `framePeriod = (times[-1]-times[0])/(len(times)-1)` fallback divides 0 by 0.
  
  I confirmed both warnings with numpy in the acq4-torch env. A final result rarely has only one frame, so these warnings are new noise that appears whenever an analysis module or handler asks a partial result for frame times or the MetaArray. The values are unaffected (`expLen` is unused and the loop over extra frames is empty), but the output is no longer clean.
- **Importance:** 2. Noise rather than wrong data, but it shows up on every early partial a consumer inspects.
- **Action:** fix
- **Solutions:**
  - **F3.1** Guard `framePeriod` with `len(times) > 1`, and drop the unused `txLen`/`expLen` computation, or guard it on non-empty slices.

### F4. getResult can block indefinitely on the result lock while holding _partialLock

- **Where:** acq4/devices/Camera/Camera.py:775–785, 952–959
- **Scope:** in-diff
- **Problem:** `getResult()` takes `_partialLock` and then calls `result._finish()`, which does a blocking `with self.lock` on the `CameraTaskResult`. The same object is handed to partial consumers, which may hold `result.lock` through `asMetaArray()` / `frameTimes()` on the GUI thread or another thread. `ResultAccumulator` bounds this wait at `_FINISH_LOCK_TIMEOUT` and raises, which matches the stated "a chunk listener holds the result too long → `getResult()` logs and raises". The camera has no bound and waits as long as the consumer holds the lock. A consumer that holds the lock while waiting on the task would deadlock.
- **Importance:** 2. Needs a consumer that holds the lock for a long time, but it departs from the stated contract.
- **Action:** fix
- **Solutions:**
  - **F4.1** Use `self.lock.tryLock(timeout_ms)` in `_finish`, and log and raise on timeout, matching `ResultAccumulator`.

### F5. The _ExposureEdges docstring misstates frameTimes()' off-edge rule

- **Where:** acq4/devices/Camera/Camera.py:865–871, 1046
- **Scope:** in-diff
- **Problem:** The docstring says `_ExposureEdges` "uses CameraTaskResult.frameTimes()' edge rule: ... (an off-edge, less by more than 0.5)". `frameTimes()` actually detects off-edges with `exd < 0.5`, which matches nearly every sample, not `exd < -0.5`. The on-edge rules match, and frame times depend only on on-edges, so settlement is still correct. But a reader will trust the claim that the two rules are identical, and may rely on it when changing either function.
- **Importance:** 2. An inaccurate rationale comment next to delicate equivalence logic.
- **Action:** fix
- **Solutions:**
  - **F5.1** Change the docstring to say that only the on-edge rule matches `frameTimes()`, and that off-edges here are true falling edges, used only to decide when a pulse is complete.
