# Simplicity review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: simplicity. I assumed the code works and looked for machinery the problem doesn't need. I read the surrounding code: `FrameAcquisitionFuture` (Camera.py:1278–1385), `SettlementMixin` (acq4/util/partial_results.py), and `DAQGenericTask.partialResult`/`ResultAccumulator` (acq4/devices/DAQGeneric/).

### F1. `_ExposureEdges` is a stateful incremental re-implementation of the edge rule in `frameTimes()`, and the two copies already differ

- **Where:** acq4/devices/Camera/Camera.py:865–903, 839–850, 632; compare 1036–1052 (`_computeFrameTimes` edge extraction)
- **Scope:** in-diff
- **Problem:** Partial results only need one number: how many complete exposure pulses lie in the settled prefix of the exposure row. To get it, the change adds a 40-line class that stores five pieces of scan state (`_row`, `_scanned`, `_last`, `_onEdges`, `_lastOff`), handles the first chunk as a special case (with its own `base` offset), and caches the class on the task (`self._exposureEdges`, created lazily in `_settledFrameCount`). All of that state could be derived again from `data[row, :nSettled]` on each partial with the same three numpy lines `frameTimes()` already uses. Rescanning a 10 s record at 20 kHz is about 200k int32 samples per partial, roughly a millisecond of numpy [INFERENCE]. The docstring says the class "uses CameraTaskResult.frameTimes()' edge rule", but it doesn't: `frameTimes()` takes off-edges as `exd < 0.5` (line ~1047), while `_ExposureEdges` uses `exd < -0.5` (line 895). Keeping two copies of the rule has already let them drift apart, and nothing will keep them in step in future.
- **Importance:** 3: one helper could replace a stateful class and a second copy of a rule that has already drifted.
- **Action:** fix
- **Solutions:**
  - **F1.1** Write one module-level helper, e.g. `_exposureEdges(ex, startsHigh) -> (onInds, offInds)`. Call it from `_computeFrameTimes` and from `_settledFrameCount` on `daqResult.asarray()[row, :settled]`, then compute `bisect_left(onInds, offInds[-1])`. Delete `_ExposureEdges` and `self._exposureEdges`. While unifying, decide which off-edge rule is correct; that decision belongs to the bugs lens.
  - **F1.2** If profiling shows that rescanning matters on the reader thread, keep the incremental scan but build it on the same helper, so there is only one copy of the rule. Also correct the docstring's claim.

### F2. `getResult()` has a fallback that returns a different object when partial frames "do not extend" the final frames, for a state that can't happen and against the stated contract

- **Where:** acq4/devices/Camera/Camera.py:775–785, 949–952 (`_isPrefixOf`); tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** The partial frames are always a prefix of the final frames, for these reasons:
  - Partial frames are slices of `FrameAcquisitionFuture.peekAtResult()`, which copies `self._frames`.
  - `self._frames` is append-only.
  - The future resolves with that same list (`resolve(self._frames)` in `_monitorAcquisition` and `_resolveOnStop`).
  - Fixed-count acquisitions publish no partial frames.

  So `_isPrefixOf` and the branch that logs a warning and builds a new object guard a case that only the test fake can produce. They also contradict the stated intent ("getResult() logs and raises instead of returning a different object"). The branch costs an extra method, a three-way decision in `getResult`, a test that pins it, and a second way to build a complete result (the `complete=True` constructor path next to `_finish`).
- **Importance:** 3: defensive code for an impossible state that keeps an extra completion path alive and contradicts the PR's own "loud failure" rule.
- **Action:** fix
- **Solutions:**
  - **F2.1** Delete `_isPrefixOf` and the fallback. Under `_partialLock`, create the result if it doesn't exist yet (`CameraTaskResult(self, [], None, complete=False)`), then always call `_finish(frames, daqResult)`. Drop the test for the fallback.
  - **F2.2** If the check should stay as a guard against future changes to `FrameAcquisitionFuture`, make it raise, matching `ResultAccumulator._fail`, instead of quietly swapping objects.

