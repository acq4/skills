# Simplicity review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

### F1. The "precise timing" decision is written twice, in different forms

- **Where:** acq4/devices/Camera/Camera.py:824-830 (`_preciseTimingApplies`), 1043-1060 (`_computeFrameTimes`), 855-864 (`_ExposureEdges`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies()` re-states, as a positive condition, the `triggerMode == "Normal" and not triggerProtocol` test that `_computeFrameTimes` makes negatively (and in its `pass` branch). The `_ExposureEdges` class likewise re-implements the on/off edge detection and the `startsHigh` rule of `_computeFrameTimes`, incrementally. The two copies must be kept in step by hand, and their rules already differ. `frameTimes` collects off-edges with `exd < 0.5`, while `_ExposureEdges` uses `exd < -0.5` and its docstring says it follows `frameTimes()`. A later edit to one copy will silently leave the other wrong, and the result is frames that are called settled with times that then change.
- **Importance:** 3 — the duplication is real and has already drifted. It sits in code that must stay consistent for the "settled means final" guarantee.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the trigger condition into one helper, for example `CameraTask._framesTakeExposureTimes()`. Have `_computeFrameTimes` call it instead of its `== "Normal" and not ... : pass / elif` branch, and have `_preciseTimingApplies` be that helper.
  - **F1.2** Have `_computeFrameTimes` take its on-edge indices from `_ExposureEdges` run over the whole trace, so there is a single edge detector. This needs care to preserve the existing off-edge behaviour, so do it only if the final `frameTimes()` output is pinned by the frozen-oracle tests.

### F2. `_resultComplete` stores what `resultObj.isComplete()` already says

- **Where:** acq4/devices/Camera/Camera.py:629-630, 766, 785, 799-805
- **Scope:** in-diff
- **Problem:** `CameraTask` keeps a separate `_resultComplete` flag next to `resultObj`, which is a `SettlementMixin` that already has `isComplete()`. The flag is set in the same locked block that calls `result._finish()`, so the two values can only ever be equal. It is two pieces of state to keep in step, and `partialResult` checks it three times.
- **Importance:** 2 — small, but state stored that could be derived.
- **Action:** fix
- **Solutions:**
  - **F2.1** Drop `_resultComplete`. Use `self.resultObj is not None and self.resultObj.isComplete()`, wrapped in a small helper if it is read in several places.

### F3. Defensive fallbacks for cases the task already knows about

- **Where:** acq4/devices/Camera/Camera.py:772-781 (`_isPrefixOf` and the "return a new object" fallback), 810-811 (`getattr(self._future, "peekAtResult", None)`)
- **Scope:** in-diff
- **Problem:**
  - `getattr(..., "peekAtResult", None)` is duck-typing on something `CameraTask` already knows: a fixed-count acquisition (`self.fixedFrameCount is not None`) uses the driver future from `asynch(...)`, which has no `peek`. The check adds a second, implicit way to ask the same question that `settleSpecs` asks explicitly.
  - `_isPrefixOf` plus the `result = None` fallback guards against final frames that do not extend the settled ones. Both lists come from the same future, which only appends. The fallback creates the case it guards against: `getResult()` returns a different object from the one published. That is the behaviour the PR sets out to rule out, and it is only logged as a warning.
- **Importance:** 2 — a little extra code and an extra path to reason about; neither is harmful.
- **Action:** fix
- **Solutions:**
  - **F3.1** Branch on `self.fixedFrameCount is not None` and use `arrived = []`, in place of the `getattr`.
  - **F3.2** Replace the fallback with a plain `result._finish(frames, daqResult)`. If the prefix invariant is kept as a check, make it raise rather than quietly swap objects.

### F4. Cache reset duplicated and `frameTimes()` split in two for a lock

- **Where:** acq4/devices/Camera/Camera.py:918-929 (`__init__` and `_clearCaches`), 1008-1012 (`frameTimes` and `_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `__init__` assigns `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` by hand, and `_clearCaches` repeats the same four lines. `frameTimes()` now just takes the lock and calls `_computeFrameTimes()`. The split exists only because the body used to take the lock itself and now needs it for the whole computation. The diff that re-indents the body is also larger than the change needs.
- **Importance:** 1 — cosmetic.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Call `self._clearCaches()` from `__init__`, and make `frameTimes()` hold the recursive lock around the existing body, so `_computeFrameTimes` is not needed.
