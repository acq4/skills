# Code-health review: acq4/devices/Camera/Camera.py

Range: `mini-rig` 175c16bf..`claude/partial-task-results` 8fe76c61. Lens: code health. In scope: `acq4/devices/Camera/Camera.py` only. Surrounding code read: `DAQGeneric/resultAccumulator.py`, `util/partial_results.py`, `Device.py`, `Camera/taskGUI.py`, `FrameAcquisitionFuture`.

### F1. `_ExposureEdges` is a second, hand-synced copy of the exposure edge rule, and its docstring wrongly says the two match

- **Where:** acq4/devices/Camera/Camera.py:865–903 (`_ExposureEdges`), 1036–1048 (`_computeFrameTimes` edge extraction)
- **Scope:** in-diff
- **Problem:** The settled frame count (`_settledFrameCount` → `_ExposureEdges.completePulses()`) is only correct if `_ExposureEdges` finds the same on-edges as `_computeFrameTimes`, which assigns the frame times. The edge logic lives in two places: rising edge `exd > 0.5`, the `triggerProtocol and ex[0] > 0.5` start rule, and the int32 cast are each written twice. The docstring says it "Uses CameraTaskResult.frameTimes()' edge rule … an off-edge, less by more than 0.5", but `frameTimes()` finds off-edges with `exd < 0.5` (line 1048), which matches every flat sample. Those off-times only feed the unused `txLen`/`expLen`, so the "complete pulse" rule really exists only in `_ExposureEdges`. A maintainer who changes edge detection in `frameTimes()`, for example to fix line 1048 or to handle the first pulse in Normal mode, gets no signal that the settlement code depends on it. The partial result could then publish frames as settled whose times later change, breaking the PR's "settled means final" premise. The false docstring makes it more likely that a reader trusts the two to agree.
- **Importance:** 4: two copies of one invariant that must agree, already described inaccurately, on the path that decides what "final" means.
- **Action:** fix
- **Solutions:**
  - **F1.1** Pull on-edge detection out into one helper, e.g. `_exposureOnEdges(ex, startsHigh, offset=0)`. `_computeFrameTimes` and `_ExposureEdges.update` both call it, so the rule exists once.
  - **F1.2** Or have `_computeFrameTimes` take its on-edge indices from an `_ExposureEdges` run over the whole row, so the incremental scanner is the single definition.
  - **F1.3** At minimum, rewrite the docstring to say what is shared (rising edges, start-high rule) and what is new (an off-edge is required for a pulse to count as complete).

### F2. When the final frames don't extend the partial ones, `getResult()` logs a warning and returns a different object, unlike the stated contract and the DAQ accumulator

- **Where:** acq4/devices/Camera/Camera.py:775–785, 949–952 (`_isPrefixOf`)
- **Scope:** in-diff
- **Problem:** The PR states that on disagreement "`getResult()` logs and raises instead of returning a different object". `ResultAccumulator._finish` does exactly that through `_fail()`. The camera path does the opposite: a warning, then a fresh `CameraTaskResult`. The object every partial handler and dock was given stays `isComplete() == False` forever. So the same task-level contract has two policies depending on device type, and callers can't rely on "the partial result is the final result". The branch also looks unreachable in practice. `peekAtResult()` returns a copy of the future's append-only `_frames` list, and `wait()` resolves with that same list, so the identity-prefix check guards against a failure the structure already rules out. The result is untested defensive code that makes the contract look softer than it is.
- **Importance:** 4: contradicts the change's own stated contract and its sibling implementation, and a silent split would be hard to diagnose downstream.
- **Action:** fix
- **Solutions:**
  - **F2.1** Log an error and raise `RuntimeError`, as `ResultAccumulator._fail` does, so all device types have one failure policy.
  - **F2.2** Or delete `_isPrefixOf` and the fallback, and rely on (and comment) the future's append-only invariant that makes it impossible.

### F3. Two layers of "skip if busy" locking make it hard to see when a partial actually advances

