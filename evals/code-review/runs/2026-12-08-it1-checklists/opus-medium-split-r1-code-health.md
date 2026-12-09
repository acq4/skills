# Code-health review: acq4/devices/Camera/Camera.py

Change: `mini-rig` 175c16bf..`claude/partial-task-results` 8fe76c61, scoped to `acq4/devices/Camera/Camera.py`.

### F1. `_ExposureEdges` copies `frameTimes()`' edge detection, and its docstring misstates the rule it says it copies

- **Where:** acq4/devices/Camera/Camera.py:865–905 (`_ExposureEdges`), 1034–1050 (`_computeFrameTimes` edge extraction), 834–850 (`_settledFrameCount`)
- **Scope:** in-diff
- **Problem:** The settled-frame count depends on a second, incremental copy of the exposure-pulse rule in `_computeFrameTimes`: the int32 cast, the `> 0.5` on-edge diff, and the "triggerProtocol and sample 0 high counts as an on-edge" special case. The two copies have to be kept in step by hand, and they already differ. `_computeFrameTimes` finds off-edges with `exd < 0.5`, which matches every sample that is not a rising edge. `_ExposureEdges` uses `exd < -0.5`. Its docstring still says it "Uses CameraTaskResult.frameTimes()' edge rule: ... an off-edge, less by more than 0.5". That claim is false, and nothing checks it. Anyone who changes how frame times are derived from the exposure trace (for example, fixing the off-edge test or the Normal-mode guess) has to know about the second copy. If they miss it, the camera's "settled" frame count stops matching the times the final result assigns, which defeats the PR's "settled means final" guarantee, and no test ties the two together.
- **Importance:** 4. This puts the PR's central invariant for cameras on hand-synchronised duplicate logic, and the comment hides a divergence that already exists.
- **Action:** fix
- **Solutions:**
  - **F1.1** Pull the edge rule into one helper, e.g. `_exposureEdges(ex, startsHigh) -> (onInds, offInds)`. `_computeFrameTimes` calls it on the whole trace, and `_ExposureEdges.update` calls it on each new slice (with the carried-over last sample). Then decide on purpose which off-edge rule is correct and use it in both places.
  - **F1.2** At minimum, correct the docstring so it states the real difference, and add a test that, for a given trace, checks `completePulses()` against the number of on-times `frameTimes()` uses.

### F2. The "precise timing applies" condition is written out again next to `frameTimes()`'s own branch

