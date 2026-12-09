# Review: acq4/devices/Camera/Camera.py (simplicity lens)

Base 175c16bf (mini-rig), head 8fe76c61 (claude/partial-task-results). Only Camera.py was in scope.

### F1. Incremental `_ExposureEdges` re-implements the edge rule that `frameTimes()` already has, to avoid a cheap recompute

- **Where:** acq4/devices/Camera/Camera.py:~842-850 (`_settledFrameCount`), ~865-905 (`_ExposureEdges`), `CameraTask._exposureEdges`
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` is a 40-line stateful class (`_scanned`, `_last`, `_onEdges`, `_lastOff`, carry-over of the previous sample across chunks, a special case for sample 0). It exists so each partial examines only the new samples. The edge rule is already coded in `_computeFrameTimes`, so the same rule now lives in two places and must be kept in step by hand; the docstring says as much. The state is derivable: on every partial the count of complete pulses can be computed from the settled prefix `data[row, :nSettled]` with two numpy calls (`np.diff` on the int32 cast, then count on-edges before the last off-edge). That is O(n) per partial on a single channel, vectorized, and it removes the cross-chunk bookkeeping, where an off-by-one is easy to make.
- **Importance:** 3 — a lot of stateful code for a saving that is probably not measurable. The cost is a second copy of the edge rule.
- **Action:** fix
- **Solutions:**
  - **F1.1** Replace the class with a pure helper `_completePulseCount(exposureRow, nSettled, startsHigh)` that recomputes over the settled prefix. Drop `_exposureEdges` from `CameraTask` and the `bisect` import.
  - **F1.2** If the recompute cost is a real concern, measure it at 10 s and 20 kHz before keeping the incremental form. Otherwise, extract the edge detection from `_computeFrameTimes` into one shared function that both callers use.

### F2. `getResult()` falls back to building a new result when the partial is not a prefix

- **Where:** acq4/devices/Camera/Camera.py:~773-785 (`_isPrefixOf`, the `result = None` branch)
- **Scope:** in-diff
- **Problem:** The partial is built from `peekAtResult()` slices of the same frame list that `wait()` later returns, so the settled frames are a prefix by construction. The check is O(n) identity comparison. When it fails, the code logs a warning and returns a different object. That breaks the stated contract ("the partial result is the final result", "loud failures"), and the path has two outcomes (`_finish` vs `CameraTaskResult(...)`) where one would do. If the invariant is real, the check can be an assertion or a raise. If it is not, this path hides the bug.
- **Importance:** 3 — defensive branch that the design says cannot happen, and it contradicts the loud-failure policy.
- **Action:** fix
- **Solutions:**
  - **F2.1** Remove `_isPrefixOf` and the fallback branch. Always call `_finish` when `resultObj` exists, and raise if the prefix is violated (as the DAQ side does).
  - **F2.2** Keep the check but raise instead of replacing the object, so there is one successful path.

### F3. `_resultComplete` duplicates state the result object already holds

- **Where:** acq4/devices/Camera/Camera.py:~629-631, 764, 776-790, 801-805
- **Scope:** in-diff
- **Problem:** `CameraTask._resultComplete` mirrors `resultObj.isComplete()`. The result is created with `complete=False` by `partialResult` and completed by `_finish`/constructor in `getResult`, so the flag is derivable as `self.resultObj is not None and self.resultObj.isComplete()`. Two sources of truth have to be set together (inside `_partialLock`, in `getResult`) and are read in three places, including a double check in `partialResult`.
- **Importance:** 2 — small, but it is stored state that can be derived.
- **Action:** fix
- **Solutions:**
  - **F3.1** Replace the flag with a small property that reads `resultObj.isComplete()`, and delete the assignments.

### F4. `partialResult` has several layers of non-blocking guards

- **Where:** acq4/devices/Camera/Camera.py:~797-820 (`partialResult`), `_updatePartial` (~935-948)
- **Scope:** in-diff
- **Problem:** `partialResult` uses a non-blocking `_partialLock.acquire` and returns the stale object if it fails. `_updatePartial` then takes a second `tryLock` on the result's own `lock` and silently skips the update if that fails. The first lock exists so a reader does not wait on `getResult`. The second guards `frameTimes()` readers on the same object. Two try-locks mean a skipped update leaves `settlement()` stale for that partial with no signal. A single lock (the result's own recursive `lock`, taken non-blocking once in `partialResult`) would cover both. `_resultComplete` is also checked twice, before and after acquiring. The `getattr(self._future, "peekAtResult", None)` probe for fixed-count futures is already covered by the `fixedFrameCount` check, so an explicit `if self.fixedFrameCount is not None: arrived = []` would replace the duck-typing.
- **Importance:** 2 — adds reasoning burden; the behavior is fine.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Collapse to one lock, taken once; use `fixedFrameCount` instead of `getattr` probing.

### F5. `_preciseTimingApplies` is a second copy of the condition inside `_computeFrameTimes`

- **Where:** acq4/devices/Camera/Camera.py:~833-838 vs ~1050-1054
- **Scope:** in-diff
- **Problem:** The new helper states "the triggered path applies" but `_computeFrameTimes` still tests `triggerMode == "Normal" and not triggerProtocol` inline. The docstring is the only link between them. If one is edited the settle spec and the frame times drift apart.
- **Importance:** 2 — easy to unify.
- **Action:** fix
- **Solutions:**
  - **F5.1** Have `_computeFrameTimes` call `self._task._preciseTimingApplies()` for the branch condition. (Its other term, `expose is not None`, is already implied by the `"exposure" in bufferedChannels` check.)

### Not flagged

The `frameTimes()`/`_computeFrameTimes` split and the indentation fix in `asArray` follow from the locking change and are fine. `validFrames` is derived from `len(frames)` and is not stored.
