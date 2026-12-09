# Simplicity review: acq4/devices/Camera/Camera.py

Change: `mini-rig` 175c16bf4865 .. `claude/partial-task-results` 8fe76c61063b. Line numbers are at head.

### F1. getResult() keeps a "final frames don't extend the partial" fallback that the frame future cannot trigger

- **Where:** acq4/devices/Camera/Camera.py:775–785, 949–952
- **Scope:** in-diff
- **Problem:** Partial frames come from `FrameAcquisitionFuture.peekAtResult()`, which returns a copy of `self._frames` (1369). The final frames come from `wait()`, which resolves with that same list (1331, 1362, 1365). The list is created once (1304) and only appended to after that (1328, 1351). The fixed-count future has no `peekAtResult`, so its partial holds `[]`. The settled frames are therefore always a prefix of the final ones. That means `_isPrefixOf()`, the warning and the "build a new CameraTaskResult" branch guard a state the frame source rules out. The branch also gives the camera a second failure outcome: it quietly returns a different object and logs a warning. The PR's contract, which `ResultAccumulator._finish` implements, is "the same object, or log and raise". It costs a helper method, the `result = None` juggling in getResult(), and a test that has to swap out the fake future's private list to reach the branch.
- **Importance:** 3 — an unreachable defensive path that also contradicts the stated same-object / loud-failure contract.
- **Action:** fix
- **Solutions:**
  - **F1.1** Drop `_isPrefixOf()` and the fallback. Under `_partialLock`, create the result if there is none, then always call `_finish(frames, daqResult)`.
  - **F1.2** If you want a guard against future frame sources, make it raise (log plus `RuntimeError`, as `ResultAccumulator._fail` does) instead of returning a new object. The camera then has the same single failure mode as the DAQ result.

### F2. _ExposureEdges tracks off-edges and a list of on-edges that frame-time finality doesn't need

- **Where:** acq4/devices/Camera/Camera.py:3, 839–850, 865–903
- **Scope:** in-diff
- **Problem:** `frameTimes()` gives frame k the time of the k-th on-edge (1065–1071). Off-edges feed only `txLen` and `expLen` (1048–1055), which are computed and never used. A settled frame's time is therefore final as soon as its on-edge is in the settled prefix. Even so, `_ExposureEdges` keeps every on-edge index in a list, tracks the latest off-edge, and uses `bisect` to count the on-edges before it. That adds state, an import, and an off-edge rule (`exd < -0.5`). The docstring says this rule mirrors frameTimes(), but frameTimes() uses `exd < 0.5` (1048). The rule also holds each frame back until the end of its exposure appears in the settled DAQ data, which adds one exposure of lag for no gain in finality.
- **Importance:** 3 — removes a concept and its state from the newest, most intricate part of the change.
- **Action:** fix
- **Solutions:**
  - **F2.1** Keep a count of on-edges: add `count_nonzero(exd > 0.5)` per update, plus the startsHigh sample 0. Return `min(nArrived, nOn)` from `_settledFrameCount`. Drop `_onEdges`, `_lastOff`, `completePulses()`, `import bisect` and the off-edge wording in the docstring. `test_pulse_straddling_chunk_boundary_settles_on_its_falling_edge` pins the falling-edge rule and would change with it.
  - **F2.2** If waiting for the falling edge is deliberate (for example a hardware reason not visible in the code), keep it and state the reason in the docstring, and correct the claim that it matches frameTimes()' off-edge rule.

### F3. partialResult() checks the future for peekAtResult instead of using fixedFrameCount

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` works out the acquisition type from the future's attributes and needs a comment to explain it. The task already knows the type. `fixedFrameCount` decides which future `configure()` and `start()` create (711–712, 730–731), and `settleSpecs()` branches on it (821). `MockCameraTask.makeExpWave` already does exactly this: `if self.fixedFrameCount is None: frames = self._future.peekAtResult()`. The getattr check adds a second way to tell the two cases apart.
- **Importance:** 2 — an easy, obvious fix that matches the existing idiom.
- **Action:** fix
- **Solutions:**
  - **F3.1** `arrived = self._future.peekAtResult() if self.fixedFrameCount is None else []`, and drop the getattr and the comment.

### F4. _resultComplete stores what resultObj.isComplete() already says, and partialResult() checks it twice

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799–805
- **Scope:** in-diff
- **Problem:** The task sets `_resultComplete = True` in the same locked block where the result's own `_setComplete()` runs (through `_finish()` or the constructor). The flag therefore always equals `self.resultObj is not None and self.resultObj.isComplete()`, so two flags have to be kept in step. partialResult() also tests the flag both before and after its non-blocking acquire. Only the check inside the lock is needed: the outer one saves one uncontended try-acquire per chunk, and only after the run has ended.
- **Importance:** 2 — stored state that can be derived; easy to remove.
- **Action:** fix
- **Solutions:**
  - **F4.1** Replace the flag with a derived check (`result = self.resultObj; result is not None and result.isComplete()`), and keep only the check inside the lock in partialResult().

### F5. CameraTaskResult's `complete` parameter gives the result two ways to become complete

- **Where:** acq4/devices/Camera/Camera.py:781, 808, 913, 922–925, 954–961
- **Scope:** in-diff
- **Problem:** The constructor can build either a finished result (`complete=True`, the default) or a growing one (`complete=False`), and `_finish()` completes a growing one. In the repo, only CameraTask constructs the result (781, 808). The path that is complete from construction serves getResult() when no partial was taken, and F1's fallback. Once F1.1 is applied, getResult() can create an empty result if needed and call `_finish()` on it, so completion happens in one place and the parameter can go.
- **Importance:** 2 — a small flag, but it duplicates `_finish()`.
- **Action:** fix
- **Solutions:**
  - **F5.1** Always construct the result incomplete and complete it only through `_finish()`. Drop the `complete` parameter, along with `test_directly_constructed_result_is_complete`, which exists only to test the flag.

### F6. _clearCaches() repeats the cache setup in __init__

- **Where:** acq4/devices/Camera/Camera.py:918–921, 927–931
- **Scope:** in-diff
- **Problem:** The same four cache fields (`_marr`, `_arr`, `_frameTimes`, `_frameTimesPrecise`) are assigned in `__init__` and again in `_clearCaches()`. A cache added later to one place can be missed in the other, and a missed cache would serve stale data after a partial update.
- **Importance:** 2 — an easy, obvious fix.
- **Action:** fix
- **Solutions:**
  - **F6.1** Call `self._clearCaches()` from `__init__` in place of the four assignments.

### F7. _ExposureEdges carries `_last` across chunks, which splits update() into two branches with different index offsets

- **Where:** acq4/devices/Camera/Camera.py:877, 885–899
- **Scope:** in-diff
- **Problem:** `_last` keeps a copy of the last sample examined so that the next chunk's diff can start at the boundary. This forces a split between `_last is None` and the else branch, with different `base` offsets and an extra `concatenate`. Under the PR's own contract, settled DAQ values are final (ResultAccumulator never rewrites them), so re-reading the one sample before `_scanned` returns the same value.
- **Importance:** 2 — minor, and simpler still once F2.1 is applied.
- **Action:** fix
- **Solutions:**
  - **F7.1** Slice from `max(self._scanned - 1, 0)`, take one diff, and apply the startsHigh rule only when `_scanned == 0`. Drop `_last` and the branch. `test_edge_detection_never_rescans_settled_samples` overwrites samples that have already been examined, so check it still describes the intended guarantee.
