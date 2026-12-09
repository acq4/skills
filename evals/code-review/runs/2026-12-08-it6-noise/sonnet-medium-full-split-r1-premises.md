# Premises review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

### F1. "Settled means final" for frames needs a second exposure-edge detector that must agree with frameTimes() and states the rule wrongly

- **Where:** acq4/devices/Camera/Camera.py:_ExposureEdges (class docstring and update()), CameraTaskResult._computeFrameTimes
- **Scope:** in-diff
- **Problem:** The premise that a published frame time is the stored final time forces a parallel, incremental re-implementation of the pulse detection inside `frameTimes()`. Its docstring says it uses "frameTimes()' edge rule" with an off-edge as a drop of more than 0.5, but `_computeFrameTimes` still selects off times with `exd < 0.5`, which is true for every non-rising sample. Today this is harmless because the off times feed only `txLen`/`expLen`, which are never used, and `completePulses()` depends only on on-edges and the latest off-edge. The two detectors can still drift: any later change to the on-edge rule, the startsHigh handling or the `onTimes` construction must be made twice, with nothing enforcing it. The cost is a duplicated rule plus a false statement that a later reader will trust. A weaker version would be to settle frames by camera timestamp and mark times provisional. A cheaper way to keep the premise is to have `_computeFrameTimes` use the same `_ExposureEdges` (or a shared function) for on-edges.
- **Importance:** 4 — the exactness guarantee rests on two code paths agreeing, and the stated agreement is partly untrue.
- **Action:** fix
- **Solutions:**
  - **F1.1** Compute `onTimes` in `_computeFrameTimes` from one shared edge function that `_ExposureEdges` also uses, and add a test that feeds random exposure traces in arbitrary chunkings and compares both results.
  - **F1.2** At minimum, correct the docstring to say off-edges here mean drops below -0.5, which differs from the unused off-time list in `frameTimes()`, and delete the dead `offTimes`/`txLen`/`expLen` computation.

### F2. One mutable object serves as both partial and final result, which forces three layers of locking and a silent fallback

- **Where:** Camera.py CameraTask.getResult / partialResult, CameraTaskResult._updatePartial / _isPrefixOf / _finish
- **Scope:** in-diff
- **Problem:** The requirement "the partial result is the final result object" is what produces `_partialLock` (non-blocking acquire), `_resultComplete`, `tryLock` that silently skips updates, the `_isPrefixOf` identity check, and a warn-and-replace fallback. That fallback returns a different object, which is the failure mode the stated intent says must be loud (it logs a warning and carries on). Consumers that kept the partial object then hold a stale one without knowing. Who relies on identity: docks and handlers that keep a reference and re-read it. A weaker version would be to publish immutable snapshots per partial and have `getResult()` build the final object. This costs one copy of a frame list (references only) and removes the prefix check, `tryLock` skipping and the completion flag. The camera's frames list is small, so the in-place premise buys little here.
- **Importance:** 3 — complexity is real, and the soft fallback contradicts the stated "raise instead" contract; lowered because the paths are covered by tests.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Keep the premise but make the prefix mismatch raise, as the intent says.
  - **F2.2** Use immutable per-partial snapshots for the camera only.

### F3. `_updatePartial` skips the update when the result lock is busy, so a partial can carry no new frames

- **Where:** Camera.py CameraTaskResult._updatePartial (`self.lock.tryLock()` early return)
- **Scope:** in-diff
- **Problem:** "Never block the reader" is the premise; the cost is that a handler is called for a chunk whose frames were not applied. The next chunk catches up, but the last partial before the end can lag, and `settlement()['frames']` then understates what has arrived. This is consistent with settled-is-a-lower-bound but is not mentioned to consumers, and the intent's "every partial reaches every dock" holds only in the sense of delivery, not of progress.
- **Importance:** 2 — bounded lag, and the final result is exact.
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Document it in the `partialResult` docstring and `settleSpecs` report.

### F4. Optional `peekAtResult` via getattr encodes a hidden duck-typed contract on the frame acquisition future

- **Where:** Camera.py CameraTask.partialResult (`getattr(self._future, "peekAtResult", None)`), settleSpecs `fixedFrameCount` branch
- **Scope:** in-diff
- **Problem:** Whether a camera can give partials depends on an optional method of whatever future the device returns, with the fixed-count case relying on its absence; `settleSpecs` separately branches on `fixedFrameCount`. Two places must agree on the same fact. Other camera devices that return a different future type get no frames and no error. Later callers (other camera drivers) inherit this unstated contract.
- **Importance:** 2 — low cost now, easy to forget for new drivers.
- **Action:** log_friction
- **Solutions:**
  - **F4.1** Give the future base class a `peekAtResult` that returns `[]` and drop the getattr.