### F3. `_resultComplete` stores something the result already knows

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** `CameraTaskResult` is a `SettlementMixin`, and `_finish()` (and the `complete=True` constructor) already calls `_setComplete()`. `getResult()` sets `self.resultObj` and `self._resultComplete = True` together, so the flag always equals `self.resultObj is not None and self.resultObj.isComplete()`. The task therefore keeps a second completion flag that has to stay in step with the first, across five reads and writes.
- **Importance:** 2: small duplicated state with an obvious derivation.
- **Action:** fix
- **Solutions:**
  - **F3.1** Remove `_resultComplete`. Test `self.resultObj is not None and self.resultObj.isComplete()` instead, or add a small `_isComplete()` helper on the task.

### F4. Fixed-count detection in `partialResult()` duck-types the future instead of using `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:809–811 (compare 821, where `settleSpecs` branches on `self.fixedFrameCount`)
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` together with a comment works out that the acquisition is fixed-count by probing for a method. The task already has an explicit property for this (`fixedFrameCount`), and `settleSpecs()` uses it for exactly this decision. Probing hides the reason for the branch, and it would quietly give no frames if the fixed-count future ever gained `peekAtResult` (or a continuous one lost it).
- **Importance:** 2: one-line change; it makes the branch say what it means and matches `settleSpecs`.
- **Action:** fix
- **Solutions:**
  - **F4.1** `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`, and drop the comment.

### F5. `_updatePartial` tracks a `changed` flag over `daqResult` identity that hardly ever changes

- **Where:** acq4/devices/Camera/Camera.py:938–945
- **Scope:** in-diff
- **Problem:** `DAQGenericTask.partialResult()` returns the same `TaskResultArray` object on every call. The result is created with that same object at line 808, and the DAQ data grows in place. So `daqResult is not self._daqResult` is almost never true. The `changed` bookkeeping only re-runs `_setSettled` with an unchanged count and clears caches when no frame was added. The method could do the one thing that matters: when there are more frames, replace them, clear the caches, and set the settled count.
- **Importance:** 2: removes a variable and a condition from a method that runs on the reader thread.
- **Action:** fix
- **Solutions:**
  - **F5.1** `self._daqResult = daqResult`, then `if len(frames) > len(self._frames): self._frames = frames; self._clearCaches(); self._setSettled("frames", len(frames))`.

### F6. Defensive re-checks of conditions `_preciseTimingApplies()` already guarantees

- **Where:** acq4/devices/Camera/Camera.py:824–825, 843
- **Scope:** in-diff
- **Problem:** Both places run only when `_preciseTimingApplies()` is true, which requires `"exposure" in self.bufferedChannels`. Even so:
  - `settleSpecs` falls back to `math.inf` when `specs.get("exposure")` is missing.
  - `_settledFrameCount` checks `daqResult.hasColumn("Channel", "exposure")`.

  The only real case each one covers is the accumulator being unavailable: `daqResult is None`, or `ResultAccumulator.settleSpecs()` returning `{}` after an exception. Checks for states that can't occur add branches to read past.
- **Importance:** 2: small, but the checks make the reader wonder when exposure could be missing.
- **Action:** fix
- **Solutions:**
  - **F6.1** In `_settledFrameCount`, keep only `if daqResult is None: return 0`. In `settleSpecs`, keep the `.get` only if the empty-specs-on-error path in `ResultAccumulator` is meant to stay, and add a comment saying that is why.

### F7. `CameraTaskResult` resets its caches in two places, and `frameTimes` was split just to move the lock

- **Where:** acq4/devices/Camera/Camera.py:918–921 vs 927–931; 1008–1012
- **Scope:** in-diff
- **Problem:** `__init__` sets the same four cache fields to the same values that `_clearCaches()` sets, so the list of caches has to be maintained in two places. `frameTimes()` was split into a wrapper and `_computeFrameTimes()` only so that the lock covers the whole computation. `_computeFrameTimes` has no other caller, so wrapping the body in `with self.lock:` would do the same without an extra method.
- **Importance:** 1: tidiness only.
- **Action:** ignore
- **Solutions:**
  - **F7.1** Call `self._clearCaches()` from `__init__`.
  - **F7.2** Fold `_computeFrameTimes` back into `frameTimes` under `with self.lock:`.
