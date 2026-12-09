# Simplicity review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: simplicity. I assumed the change works and looked for machinery the problem doesn't need.

### F1. `_ExposureEdges` is an incremental, stateful copy of an edge rule that could be recomputed in a few lines, and its off-edge tracking looks unneeded

- **Where:** acq4/devices/Camera/Camera.py:840–850 (`_settledFrameCount`), 865–905 (`_ExposureEdges`), 630 (`self._exposureEdges`), imports `bisect` at 3
- **Scope:** in-diff
- **Problem:** Counting settled frames adds a 40-line class that carries scan state across partials (`_scanned`, `_last`, `_onEdges`, `_lastOff`), with a separate first-chunk branch and a `bisect` lookup. It re-implements the edge detection in `_computeFrameTimes` (lines ~1035–1046) instead of sharing it, and the copy has already drifted. Its docstring says it "Uses CameraTaskResult.frameTimes()' edge rule", but frameTimes takes off-edges as `exd < 0.5` and this class uses `exd < -0.5`. The incremental approach saves very little: one `np.diff` over the settled prefix of a single row each partial (about 20 Hz) is cheap even for long records. The off-edge requirement also looks unneeded. A frame's precise time is `onTimes[i]` (frameTimes never uses `offTimes` for the times it returns; `txLen`/`expLen` are computed and dropped). Once on-edge `i` lies inside the settled samples it is final, and the `nArrived` cap already ensures the frame itself has arrived. So "on-edges followed by an off-edge" holds a frame back by one exposure length for no reason I can find.
- **Importance:** 3 — this is the most complex new piece in the file, and its stated contract with frameTimes is already false.
- **Action:** fix
- **Solutions:**
  - **F1.1** Delete `_ExposureEdges`, `_exposureEdges` and `bisect`. Compute in `_settledFrameCount`: `ex = data[row, :nSettled].astype(np.int32)`, then `nOn = count_nonzero(diff(ex) > 0.5) + (startsHigh and nSettled > 0 and ex[0] > 0.5)`, then `return min(nArrived, nOn)`.
  - **F1.2** Better still, pull the on-edge extraction out of `_computeFrameTimes` into one small helper that both callers use, so the settling rule and the timing rule can't drift apart.
  - **F1.3** If waiting for the off-edge really is needed (for example, a frame's camera timestamp isn't trusted until readout), say why in one line, and fix the docstring that claims frameTimes' rule.

### F2. `_resultComplete` stores state that `resultObj.isComplete()` already holds

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** `CameraTaskResult` now mixes in `SettlementMixin`, and `_finish()` calls `_setComplete()`. The task also keeps its own `_resultComplete` flag, set in the same critical section. Both flags must be updated together, and a reader has to check that they always agree. Every check is effectively `self.resultObj is not None and self.resultObj.isComplete()`.
- **Importance:** 2 — a duplicated flag with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F2.1** Drop `_resultComplete`. Add a one-line `_isComplete()` helper, or inline `self.resultObj is not None and self.resultObj.isComplete()`.

### F3. The `_isPrefixOf` fallback in `getResult()` guards against something the frame future cannot produce, and handles it in a way the stated intent rules out

- **Where:** acq4/devices/Camera/Camera.py:774–785, 949–952
- **Scope:** in-diff
- **Problem:** Partial frames are `peekAtResult()[:n]`, and `FrameAcquisitionFuture` only ever appends to `_frames`. The final `wait()` therefore returns the same Frame objects in the same order, so the prefix check can't fail in real use. The branch adds a helper, a warning path and a second construction path. If it ever did fire, it would quietly hand consumers a different object from the one they got as partials. The PR description promises the opposite: `getResult()` "logs and raises instead of returning a different object".
- **Importance:** 3 — dead defensive code, and it contradicts the stated failure contract.
- **Action:** fix
- **Solutions:**
  - **F3.1** Remove `_isPrefixOf` and the fallback, and always `_finish()` the existing result.
  - **F3.2** If keeping the guard, raise like the DAQ path does instead of swapping objects.

### F4. Two construction paths in `getResult()` where one would do

- **Where:** acq4/devices/Camera/Camera.py:780–783, 808, 913–925
- **Scope:** in-diff
- **Problem:** `getResult()` either builds a complete `CameraTaskResult(frames, daqResult)` or calls `_finish()` on the partial one. That needs the new `complete=` constructor flag and an if/else. `_finish()` already does everything the complete constructor does (set frames and daqResult, clear caches, settle, mark complete).
- **Importance:** 2 — minor branching with an obvious fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** In `getResult()`, create `CameraTaskResult(self, [], daqResult, complete=False)` if none exists, then always call `result._finish(frames, daqResult)`. The `complete` flag can stay for external callers (tests) or default to the old behaviour.

### F5. `getattr(self._future, "peekAtResult", None)` duck-types a distinction the task already knows

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** The task already knows whether the future lacks `peekAtResult`: it does exactly when `self.fixedFrameCount is not None` (line 731 uses `driverSupportedFixedFrameAcquisition`). `settleSpecs()` already branches on `fixedFrameCount`. Probing the attribute hides that link, and the reader has to work it out from the comment.
- **Importance:** 2 — small indirection, easy fix.
- **Action:** fix
- **Solutions:**
  - **F5.1** `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`, and drop the comment.

### F6. `frameTimes()` / `_computeFrameTimes()` split adds a function with one caller

- **Where:** acq4/devices/Camera/Camera.py:1008–1012
- **Scope:** in-diff
- **Problem:** The split exists only to take `self.lock` around the whole computation. Putting `with self.lock:` at the top of `frameTimes()` and indenting the body would do the same without the extra name.
- **Importance:** 1 — cosmetic.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Fold `_computeFrameTimes` back into `frameTimes` under one `with self.lock:`.
