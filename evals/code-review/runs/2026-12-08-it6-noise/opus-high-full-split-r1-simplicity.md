# Simplicity review: acq4/devices/Camera/Camera.py

Range: mini-rig 175c16bf..claude/partial-task-results 8fe76c61. Lens: simplicity. Line numbers are for the head commit.

### F1. The partial-settlement code keeps its own copy of the exposure-edge rule, and the two copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:865–903 (`_ExposureEdges`), 1037–1049 (`_computeFrameTimes` edge extraction)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements the on/off edge detection from `frameTimes()` as a stateful class (scan cursor, last sample, on-edge list, last off-edge), roughly 40 lines. Its docstring says it "uses CameraTaskResult.frameTimes()' edge rule". That holds for on-edges (`exd > 0.5`), but not for off-edges: `frameTimes` uses `exd < 0.5` (line 1048), while `_ExposureEdges` uses `exd < -0.5` (line 895). Today this does no harm, because `frameTimes` only uses `offTimes` for `txLen`/`expLen`, and nothing reads either value. Still, the claim is false, and anyone who changes one copy has no way of knowing the other exists. Which frames count as settled depends on this rule matching the one that assigns frame times. Two hand-synced copies is the fragile way to get that.
- **Importance:** 3. The duplicated rule is what decides whether a frame is settled, the copies have already drifted, and the docstring claims they match.
- **Action:** fix
- **Solutions:**
  - **F1.1** Extract one module-level helper, e.g. `_exposureEdgeIndices(ex) -> (onInds, offInds)`, holding the threshold rule (and the `startsHigh` first-sample case). Have `_computeFrameTimes` and `_ExposureEdges.update` both call it, `update` on `[last] + newSamples`. Fix the docstring to state the off-edge rule that is actually shared.
  - **F1.2** If the exposure channel's sample counts are modest, drop the incremental class. On each partial, `_settledFrameCount` calls the shared helper on the settled exposure prefix. That removes `_ExposureEdges`, `self._exposureEdges`, the cached row index and the `bisect` import, at an O(settled samples) cost per partial.

### F2. getResult() keeps a fallback branch for a state the frame future can't produce, and the branch contradicts the stated "raise, don't return a different object" contract

- **Where:** acq4/devices/Camera/Camera.py:776–784 (`getResult`), 949–952 (`_isPrefixOf`)
- **Scope:** in-diff
- **Problem:** `getResult` checks that the partial's frames are a prefix of the final frames. If they are not, it logs a warning and builds a new `CameraTaskResult`. `FrameAcquisitionFuture` only appends to `self._frames` and resolves with that same list (lines 1278–1370). `partialResult` takes `peekAtResult()[:n]` from the same future, so the prefix always holds. The fixed-count future gives partials no frames, so it holds there too. Only a test reaches the branch, by assigning a fresh list to `FakeFuture._frames` (test_camera_partial_results.py:310). The branch costs `_isPrefixOf`, a second construction path, and a "returns the same object" guarantee that is not always true. The PR description says `getResult()` "logs and raises instead of returning a different object" in this kind of case. This branch silently does the opposite.
- **Importance:** 3. It is dead defensive code, and it carries its own behaviour that conflicts with the stated contract.
- **Action:** fix
- **Solutions:**
  - **F2.1** Delete the prefix check and `_isPrefixOf`, and always `_finish` the existing result when there is one. Drop or rewrite the test that mutates the fake's list.
  - **F2.2** If the check is kept as an invariant guard, make it raise (matching DAQ results and the PR's "loud failures") instead of quietly returning a different object.

### F3. `_preciseTimingApplies` re-states the trigger condition that `frameTimes()` still tests inline

- **Where:** acq4/devices/Camera/Camera.py:831–837, 1057–1063
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` is meant to answer "will `frameTimes()` take frame times from the exposure channel?" It does that with a copy of the `triggerMode != "Normal" or triggerProtocol` test, while `_computeFrameTimes` keeps its own inverted copy (`triggerMode == "Normal" and not triggerProtocol` → `pass`). Settlement and the frame-time computation have to agree on this, and right now only code review keeps them in step.
- **Importance:** 2. It is a small duplicated predicate, and the fix is easy and obvious.
- **Action:** fix
- **Solutions:**
  - **F3.1** Have `_computeFrameTimes` branch on `self._task._preciseTimingApplies()` (it already reads `self._task.camCmd`). The condition then lives in one place.

### F4. `_resultComplete` stores what `resultObj.isComplete()` already says

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** `CameraTask._resultComplete` is set in the same critical section where `resultObj` becomes complete (through the constructor or `_finish`). It is true exactly when `self.resultObj is not None and self.resultObj.isComplete()`. Keeping a second flag means two pieces of state must change together.
- **Importance:** 2. It is redundant state with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Replace the field with a small `_isFinished()` (or inline `self.resultObj is not None and self.resultObj.isComplete()`) and delete the flag.

### F5. partialResult() duck-types the future with getattr instead of branching on the known condition

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` stands in for "this is a fixed-frame-count acquisition". The task already knows that from `self.fixedFrameCount`, and `settleSpecs` branches on exactly that. Probing for an attribute hides the real reason, so a reader needs the comment to understand it.
- **Importance:** 2. It is minor indirection with an obvious fix.
- **Action:** fix
- **Solutions:**
  - **F5.1** `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`, and drop the comment.

### F6. `_clearCaches` duplicates the cache initialisation in `__init__`

- **Where:** acq4/devices/Camera/Camera.py:918–921, 927–931
- **Scope:** in-diff
- **Problem:** `__init__` and `_clearCaches` each set the same four fields (`_marr`, `_arr`, `_frameTimes`, `_frameTimesPrecise`). A cache added later has to be added in both places.
- **Importance:** 2. It is a trivial, obvious fix.
- **Action:** fix
- **Solutions:**
  - **F6.1** Call `self._clearCaches()` from `__init__` in place of the four assignments.

### F7. `frameTimes()` is now a one-line wrapper around `_computeFrameTimes()`, which nothing else calls

- **Where:** acq4/devices/Camera/Camera.py:1008–1013
- **Scope:** in-diff
- **Problem:** The split only exists to wrap the body in `with self.lock:` without re-indenting it. `_computeFrameTimes` has no other caller, so the extra method adds a hop and nothing else.
- **Importance:** 1. Fine to notice. It costs one extra method name.
- **Action:** ignore
- **Solutions:**
  - **F7.1** Put the body back inside `frameTimes()` under `with self.lock:`.
