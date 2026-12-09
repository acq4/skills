# Architecture review: acq4/devices/Camera/Camera.py (175c16b..8fe76c6)

### F1. The exposure edge-detection rule and the "precise timing applies" condition are duplicated between the streaming code and `frameTimes()`

- **Where:** Camera.py `CameraTask._preciseTimingApplies`, `_ExposureEdges` (new, ~lines 815-905); `CameraTaskResult._computeFrameTimes` (~lines 1010-1075)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements the on-edge/off-edge rule of `_computeFrameTimes` incrementally, and `_preciseTimingApplies` re-states the trigger-mode/triggerProtocol branch that decides whether `_computeFrameTimes` uses the exposure channel. The docstrings say "uses frameTimes()' edge rule", so the coupling is known but unenforced. The two already differ: the original off-edge test is `exd < 0.5`, the new code uses `exd < -0.5`; `_ExposureEdges` is not told about the `startsHigh` guard the same way. Anyone changing how frame times are derived (new trigger mode, different edge rule) must edit both places and keep the settled-frame count consistent with the final times. A mismatch makes frames count as settled before their time is final, which the "settled means final" contract forbids. Whoever maintains camera timing pays for this.
- **Importance:** 4 — hidden two-place invariant at the heart of the settled/final guarantee
- **Action:** fix
- **Solutions:**
  - **F1.1** Move edge detection and the "uses exposure timing" predicate into one helper that both `_computeFrameTimes` (over the whole row) and the incremental path (over the settled prefix) call.
  - **F1.2** Add a test that runs both over the same recordings, including the `0.5` versus `-0.5` threshold and `triggerProtocol` start-high cases, and asserts they agree.

### F2. CameraTask owns partial-result and timing-analysis state that belongs to the result object

- **Where:** Camera.py `CameraTask.partialResult`, `_settledFrameCount`, `_exposureEdges`, `_resultComplete`, `_partialLock`, `getResult`
- **Scope:** in-diff
- **Problem:** The task creates the result, owns the exposure-edge scanner, decides how many frames are settled by reading the result's DAQ array, then pushes frames in through private methods (`_updatePartial`, `_finish`, `_isPrefixOf`). `CameraTaskResult` already tracks settlement and holds the DAQ array and `frameTimes()`, so the knowledge about when frames are final is split across both classes. The task now carries a second lock (`_partialLock`) plus `_resultComplete` flag next to the result's own recursive `lock`. The result also keeps a back-reference `_task.camCmd` for the final computation. Changing settlement rules touches both classes and two locks.
- **Importance:** 3 — works, but the split makes the locking and settlement logic harder to reason about
- **Action:** log_friction
- **Solutions:**
  - **F2.1** Give `CameraTaskResult` a method such as `settleFrames(arrivedFrames, daqResult)` that owns the edge scanner and settlement count; the task only supplies arrived frames and the DAQ result.
  - **F2.2** Drop `_resultComplete` in favour of the result's own `isComplete()`.

### F3. Partial-result path reaches into a future's optional `peekAtResult` via `getattr`

- **Where:** Camera.py `CameraTask.partialResult` (the `getattr(self._future, "peekAtResult", None)` lines); `peekAtResult` at ~line 1368
- **Scope:** in-diff
- **Problem:** The camera task probes the future by duck typing and treats "no `peekAtResult`" as "fixed-count acquisition, no frames until the end". That encodes an unstated interface difference between two future types in a caller. `settleSpecs()` separately tests `fixedFrameCount` to say the same thing, so the same fact is expressed two ways. A new future type gets silently classified as "never partial".
- **Importance:** 2 — small, but a hidden capability check
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Give both future types `peekAtResult()` (returning `[]` for fixed-count) so the task calls it unconditionally.

### F4. `partialResult` silently skips work when the lock is contended, and `_updatePartial` also skips on a held result lock

- **Where:** Camera.py `partialResult` (`acquire(blocking=False)` returning `self.resultObj`), `_updatePartial` (`tryLock`)
- **Scope:** in-diff
- **Problem:** Two nested try-locks mean a partial can be dropped quietly, and the caller gets back a result whose settlement lags. This is machinery added to avoid blocking the DAQ reader on a camera consumer holding `result.lock`, e.g. a dock calling `frameTimes()` or `asMetaArray()` under the lock. The cost is non-local: any consumer that holds the result lock for long delays updates for every device, and the behaviour depends on lock timing rather than an interface.
- **Importance:** 2 — acceptable if documented, but it couples reader-thread latency to consumer behaviour
- **Action:** ignore
- **Solutions:**
  - **F4.1** Keep as is; state in `partialResult`'s docstring that updates may be skipped under contention.

### F5. Unrelated behaviour change in `asArray` and lock scope shift in `frameTimes`

- **Where:** Camera.py `CameraTaskResult.asArray` (return moved inside the `with self.lock` block), `frameTimes` / `_computeFrameTimes`
- **Scope:** in-diff
- **Problem:** `frameTimes()` now holds the lock for the whole computation, where the old code held it only while reading frames. Combined with `_updatePartial`'s try-lock, a long `frameTimes()` call (large frame lists) blocks partial updates. This lock-scope change is a consequence of the partial design that is not called out, and it moves cost to every consumer.
- **Importance:** 2 — minor, tied to F4
- **Action:** ignore
- **Solutions:**
  - **F5.1** Compute from a snapshot of frames and the DAQ result taken under the lock, then release it before the numerical work.