- **Where:** acq4/devices/Camera/Camera.py:631, 799–816 (`_partialLock`, non-blocking acquire), 933–947 (`_updatePartial` with `self.lock.tryLock()`), 954–961 (`_finish`)
- **Scope:** in-diff
- **Problem:** The partial path has a task-level `threading.Lock` taken non-blocking. If it is contended, the caller gets back whatever `resultObj` currently is, which may be `None`. Inside that, the result's recursive `Mutex` is taken with `tryLock`, and if it is held the update is skipped silently, with no change to `settlement()`. `getResult()` takes both, blocking. So a published partial may or may not reflect the latest chunk, depending on whether a GUI thread was in `asMetaArray()` at that moment. Anyone debugging "why didn't this frame show up", or adding state to the result, has to reason about three lock paths, two of which drop work. `ResultAccumulator` manages with one lock per producer.
- **Importance:** 3: synchronisation machinery whose skip semantics aren't visible to callers. Workable, but costly to reason about.
- **Action:** fix
- **Solutions:**
  - **F3.1** Use one lock for producer state (the task's `_partialLock`, blocking) and keep `result.lock` only for consumer-side caches. A short critical section that swaps the frames list and the settled count doesn't need `tryLock`.
  - **F3.2** If skipping really is needed, keep it in one place and note in `partialResult`'s docstring that a returned object may lag the newest chunk.

### F4. Whether frame times come from the exposure channel is decided by two separate expressions

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 1028–1031 and 1057–1067 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` says it is "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel", but it recomputes that rule itself: `triggerMode != 'Normal' or triggerProtocol`, plus `'exposure' in self.bufferedChannels`. `_computeFrameTimes` decides the same thing independently, with `daqResult.hasColumn('Channel', 'exposure')` and the inverted Normal/triggerProtocol test. If either side changes, `settleSpecs()` and `_settledFrameCount` silently disagree with how the times are actually computed.
- **Importance:** 3: one fact kept in step by hand across two methods.
- **Action:** fix
- **Solutions:**
  - **F4.1** Have `_computeFrameTimes` call `self._task._preciseTimingApplies()` (or a shared helper on `camCmd`) instead of repeating the trigger-mode test.

### F5. Premise: making the camera's partial object identical to its final object drives most of the new mutable-result machinery

- **Where:** acq4/devices/Camera/Camera.py:913–961 (`complete=` flag, `_clearCaches`, `_updatePartial`, `_isPrefixOf`, `_finish`), 765–786
- **Scope:** in-diff
- **Problem:** `CameraTaskResult` used to be built once, immutable after construction. To satisfy "the partial result *is* the final result" it now mutates in place, clears caches, has a constructor flag, needs a prefix check and fallback, and needs the F3 locking. For DAQ arrays, filling in place saves copying large buffers. For the camera, a result is a list of frame references plus a DAQ reference, so a fresh snapshot per partial costs almost nothing. The in-tree consumers (`Camera/taskGUI.handlePartialResult`, which already keys on `(id(result), settled)`, and AnalysisModule) only read the settled part. Dropping identity for the camera would remove `_updatePartial`, `_isPrefixOf`, `_finish`, the `complete` flag and the `tryLock`. The cost is an exception to the PR-wide contract, which the human may decide is worth keeping.
- **Importance:** 3: the main source of complexity in this file's change. Worth a deliberate decision, not a default.
- **Action:** ask_human
- **Solutions:**
  - **F5.1** Let camera partials be immutable snapshots (`CameraTaskResult(task, frames[:n], daqResult, complete=False)` each time), and document that identity holds for DAQ results only.
  - **F5.2** Keep identity, but record in `CameraTaskResult`'s docstring which consumer needs it, so the cost has a stated reason.

### F6. Fixed-frame-count is detected by duck-typing the future instead of the existing property

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** `partialResult` uses `getattr(self._future, "peekAtResult", None)` plus a comment to detect fixed-count acquisitions. `settleSpecs()` and the rest of the class use `self.fixedFrameCount is not None`. A reader has to know that the `asynch(...)` future happens to lack `peekAtResult`. If a future type later gains or loses that method, behaviour changes without notice.
- **Importance:** 2: easy, obvious fix.
- **Action:** fix
- **Solutions:**
  - **F6.1** `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`, and drop the comment.

### F7. `_resultComplete` duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** The task keeps a boolean that is set exactly when `resultObj._setComplete()` runs. Two copies of one fact that must be kept in step by hand. A future path that completes the result (or replaces it) without updating the flag would leave the two inconsistent.
- **Importance:** 2: minor; simple to collapse.
- **Action:** fix
- **Solutions:**
  - **F7.1** Replace it with a small `_isComplete()` returning `self.resultObj is not None and self.resultObj.isComplete()`.

### F8. Constructor `complete=` flag and `_finish` are two ways to complete a result

- **Where:** acq4/devices/Camera/Camera.py:913, 922–925, 954–961, 780–783
- **Scope:** in-diff
- **Problem:** `getResult()` either constructs a complete result (`complete=True`) or calls `_finish()` on the partial one, so settlement and completion are written in two places. Always constructing incomplete and finishing through `_finish()` would leave one completion path. Existing callers that construct `CameraTaskResult` directly (tests, the default) would need `_finish` or a factory.
- **Importance:** 2: small simplification; only worth it alongside F2/F5.
- **Action:** fix
- **Solutions:**
  - **F8.1** In `getResult()`, if there is no partial object, create one with `complete=False` and then call `_finish(frames, daqResult)`, so there is a single completion path.