- **Where:** acq4/devices/Camera/Camera.py:827–833 (`_preciseTimingApplies`), 1062–1072 (trigger-mode branch in `_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` says it is "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". It recomputes that from `camCmd` (`triggerMode != "Normal" or triggerProtocol`, plus `"exposure" in bufferedChannels`). `_computeFrameTimes` decides the same thing with its own expression (the negated form, plus `hasColumn("Channel", "exposure")`). These are a second pair of copies of one fact. `settleSpecs()` and `_settledFrameCount()` rely on the predicate, so if the two disagree, the frames component is reported as settling on the wrong rule, either held back forever or published before its times are final.
- **Importance:** 3. It is a small expression, but it is a correctness-bearing claim held in two places.
- **Action:** fix
- **Solutions:**
  - **F2.1** Move the trigger test into one method, e.g. `CameraTask._cameraTimingIsTriggered()`, and call it from both `_preciseTimingApplies` and `_computeFrameTimes` (which already reaches into `self._task.camCmd`).

### F3. Swallowed lock contention adds a second, silent skip path on top of `_partialLock`

- **Where:** acq4/devices/Camera/Camera.py:629–632, 793–816 (`partialResult`), 933–947 (`_updatePartial`), 1008–1010 (`frameTimes` now takes the lock)
- **Scope:** in-diff
- **Problem:** A partial update now has to get past three guards: the unlocked `_resultComplete` check, a non-blocking `_partialLock.acquire`, and a `tryLock` on `CameraTaskResult.lock` inside `_updatePartial`. Each one returns quietly when contended. The last is the one that hurts. If any consumer is in `asMetaArray()`/`frameTimes()` on the result (which a dock handling the previous partial plausibly is), the update is dropped without `settlement()` or anything else saying so. The `_daqResult` swap is dropped with it, so the result's frames and DAQ data can go a chunk out of step. To understand when a camera partial actually advances, a reader has to work through all three layers. The PR's own design for DAQ results logs and raises when a listener holds the result too long ("Loud failures"), and the camera path does the opposite.
- **Importance:** 3. This is extra synchronisation that is hard to reason about and fails silently, against the PR's own stated policy.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Let `_partialLock` be the only guard for producer state, and take `CameraTaskResult.lock` with a blocking acquire in `_updatePartial`. The critical sections are short (cache clears and assignments), and consumers only hold the lock while computing from data that is already in memory.
  - **F3.2** If skipping is intentional, record it (a counter or a debug log), and make the docstring say that consumers holding the result lock delay camera settlement.

### F4. A rejected prefix logs a warning and returns a new object, which contradicts the "partial result is the final result" contract

- **Where:** acq4/devices/Camera/Camera.py:774–785
- **Scope:** in-diff
- **Problem:** When the final frames do not extend what was published, `getResult()` warns and builds a new `CameraTaskResult`. Consumers that kept the partial object (the docks, `AnalysisModule.newPartialFrame`) are left holding a stale object that never becomes complete. The stated intent for DAQ device tasks is that `getResult()` "logs and raises instead of returning a different object". The camera has a third policy, so anyone who relies on identity (`partial is final`) has to know about this exception.
- **Importance:** 3. One shared contract now behaves differently by device, and that is easy to miss.
- **Action:** ask_human
- **Solutions:**
  - **F4.1** Follow the DAQ policy: log and raise. Or, if a fallback is genuinely wanted for cameras, write it into the `partialResult()`/`getResult()` docstrings and the PR's contract description.

### F5. `_resultComplete` duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 765, 785, 799, 804
- **Scope:** in-diff
- **Problem:** The task keeps its own completion flag even though `CameraTaskResult` now carries `isComplete()` through `SettlementMixin`. They are set together in `getResult()`, so they agree today, but a future path that completes the result some other way has to update both.
- **Importance:** 2. This is minor, and the fix is mechanical.
- **Action:** fix
- **Solutions:**
  - **F5.1** Replace `self._resultComplete` with `self.resultObj is not None and self.resultObj.isComplete()`, in a small helper property.

### F6. Fixed-frame-count is detected by duck typing on the future, not by the existing predicate

- **Where:** acq4/devices/Camera/Camera.py:809–811, 820–822, 711–731
- **Scope:** in-diff
- **Problem:** `partialResult()` uses `getattr(self._future, "peekAtResult", None)` to tell fixed-count acquisitions apart. `settleSpecs()` uses `self.fixedFrameCount is not None` for the same fact. The duck-typed check depends on the `asynch(...)` future happening not to have `peekAtResult`, which is an incidental property. If someone adds such a method, or wraps `FrameAcquisitionFuture` in `asynch`, partial frames start appearing even though settleSpecs says `inf`. The comment above the getattr explains the intent, but it does not link the check to the predicate.
- **Importance:** 2. The fix is easy and obvious.
- **Action:** fix
- **Solutions:**
  - **F6.1** Use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`, and give the test fake fixed future the same shape as the real one.

### F7. `_clearCaches()` repeats the cache resets in `__init__`

- **Where:** acq4/devices/Camera/Camera.py:917–927
- **Scope:** in-diff
- **Problem:** `__init__` still assigns `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` one by one, right above the new `_clearCaches()`, which does the same. Anyone who adds a cache has to remember to add it in both places.
- **Importance:** 1. Worth noticing only.
- **Action:** ignore
- **Solutions:**
  - **F7.1** Call `self._clearCaches()` from `__init__`.
