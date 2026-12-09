# Simplicity review: acq4/devices/Camera/Camera.py

Change: `mini-rig` (175c16bf) .. `claude/partial-task-results` (8fe76c61), scoped to `acq4/devices/Camera/Camera.py`. Line numbers are in the head version.

### F1. The frame-time rules from `frameTimes()` are copied into a second, incremental implementation, and the copy has already drifted

- **Where:** acq4/devices/Camera/Camera.py:831–851 (`_preciseTimingApplies`, `_settledFrameCount`), 865–903 (`_ExposureEdges`), 1036–1061 (`_computeFrameTimes` edge detection and trigger-mode test)
- **Scope:** in-diff
- **Problem:** Deciding which frames are settled means answering two questions that `_computeFrameTimes()` already answers: when does the exposure channel set the frame times (the trigger-mode / `triggerProtocol` test), and where are the on- and off-edges. The change answers both again. `_preciseTimingApplies()` restates the trigger-mode condition, with the logic inverted relative to the `== "Normal" and not triggerProtocol` branch at 1058–1059. `_ExposureEdges` (about 40 lines, plus the `bisect` import and the cached `self._exposureEdges` state on the task) re-implements the edge rule incrementally, and its docstring promises to match "CameraTaskResult.frameTimes()' edge rule". It doesn't match. `_ExposureEdges` treats an off-edge as `exd < -0.5` (line 895), but `frameTimes()` uses `exd < 0.5` (line 1048), which counts every sample that isn't a rising edge. The two copies drifted within the same commit, so the docstring's claim is false, and the next edit to either side will widen the gap. For every frame-timing change, a maintainer now has to keep three places in agreement and figure out which one is authoritative.
- **Importance:** 3. Duplicated domain logic that has already diverged, and its comment claims an equivalence that isn't true.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the edge detection into one module-level helper, e.g. `_exposureEdgeIndices(ex, startsHigh) -> (onInds, offInds)`, and move the "exposure sets the frame times" test into one method used by both `frameTimes()` and `settleSpecs()`/`_settledFrameCount()`. `_settledFrameCount` then calls the helper on the settled prefix `data[row, :nSettled]`. This deletes `_ExposureEdges`, `bisect`, `_exposureEdges` and the "uses frameTimes()' rule" docstring. Rescanning the prefix costs O(samples) per partial, which is negligible at typical exposure-channel rates (10 kHz × 10 s × 200 partials ≈ 2·10⁸ int ops in total, spread over the run).
  - **F1.2** If profiling shows the rescan matters for long, fast records, keep an incremental wrapper but have it call the shared helper on each new slice, carrying one sample of overlap. The rule then still lives in one place.

### F2. The final-result path keeps a defensive "frames are not a prefix" fallback the code can't reach, and it goes against the PR's own "loud failures" policy

- **Where:** acq4/devices/Camera/Camera.py:774–785 (`getResult`), 949–952 (`_isPrefixOf`), 913–925 (`complete=` constructor flag)
- **Scope:** in-diff
- **Problem:** Partial frames are always `self._future.peekAtResult()[:n]`, which is a slice of the future's `_frames` list. That list is only ever appended to (`_monitorAcquisition`, `_resolveOnStop`, lines 1326–1366), and `wait()` resolves to that same list. Fixed-count futures have no peek, so their partial frames are `[]`. So the partial frames are always a prefix of the final frames, by object identity. The `_isPrefixOf` check, the warning, and the "build a fresh `CameraTaskResult`" branch protect against a state that can't occur, and no test exercises them. The branch is also the opposite of the stated intent ("`getResult()` logs and raises instead of returning a different object"): here it warns and returns a different object, which silently breaks consumers holding the partial. The second branch is also the main reason the constructor needs its `complete=True/False` mode flag.
- **Importance:** 3. Dead defensive code that adds a second construction mode and a policy exception.
- **Action:** fix
- **Solutions:**
  - **F2.1** Drop `_isPrefixOf` and the fallback. In `getResult`, create the result if none exists yet (`CameraTaskResult(self, [], daqResult)`, incomplete), then always call `result._finish(frames, daqResult)`. The constructor no longer needs `complete=`. Tests that build finished results can call `_finish`, or use a small test helper.
  - **F2.2** If the check is still wanted as a tripwire, make it a raise (log and raise `RuntimeError`) to match the DAQ accumulator's `_fail`. That still removes the second construction path.

### F3. `_resultComplete` stores state that `resultObj.isComplete()` already provides

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** `_resultComplete` is set to True in exactly one place, at the same moment `resultObj` becomes a complete `CameraTaskResult` (either constructed complete or `_finish`ed, which calls `_setComplete()`). So it always equals `self.resultObj is not None and self.resultObj.isComplete()`. A second flag means two sources of truth that every future edit must keep in step.
- **Importance:** 2. Easy removal of redundant stored state.
- **Action:** fix
- **Solutions:**
  - **F3.1** Replace the flag with a small `_isFinished()` that returns `self.resultObj is not None and self.resultObj.isComplete()`, and delete the attribute.

### F4. Duck-typed `getattr(self._future, "peekAtResult", None)` stands in for the fixed-frame-count condition

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** The comment says the real condition: fixed-count acquisitions deliver their frames only at the end. The code instead tests whether the future object happens to have a `peekAtResult` attribute. `settleSpecs()` (line 820) branches on `self.fixedFrameCount is not None` for the same fact. So the same decision is expressed two ways, and the duck-typed version silently changes behaviour if the fixed-count future ever gains a peek method.
- **Importance:** 2. An easy, obvious fix that also makes the comment unnecessary.
- **Action:** fix
- **Solutions:**
  - **F4.1** `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()` and drop the comment.

### F5. `__init__` repeats the cache resets that `_clearCaches()` now owns

- **Where:** acq4/devices/Camera/Camera.py:917–921, 927–931
- **Scope:** in-diff
- **Problem:** The diff adds `_clearCaches()`, but the constructor still initializes the same four attributes by hand. Adding a fifth cache later would mean updating both places.
- **Importance:** 2. Trivial deduplication.
- **Action:** fix
- **Solutions:**
  - **F5.1** Replace the four assignments in `__init__` with `self._clearCaches()`.
