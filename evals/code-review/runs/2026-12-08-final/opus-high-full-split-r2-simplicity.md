# Simplicity review: acq4/devices/Camera/Camera.py

Range: `mini-rig` 175c16bf..`claude/partial-task-results` 8fe76c61, limited to `acq4/devices/Camera/Camera.py`. Line numbers are from the head commit.

### F1. `_ExposureEdges` is an incremental, stateful second copy of `frameTimes()`' edge rule, where a short from-scratch count would do

- **Where:** acq4/devices/Camera/Camera.py:865–903 (`_ExposureEdges`), 839–850 (`_settledFrameCount`), 632 (`self._exposureEdges`), 3–4 (`bisect` import)
- **Scope:** in-diff
- **Problem:** Finding out how many frames are settled needs one number: the count of on-edges that come before the last off-edge in the settled part of the exposure row. The change gets it from a class that carries four pieces of cross-call state (`_scanned`, `_last`, `_onEdges`, `_lastOff`), has a separate code path for the first chunk versus later ones (handling `startsHigh` on the first, joining onto `_last` on the rest), uses `bisect`, and is cached lazily on the task, with the row index fixed the first time it runs. A from-scratch version that takes `data[row, :nSettled]`, `np.diff`, the on and off indices, and the `startsHigh` adjustment is about ten lines. The test file already has exactly that as its oracle (`completePulses` in tests/test_camera_partial_results.py:31–43). Rescanning the settled prefix costs O(samples) per partial: about 10^5 samples × 200 partials for a 10 s, 10 kHz run, which is negligible next to everything else a partial does. The incremental version also restates the edge rule from `_computeFrameTimes` (lines 1040–1050) in a second place. The two copies have already drifted: the docstring says it "Uses CameraTaskResult.frameTimes()' edge rule … an off-edge, less by more than 0.5", but `frameTimes()` finds off times with `exd < 0.5`, not `exd < -0.5`. That kind of drift is what two copies of a rule invite.
- **Importance:** 3. A whole stateful class and an import go to an optimization the problem does not need, and the docstring's claim of a shared rule is already false.
- **Action:** fix
- **Solutions:**
  - **F1.1** Replace `_ExposureEdges` and `self._exposureEdges` with a module-level function `_completePulses(ex, startsHigh)` that does the from-scratch count on `daqResult.asarray()[row, :nSettled]`, and call it from `_settledFrameCount`. Drop the `bisect` import.
  - **F1.2** Put the on-edge and off-edge detection into one helper that both `_completePulses` and `_computeFrameTimes` call, so the rule exists once. Before doing this, settle which off-edge threshold is intended (`-0.5` versus the `0.5` that `frameTimes()` has always used).

### F2. `_isPrefixOf` and the "returning a new object" fallback guard a state the frame future cannot reach, and the fallback breaks the PR's own contract

- **Where:** acq4/devices/Camera/Camera.py:776–783 (`getResult`), 949–952 (`_isPrefixOf`)
- **Scope:** in-diff
- **Problem:** Partial frames are always `peekAtResult()[:n]`, a slice copy of `FrameAcquisitionFuture._frames`. The final frames are that same list, passed to `resolve(self._frames)` (lines 1325–1365). The list is only ever appended to. For fixed-count acquisitions the partial frames are always `[]`. So the partial result is a prefix of the final one by construction. The only test of the fallback (test_camera_partial_results.py:310–318) has to swap `future._frames` for a different list to get there. Even so, the change adds a per-frame identity check, a warning, and a second construction path in `getResult`. That path also contradicts the stated design: "The partial result *is* the final result", and on disagreement `getResult()` "logs and raises instead of returning a different object". In this file, a disagreement silently gives consumers a different object than the one they have been holding.
- **Importance:** 3. Defensive code for an impossible case, and the way it handles that case goes against the guarantee the PR advertises.
- **Action:** fix
- **Solutions:**
  - **F2.1** Delete `_isPrefixOf` and the fallback branch. `getResult` then becomes "create the result if there is none, otherwise `_finish` it". Drop the test that fakes a non-prefix.
  - **F2.2** If a guard is still wanted, turn it into an assertion that logs and raises, matching `ResultAccumulator`, instead of building a new object.

### F3. `_resultComplete` stores state that `resultObj.isComplete()` already holds

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** `_resultComplete` becomes True in exactly the step where `resultObj` gets marked complete (through `_finish` or the `complete=True` constructor). The two can never disagree, so the flag is a second copy of `self.resultObj is not None and self.resultObj.isComplete()` that has to be kept in step by hand.
- **Importance:** 2. One redundant field read in five places. The fix is mechanical.
- **Action:** fix
- **Solutions:**
  - **F3.1** Remove `_resultComplete` and test `self.resultObj is not None and self.resultObj.isComplete()`, or a small `_isComplete()` helper that does this.

### F4. `getattr(self._future, "peekAtResult", None)` infers the acquisition mode from duck typing instead of `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** Whether a future has `peekAtResult` depends only on `self.fixedFrameCount`: `configure()` builds a `FrameAcquisitionFuture` when it is None, and `start()` builds an `asynch(...)` future otherwise. `settleSpecs()` (line 820) already branches on `fixedFrameCount`. Probing for the attribute hides that link. A reader has to work out which futures lack the method, and the comment above it exists only to explain the probe.
- **Importance:** 2. Indirection where a plain branch on existing state says the same thing.
- **Action:** fix
- **Solutions:**
  - **F4.1** `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`, and drop the comment.

### F5. `_clearCaches()` repeats the cache initialization in `__init__`

- **Where:** acq4/devices/Camera/Camera.py:918–921, 927–931
- **Scope:** in-diff
- **Problem:** `__init__` sets `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` itself, and `_clearCaches()` then sets the same four fields. Anyone adding a cache has to update both places.
- **Importance:** 2. A small duplication, and the fix is a one-line call.
- **Action:** fix
- **Solutions:**
  - **F5.1** Have `__init__` call `self._clearCaches()` instead of setting the four fields inline.

### F6. `frameTimes()` / `_computeFrameTimes()` split adds a function with one caller

- **Where:** acq4/devices/Camera/Camera.py:1008–1012
- **Scope:** in-diff
- **Problem:** `_computeFrameTimes` is called only from `frameTimes`, which just wraps it in `with self.lock:`. Since `self.lock` is recursive, widening the existing `with self.lock:` block inside one method would give the same result without the extra name.
- **Importance:** 1. Harmless indirection, probably there to keep the diff small.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Fold the body back into `frameTimes()` under a single `with self.lock:`.
