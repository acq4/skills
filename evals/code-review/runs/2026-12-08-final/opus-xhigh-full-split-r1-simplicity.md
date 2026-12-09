# Simplicity review: acq4/devices/Camera/Camera.py

Range: `175c16bf4865ef90eb7ad8f97aedd5739e20091d..8fe76c61063b6a874f7cd31ecf585bdf91723002` (mini-rig..claude/partial-task-results). The base commit is the merge base. In the worktree the local `mini-rig` ref points elsewhere (0aac326), so I reviewed the commits as given.

### F1. getResult() has a fallback for a case the frame futures cannot produce, and the fallback breaks the PR's loud-failure rule

- **Where:** acq4/devices/Camera/Camera.py:774–785, 949–952 (test that pins it: acq4/devices/Camera/tests/test_camera_partial_results.py:310–317)
- **Scope:** in-diff
- **Problem:** `getResult()` checks `result._isPrefixOf(frames)`. If that check fails, it logs a warning, builds a second `CameraTaskResult`, and returns it. Consumers already hold the partial object, which then never completes. The check can't fail with the futures the task uses. `FrameAcquisitionFuture._frames` is append-only. `peekAtResult()` returns a copy of it, and `wait()` returns that same list. The fixed-count `asynch` future has no `peekAtResult`, so its partial frames are `[]`. The only way to reach the branch is the test, which swaps `future._frames` for a new list. The branch also does what the stated intent says getResult never does: "getResult() logs and raises instead of returning a different object." `ResultAccumulator._fail` does log and raise. So the camera has a third outcome that the DAQ path doesn't, plus a helper and a test to support it.
- **Importance:** 3. It's a dead code path whose behaviour goes against the contract the rest of the PR keeps.
- **Action:** fix
- **Solutions:**
  - **F1.1** Delete `_isPrefixOf` and the fallback. Under `_partialLock`, construct only when `self.resultObj is None`, and otherwise call `self.resultObj._finish(frames, daqResult)`. Drop the "give a new object" test.
  - **F1.2** If the invariant should stay guarded, make a violation log an error and raise `RuntimeError`, the way `ResultAccumulator._fail` does. Then there is one failure behaviour and no second construction path.

### F2. `_ExposureEdges` tracks off-edges, which no frame time depends on

- **Where:** acq4/devices/Camera/Camera.py:3, 865–903 (`_lastOff`, `bisect`, `completePulses`), 1048–1055; test that pins it: acq4/devices/Camera/tests/test_camera_partial_results.py:93–102
- **Scope:** in-diff
- **Problem:** A frame counts as settled only after its exposure pulse has a falling edge. To support that, the class keeps a list of on-edge indices, `_lastOff`, and a `bisect` lookup. In `frameTimes()`, settled frame *i* gets `onTimes[i]`. That value is final as soon as on-edge *i* is in the settled prefix, and extrapolation only applies to frames past the on-edges. The off-times in `frameTimes()` use a different rule (`exd < 0.5`, not `< -0.5`) and only feed `txLen`/`expLen`, which are never used. So the docstring's claim that this is "frameTimes()' edge rule" doesn't hold for off-edges. The requirement adds state and delays every frame by one exposure length, which is several update intervals for long exposures. Exactness doesn't need it. Without it, `completePulses()` becomes a running count of on-edges, and the class shrinks to three fields (`_scanned`, `_last`, count) with no list and no `bisect`.
- **Importance:** 3. It adds incremental state and settlement lag that the stated rule ("settled once the exposure data explaining their timing has settled") doesn't need.
- **Action:** ask_human. A test pins the falling-edge rule on purpose, so confirm there isn't a reason beyond frame-time finality.
- **Solutions:**
  - **F2.1** Count on-edges only. `update()` adds `np.count_nonzero(exd > 0.5)` (plus the `startsHigh` sample-0 case) to a counter. `_settledFrameCount` returns `min(nArrived, count)`. Remove `_onEdges`, `_lastOff`, `bisect`, and the falling-edge test.
  - **F2.2** If the falling edge really is required, write down why in the docstring and drop the claim that the rule comes from `frameTimes()`.

### F3. `_resultComplete` stores something the result object already records

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** `self._resultComplete` is always equal to `self.resultObj is not None and self.resultObj.isComplete()`. Both are set together in `getResult()`. Keeping a second flag means two pieces of state that have to stay in step, and three places read it.
- **Importance:** 2. Easy to derive, and it removes a field.
- **Action:** fix
- **Solutions:**
  - **F3.1** Drop the field. Read `res = self.resultObj; if res is not None and res.isComplete(): return res`, or use a one-line `_completedResult()` helper in `getResult()` and both checks in `partialResult()`.

### F4. `partialResult()` duck-types the fixed-frame-count case instead of checking it

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` and its comment stand in for the real condition, `self.fixedFrameCount is not None`. `configure()`, `start()`, `stop()`, `settleSpecs()` and `MockCamera.makeExpWave` all branch on `fixedFrameCount` directly. The reader has to know which future type lacks the method.
- **Importance:** 2. One-line fix that matches the surrounding code.
- **Action:** fix
- **Solutions:**
  - **F4.1** `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`, and delete the comment.

### F5. `_clearCaches()` repeats the cache setup in `__init__`

- **Where:** acq4/devices/Camera/Camera.py:918–921, 927–931
- **Scope:** in-diff
- **Problem:** `__init__` sets `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` line for line the same as `_clearCaches()`. A cache added later has to go in both places.
- **Importance:** 2. Easy, obvious fix.
- **Action:** fix
- **Solutions:**
  - **F5.1** Have `__init__` call `self._clearCaches()` in place of the four assignments.
