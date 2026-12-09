# Architecture review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

### F1. Exposure-edge rule is duplicated between `_ExposureEdges` and `CameraTaskResult._computeFrameTimes`, and the copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:884-910 (`_ExposureEdges`), :1037-1049 (`_computeFrameTimes`), :839-846 (`_preciseTimingApplies`)
- **Scope:** in-diff
- **Problem:** The partial path decides which frames are settled with its own edge detector. Its docstring says it uses `frameTimes()`' rule, but it does not. `_computeFrameTimes` finds off-edges with `exd < 0.5`, which matches every non-rising sample. `_ExposureEdges` uses `exd < -0.5`. `_preciseTimingApplies` likewise restates the triggered-mode condition that sits inline in `_computeFrameTimes` (`triggerMode == "Normal" and not triggerProtocol`). Settledness (the partial path) and final frame times (the final path) now depend on two hand-kept copies of one rule. A change to how exposure pulses map to frames has to be made in both places, and nothing ties them together. The "settled means final" guarantee for camera frames depends on the two staying in sync.
- **Importance:** 4 — the correctness contract of the feature rests on two copies of one rule that have already diverged.
- **Action:** fix
- **Solutions:**
  - **F1.1** Have `_computeFrameTimes` call one shared edge helper (on-edges, off-edges, startsHigh handling), so both the incremental and whole-array paths use it. Decide deliberately whether the off-edge rule is `< 0.5` or `< -0.5`.
  - **F1.2** Have `_computeFrameTimes` call `_preciseTimingApplies` instead of re-deriving the condition. The method is on the task, which `CameraTaskResult` already holds as `_task`.

### F2. `CameraTask` and `CameraTaskResult` are coupled through private methods and a shared lock protocol

- **Where:** acq4/devices/Camera/Camera.py:775-785 (`getResult`), :808-815 (`partialResult`), :941-966 (`_updatePartial`, `_isPrefixOf`, `_finish`)
- **Scope:** in-diff
- **Problem:** The task orchestrates the result's lifecycle by calling its underscore methods (`_updatePartial`, `_isPrefixOf`, `_finish`). It also reaches into `result._isPrefixOf` and `self.resultObj`. Two locks guard overlapping state: the task's `_partialLock` and the result's recursive `lock`. They are taken with different disciplines. `partialResult` try-acquires one lock and `_updatePartial` try-locks the other, silently skipping the update on contention. `getResult` and `_finish` block on both. A reader of either class has to know the other's locking to reason about it. The "skip if busy" behaviour also lives in the result class, so the task cannot tell whether an update happened.
- **Importance:** 3 — works, but each side is hard to change without understanding the other's synchronisation.
- **Action:** log_friction
- **Solutions:**
  - **F2.1** Make the result the single owner of its lifecycle, with public `advance(frames, daqResult)` and `complete(frames, daqResult)` methods that return whether they applied. Hold one lock, and make the task own none of the result's state.
  - **F2.2** At minimum, rename the cross-class methods to public names and document the lock order in one place.

### F3. `CameraTask` reaches into the frame future's optional `peekAtResult` via `getattr` and special-cases fixed counts

- **Where:** acq4/devices/Camera/Camera.py:809-812, :829-831
- **Scope:** in-diff
- **Problem:** `partialResult` probes the future with `getattr(self._future, "peekAtResult", None)`. The fixed-count case is signalled both there and in `settleSpecs` (`fixedFrameCount is not None`), so two places each know which future type has partial frames. The frame-acquisition future's interface does not say that partial frames are optional, so a new future type would silently yield no partials. The "frames settle at once" decision for non-precise timing also lives in `_settledFrameCount`, apart from `settleSpecs`, so the declared `SettleSpec` and the real behaviour are decided in separate methods.
- **Importance:** 2 — a small interface leak; easy to live with until a third future type appears.
- **Action:** fix
- **Solutions:**
  - **F3.1** Give the future a defined `peekAtResult()` (returning `[]` when frames only arrive at the end) and drop the `getattr`.
  - **F3.2** Derive `settleSpecs()['frames']` and `_settledFrameCount` from one small "frame settlement policy" so declared and actual behaviour cannot drift.

### F4. Camera result `info()` and cache invalidation both do the result's bookkeeping from outside the MetaArray settlement model

- **Where:** acq4/devices/Camera/Camera.py:925-930 (`_clearCaches`), :968-976 (`info`)
- **Scope:** in-diff
- **Problem:** `_clearCaches` duplicates the cache fields initialised in `__init__` (`_marr`, `_arr`, `_frameTimes`, `_frameTimesPrecise`). A new cache has to be added in both places or partial updates will serve stale data. `info()` reads `_frameTimesPrecise` without the lock and relies on `frameTimes()` having been called, so `preciseTiming` can be stale or False on a partial result. This is minor, but it makes the object's derived state hard to change.
- **Importance:** 2 — small duplication in a class that is now concurrently updated.
- **Action:** fix
- **Solutions:**
  - **F4.1** Call `_clearCaches()` from `__init__`, so the cache fields have one definition.
