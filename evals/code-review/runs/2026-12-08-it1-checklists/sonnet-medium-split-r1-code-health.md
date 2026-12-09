Code-health review of acq4/devices/Camera/Camera.py, 175c16bf..8fe76c61 (lens: code-health)

### F1. Exposure edge detection is duplicated by hand, and the two copies already differ

- **Where:** acq4/devices/Camera/Camera.py:`_ExposureEdges` (class docstring and `update`), and `CameraTaskResult._computeFrameTimes` (`exd > 0.5`, `exd < 0.5`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements the edge rule that `_computeFrameTimes` uses, and its docstring says it follows that rule. The rules are not the same. `_computeFrameTimes` finds off-edges with `exd < 0.5`, which matches every non-rising sample. `_ExposureEdges` uses `exd < -0.5`, a true falling edge. The startsHigh handling and the int32 casts are also written twice. Whoever next changes how frame times are derived must change both by hand. If they drift, a frame can be declared settled by one rule and given its final time by the other. The docstring claim is also false as written.
- **Importance:** 4 — the settled-frame decision and the final-time computation must agree for "settled means final" to hold, and today they don't share code.
- **Action:** fix
- **Solutions:**
  - **F1.1** Extract one edge-finding helper (on-edge indices, off-edge indices, startsHigh) that both `_computeFrameTimes` and `_ExposureEdges` call. Decide deliberately which off-edge rule is correct.
  - **F1.2** Have `_computeFrameTimes` take its on/off times from `_ExposureEdges` run over the whole row, so there is one implementation.

### F2. Partial and final results share one object, which adds locking, state flags and fallback paths

- **Where:** Camera.py `CameraTask.getResult`, `partialResult`, `__init__` (`_partialLock`, `_resultComplete`, `_exposureEdges`); `CameraTaskResult._updatePartial`, `_isPrefixOf`, `_finish`, `_clearCaches`
- **Scope:** in-diff
- **Problem:** The premise "the partial result is the final result object" forces a lot of machinery:
  - Three synchronisation primitives: `_partialLock` (non-blocking acquire), `_resultComplete`, and `CameraTaskResult.lock` taken with `tryLock` in `_updatePartial`, which silently skips an update when it is held.
  - A fallback that discards the partial object and builds a new one when frames are not a prefix (`_isPrefixOf`, which compares every frame by identity). The path is logged as a warning, and the PR says such mismatches should fail loudly.
  - Cache invalidation by hand (`_clearCaches`), which every mutator must remember to call.
  - Lock-order rules that live only in comments: `_partialLock` is never held while waiting on the camera, and `partialResult` runs on reader threads.
  
  It is hard to reason about for anyone touching camera results, and `CameraTask` and `CameraTaskResult` are now coupled through private methods (`result._isPrefixOf`, `_finish`, `_updatePartial`). Without the identity requirement, a partial could be a lightweight snapshot, and `getResult()` would build the final object as before.
- **Importance:** 3 — complexity is real but follows the PR's chosen design, and the task base class presumably sets the same contract for the other devices.
- **Action:** log_friction
- **Solutions:**
  - **F2.1** Keep the contract but move the frames, settlement and cache-clearing into one method on `CameraTaskResult`. `CameraTask` would then only call a public `update(frames, daqResult)` and `finish(...)`, with no private access.
  - **F2.2** Question the premise with the PR author: if partials were snapshots, `_isPrefixOf`, `_resultComplete` and the try-lock skip could go.

### F3. `_updatePartial` silently skips updates when the result lock is held

- **Where:** Camera.py `CameraTaskResult._updatePartial` (`if not self.lock.tryLock(): return`)
- **Scope:** in-diff
- **Problem:** A reader calling `frames()`, `asArray()` or `frameTimes()` (all under `self.lock`) makes the partial update vanish without any trace. The frame count then lags with no error and no counter, which is hard to debug. It conflicts with the PR's "every partial reaches every dock" claim, though a later partial would presumably catch up.
- **Importance:** 2 — probably benign because the next chunk retries, but the behaviour is invisible.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Document the skip in the docstring (it already says "Skipped while the lock is held") and record it in the partial-result error or lag report.
  - **F3.2** Use a short blocking lock instead, since the critical sections are brief.

### F4. `settleSpecs` and `_settledFrameCount` repeat the timing-mode decision

- **Where:** Camera.py `settleSpecs`, `_preciseTimingApplies`, `_settledFrameCount`, and the triggerMode check in `CameraTaskResult._computeFrameTimes`
- **Scope:** in-diff
- **Problem:** The condition "triggerMode != Normal or triggerProtocol" is now written in `_preciseTimingApplies` and again inline in `_computeFrameTimes`, which also requires `expose is not None`. `_preciseTimingApplies` says it mirrors `frameTimes()`, but the two are separate expressions. `settleSpecs` branches three ways on the same facts. The comment-level coupling is what keeps the delay estimate honest.
- **Importance:** 2 — small, but it is another copy that must be kept in step by hand.
- **Action:** fix
- **Solutions:**
  - **F4.1** Make `_computeFrameTimes` call `self._task._preciseTimingApplies()`, so there is a single definition of the timing mode.

### F5. Attribute reached around the interface with `getattr`

- **Where:** Camera.py `CameraTask.partialResult` (`getattr(self._future, "peekAtResult", None)`)
- **Scope:** in-diff
- **Problem:** The code probes for an optional method on the future by name, and the fixed-count case is expressed as "the future has no such method" (the test fake `camera_fakes.py` mirrors this). The real future type already has `peekAtResult`. The special case lives in duck typing rather than in `fixedFrameCount`, which `settleSpecs` already checks. Two different tests identify the same case.
- **Importance:** 2 — minor, but a rename or an added future type changes behaviour without any error.
- **Action:** fix
- **Solutions:**
  - **F5.1** Branch on `self.fixedFrameCount is not None` in `partialResult`, as `settleSpecs` does, and call `peekAtResult()` directly otherwise.

### F6. Misleading or unverified comments and a docstring claim

- **Where:** Camera.py `CameraTask.__init__` (`# CameraTaskResult; created by the first partialResult() or getResult()`), `_ExposureEdges` docstring, `getResult` docstring
- **Scope:** in-diff
- **Problem:** The `_ExposureEdges` docstring claims it uses `frameTimes()`' edge rule, and it does not (see F1). The `_partialLock` comment asserts it is "never held while waiting on the camera", which holds only because `getResult` calls `self._future.wait` before taking the lock. That ordering is unchecked and easy to break. The `getResult` docstring says "the object partialResult() returned, if any", but the fallback in the same function can return a different object.
- **Importance:** 2 — a later reader will trust these claims.
- **Action:** fix
- **Solutions:**
  - **F6.1** Correct the `_ExposureEdges` docstring, or remove the claim once F1 is done. Reword the `getResult` docstring to mention the fallback.

### F7. Unrelated indentation fix in `asArray`

- **Where:** Camera.py `CameraTaskResult.asArray` (`return self._arr` moved inside the `with`)
- **Scope:** in-diff
- **Problem:** This is a small correct change that is easy to miss in the diff, and it goes unmentioned in the PR description. It reads as a race fix for partial updates, so it fits the task.
- **Importance:** 1 — noting only.
- **Action:** ignore
- **Solutions:**
  - **F7.1** None needed.
