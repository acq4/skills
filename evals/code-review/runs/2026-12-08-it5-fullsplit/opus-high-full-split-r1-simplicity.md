# Simplicity review: acq4/devices/Camera/Camera.py

Range: mini-rig 175c16bf..claude/partial-task-results 8fe76c61. Lens: simplicity (assume it works). Line numbers are at head.

### F1. getResult() keeps a fallback for "final frames do not extend the partial", which can't happen

- **Where:** acq4/devices/Camera/Camera.py:775–785, 949–952
- **Scope:** in-diff
- **Problem:** `getResult()` calls `resultObj._isPrefixOf(frames)`. If that fails, it logs a warning, throws away the partial object and builds a new `CameraTaskResult`. The check can never fail. `FrameAcquisitionFuture._frames` is append-only: `peekAtResult()` returns `self._frames[:]`, and `_resolveOnStop` / `resolve(self._frames)` return that same list after more appends. `_updatePartial` only ever takes a longer prefix of what `peekAtResult()` returned, so the final frames always extend the partial frames, object for object. The fixed-count path never builds partial frames at all (F5). That leaves a dead method, a dead branch, and a second construction path in `getResult()`. The branch also does the opposite of the stated intent. The intent says a mismatch between partial and final data makes `getResult()` log and raise "instead of returning a different object", and `DAQGenericTask`'s accumulator does exactly that (`_fail`). This branch quietly returns a different object, so the camera's one guard against a mismatch contradicts the contract it is meant to uphold.
- **Importance:** 3: dead defensive code whose only behaviour, if it ever ran, would break the PR's own "same object" contract.
- **Action:** fix
- **Solutions:**
  - **F1.1** Delete `_isPrefixOf` and the fallback. The body becomes `if self.resultObj is None: self.resultObj = CameraTaskResult(self, frames, daqResult) else: self.resultObj._finish(frames, daqResult)`.
  - **F1.2** If a guard is still wanted, raise there (as the DAQ accumulator's `_fail` does) instead of warning and building a new object.

### F2. The off-edge rule `_ExposureEdges` says it copies from frameTimes() is not the rule frameTimes() uses

- **Where:** acq4/devices/Camera/Camera.py:868–870, 895 (`exd < -0.5`); 1048 (`np.argwhere(exd < 0.5)` in `_computeFrameTimes`)
- **Scope:** in-diff (docstring and rule), outside-diff (frameTimes' rule)
- **Problem:** The class re-implements the exposure edge rule instead of sharing it, and its docstring says it uses "CameraTaskResult.frameTimes()' edge rule ... an off-edge, less by more than 0.5". frameTimes() actually counts every sample whose diff is `< 0.5` as an off-edge, which includes flat samples. So the two copies have already drifted apart, and the comment states as fact something that isn't true. A later reader who trusts it will think settled-frame counting and frame timing use one rule. The new rule (`< -0.5`) is the stricter, sensible one, and frameTimes' `< 0.5` looks like an old bug. Fixing frameTimes would change stored `offTimes` and so `txLen`/`expLen` (they are computed but currently unused), which is a separate decision.
- **Importance:** 3: duplicated logic with a false claim that it matches, in code the "settled means final" guarantee relies on.
- **Action:** fix
- **Solutions:**
  - **F2.1** Change the docstring to state the rule as its own (on-edge: rise > 0.5; off-edge: fall > 0.5), and drop the claim that it matches frameTimes().
  - **F2.2** Log frameTimes' `exd < 0.5` off-edge rule as a separate issue. If it gets fixed, pull one `_exposureEdgeIndices(ex, startsHigh)` helper out and use it in both places, so the rule lives in one spot.

### F3. `_resultComplete` stores state the result object already has

- **Where:** acq4/devices/Camera/Camera.py:630–631, 766, 786, 799–805
- **Scope:** in-diff
- **Problem:** `CameraTask._resultComplete` is always equal to `self.resultObj is not None and self.resultObj.isComplete()`. Both are set in the same `with self._partialLock` block in `getResult()`: either through `_finish()` → `_setComplete()`, or by building a complete object. That is two flags to keep in step for one fact, plus a separate attribute to set up in `__init__`.
- **Importance:** 2: small redundant state; the fix is easy and obvious.
- **Action:** fix
- **Solutions:**
  - **F3.1** Remove the attribute and add `def _isFinished(self): return self.resultObj is not None and self.resultObj.isComplete()`, or test `isComplete()` inline at the three sites.

### F4. `_ExposureEdges.update` has two branches for the first chunk where one seed value would do

- **Where:** acq4/devices/Camera/Camera.py:881–899
- **Scope:** in-diff
- **Problem:** `update()` handles the first chunk separately: the special on-edge at sample 0, `exd = ex[1:] - ex[:-1]` and `base = scanned + 1`. Later chunks use the other branch: prepend `_last`, `np.diff` and `base = scanned`. The two paths compute the same thing with different offsets, so the off-by-one has to be right twice. Seed the previous sample instead: `prev = 0 if (self._startsHigh and ex[0] > 0.5) else ex[0]` on the first call, then always run the prepend path. That gives exactly the same edges (a rise at 0 only under the `startsHigh` rule, otherwise a zero diff) and removes the `_last is None` branch and the `base` bookkeeping. Option two: drop the incremental state and recount from the settled prefix each partial (`data[row, :nSettled]`, about 6 stateless lines). That is O(n) per partial, so whether it is cheap enough for long, fast-sampled records at 10 ms updates on the reader thread is a judgement call. The single-branch incremental version has no such cost.
- **Importance:** 2: extra branching in a small helper; easy fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Seed `_last` on the first call as above and keep only the prepend-and-diff path.
  - **F4.2** Replace the class with a stateless `_completeExposurePulses(row, startsHigh)` that rescans the settled prefix, if the per-partial cost is acceptable.

### F5. `getattr(self._future, "peekAtResult", None)` stands in for a check on `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** The real condition is "fixed-count acquisitions use the `asynch(...)` future, which has no `peekAtResult`". The code expresses that by probing the future's type at run time. A reader has to work out which futures lack the method. Any future type that gains or loses the method silently changes behaviour, and test fakes have to copy the method's absence (`camera_fakes.py` has a fake "no peekAtResult()" future for this). `settleSpecs()` already branches on `self.fixedFrameCount` for the same fact.
- **Importance:** 2: hidden condition; explicit replacement is one line.
- **Action:** fix
- **Solutions:**
  - **F5.1** `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`. Optionally return before the frame update altogether in the fixed-count case, since `settleSpecs()` already declares those frames as never settling during the run.
