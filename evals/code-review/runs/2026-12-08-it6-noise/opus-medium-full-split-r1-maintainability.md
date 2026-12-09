# Maintainability review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

### F1. `_ExposureEdges` docstring claims to use `frameTimes()`'s edge rule, but the off-edge rules differ

- **Where:** acq4/devices/Camera/Camera.py:865–871 (`_ExposureEdges` docstring), 878–898 (`update`), 1046–1047 (`_computeFrameTimes` off-edge detection)
- **Scope:** in-diff
- **Problem:** The docstring says the class "Uses CameraTaskResult.frameTimes()' edge rule" and defines an off-edge as "less by more than 0.5". `_ExposureEdges.update` does use `exd < -0.5`. `_computeFrameTimes` uses `np.argwhere(exd < 0.5)`, which matches every sample that is not a rising edge, flat samples included. So the claimed equivalence does not hold. Partial settlement (how many frames count as settled) and final frame timing now encode the exposure rule twice, in two shapes, and the comment says they are the same. Someone debugging frame times or settled-frame counts will trust the comment and assume the two cannot disagree. Someone fixing either copy has nothing that tells them to update the other, and no test pins the two together. The same split shows up in `_preciseTimingApplies` (829–835): its docstring says "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel", but it re-derives that condition from `bufferedChannels` and `camCmd`, while `_computeFrameTimes` decides from `daqResult.hasColumn` and `len(onTimes) > 0`.
- **Importance:** 4. The comment asserts a correspondence that is false, and it sits on the logic that decides when frames are final.
- **Action:** fix
- **Solutions:**
  - **F1.1** Pull the edge rule into one helper (on-edge indices and off-edge indices from an int32 exposure trace) and call it from both `_ExposureEdges` and `_computeFrameTimes`. Whether `frameTimes()` should keep `exd < 0.5` is a separate correctness question, so ask a human before changing final timing.
  - **F1.2** At minimum, fix the docstring so it states the actual difference and why it is acceptable, and add a test showing that `completePulses()` agrees with the frame count `frameTimes()` treats as having exposure pulses.

### F2. When final frames do not extend the partial result, `getResult()` swaps in a new object and only logs a warning

- **Where:** acq4/devices/Camera/Camera.py:775–785
- **Scope:** in-diff
- **Problem:** If `_isPrefixOf(frames)` fails, `getResult()` logs "returning a new object" and builds a fresh `CameraTaskResult`. The object already handed out through `partialResult()` is never finished: its `isComplete()` stays False and its `frames()` stays at the partial count. The stated intent says the opposite: "getResult() logs and raises instead of returning a different object", and "The partial result *is* the final result." A dock or analysis module that kept the partial object sees a result that never completes and has no error to follow. Someone reading the PR description would expect this path to raise and would not look here. The warning is the only trace, and it does not say which device task or how many frames differed.
- **Importance:** 4. This is a quiet fallback that breaks the stated invariant, and it leaves an object behind that consumers hold but that never completes.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Make the camera follow the documented DAQ behaviour: log and raise, so a mismatch fails loudly.
  - **F2.2** If returning a fresh object is intended for cameras, record that on the result (for example `info()['partialsFailed']`), mark the abandoned partial object complete or failed, and document the exception to the "same object" rule in `getResult()`'s docstring.

### F3. `partialResult()` uses duck typing on the future to detect fixed-count acquisitions, while `settleSpecs()` checks `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:809–811, 818–819
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` stands in for "this is a fixed-count acquisition". Only the comment ("fixed-count acquisitions deliver their frames only at the end") links the two. `settleSpecs()` states the same condition directly as `self.fixedFrameCount is not None`. A reader has to know that `asynch(...)` futures lack `peekAtResult` while `acquireFrames` futures have it. If someone later adds `peekAtResult` to the generic future, or swaps the fixed-count path's future type, partials and settle specs disagree without any warning.
- **Importance:** 2. It is easy to read wrongly, and the fix is simple.
- **Action:** fix
- **Solutions:**
  - **F3.1** Branch on `self.fixedFrameCount is not None` (and return no frames), the same test `settleSpecs()` uses, and call `self._future.peekAtResult()` directly otherwise.

### F4. `_updatePartial`'s docstring says the new frames "extend" the current ones, but nothing checks that, and shorter lists are silently ignored

- **Where:** acq4/devices/Camera/Camera.py:933–946
- **Scope:** in-diff
- **Problem:** The docstring states "Replace the settled frames with *frames*, which extend them". The code only compares lengths. A non-extending list of greater length replaces the settled frames, and a shorter list is dropped without a trace. The lock-contention skip (`tryLock` fails, so return) is also silent, which makes a partial look stale with no explanation. Someone debugging "settled frames changed underneath me" or "partial frames stopped advancing" will take the docstring as a guarantee that nothing enforces.
- **Importance:** 2. The docstring claims something nothing checks.
- **Action:** fix
- **Solutions:**
  - **F4.1** Reword the docstring to say the caller guarantees the extension and that shorter lists are ignored. Alternatively, reuse `_isPrefixOf` as an assertion so a violation shows up in the logs.

### F5. `partialResult()` can return None, or a stale object, for reasons its docstring does not mention

- **Where:** acq4/devices/Camera/Camera.py:793–816
- **Scope:** in-diff
- **Problem:** The docstring says it "Returns None before the frame acquisition exists". It also returns `self.resultObj` without updating it whenever `_partialLock` is busy (`acquire(blocking=False)` fails). That can be None if the first partial and `getResult()` race, and otherwise it is an un-refreshed object. A consumer who sees None or no progress will read the docstring and conclude the acquisition has not started.
- **Importance:** 2. The docstring is misleading about when None comes back, and the fix is a one-line docstring change.
- **Action:** fix
- **Solutions:**
  - **F5.1** Add to the docstring: "If another thread is updating or completing the result, returns the current object (possibly None) without updating it."
