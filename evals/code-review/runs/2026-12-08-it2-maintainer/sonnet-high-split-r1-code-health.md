# Code-health review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

Requirement forcing the most complexity: a camera result must be publishable while the task runs, yet the published object must be the final object. Frame times are only final once the exposure-channel data that explains them has settled. So the change adds a second, incremental implementation of exposure-pulse detection (`_ExposureEdges`), a "does precise timing apply" predicate, and a frame-settling policy. Almost all of the maintenance risk is in how those duplicate logic that already lives in `CameraTaskResult._computeFrameTimes`.

### F1. Exposure-pulse detection and the "precise timing" decision now exist twice and have already drifted

- **Where:** acq4/devices/Camera/Camera.py:834-851 (`_preciseTimingApplies`), :865-905 (`_ExposureEdges`), :1021-1075 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_computeFrameTimes` decides precise timing with an inline `triggerMode == "Normal" and not triggerProtocol` test and a `hasColumn("Channel", "exposure")` test. `_preciseTimingApplies` re-states the same decision with a different second condition (`"exposure" in self.bufferedChannels`). `_ExposureEdges` re-implements on-edge detection, and its docstring says it uses "CameraTaskResult.frameTimes()' edge rule", which is not accurate. `_computeFrameTimes` finds off-edges with `exd < 0.5` (any non-rising sample), while `_ExposureEdges` uses `exd < -0.5`. The off-times in `_computeFrameTimes` feed only the unused `txLen`/`expLen`, so frame times are unaffected today. Neither copy is tied to the other by code or by a test of the actual pulse rule. The "settled means final" guarantee depends on the two staying equivalent. Whoever next edits `_computeFrameTimes` (for example to fix the `< 0.5` off-edge oddity or use the off-times) will silently change what counts as a settled frame, with no signal. The channel is also addressed by name in one (`daqResult["Channel":"exposure"]`) and by row index in the other (`data[self._row, ...]`).
- **Importance:** 4 — the correctness of the central guarantee rests on two copies of subtle logic staying in step, and the docstring misstates the relationship.
- **Action:** fix
- **Solutions:**
  - **F1.1** Have `_computeFrameTimes` take its on-edges and the precise-timing decision from the same helpers the partial path uses (a shared edge function plus `_preciseTimingApplies`), so there is one definition of "pulse" and of "precise timing".
  - **F1.2** If sharing is too invasive, correct the `_ExposureEdges` docstring to state exactly which rule it copies (on-edges only), add a test that runs both on the same traces and asserts they agree, and have `_preciseTimingApplies` call a single predicate that `_computeFrameTimes` also uses.

### F2. "Is this a fixed-count acquisition" is answered two different ways

- **Where:** acq4/devices/Camera/Camera.py:809-812 (`getattr(self._future, "peekAtResult", None)`), :822-823 (`self.fixedFrameCount is not None` in `settleSpecs`)
- **Scope:** in-diff
- **Problem:** `settleSpecs` knows a fixed-count task via `self.fixedFrameCount`, while `partialResult` infers it from whether the future happens to have a `peekAtResult` method. The comment ("fixed-count acquisitions deliver their frames only at the end") is the only link. If the fixed-count future gains `peekAtResult` (it is natural to add), partials start publishing frames that `settleSpecs` reports as never updating, and the dock report and the data disagree. The test fake `FakeFixedFuture` is built to omit the method, which encodes the coupling in test code instead of in the production code.
- **Importance:** 3 — a hidden duck-typing contract between two methods of the same class.
- **Action:** fix
- **Solutions:**
  - **F2.1** In `partialResult`, branch on `self.fixedFrameCount is not None` (arrived = `[]`) and call `self._future.peekAtResult()` directly otherwise.

### F3. Completion is tracked in three places and the "partial is final" contract is broken quietly in the camera

- **Where:** acq4/devices/Camera/Camera.py:629-631, :765-791 (`getResult`), :797-815 (`partialResult`)
- **Scope:** in-diff
- **Problem:** `CameraTask` keeps `resultObj`, `_resultComplete`, and the result's own `isComplete()`; they must be set together under `_partialLock`, and `partialResult` re-checks `_resultComplete` three times (before, after taking the lock, and via the early return) to stay correct. `resultObj` is also a public-looking attribute that is `None`, then an incomplete result, then the final result, and `partialResult()` can return `None` through two different early exits. `getResult` also has a fallback that logs a warning and builds a new `CameraTaskResult` when the frames do not extend the partial. Other devices, per the stated intent, log and raise when the final data disagree with what was published, because a published object that is silently replaced breaks every consumer holding the old one. The camera does the opposite, and that difference is not explained anywhere.
- **Importance:** 3 — extra state and a policy that differs from the other device tasks; manageable now but easy to get wrong later.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Drop `_resultComplete` and use `self.resultObj is not None and self.resultObj.isComplete()`, so there is one source of truth.
  - **F3.2** Decide whether the not-a-prefix fallback should raise like the DAQ path. If replacement is deliberate (late frames can reorder), say why in a comment at the fallback.

### F4. `_updatePartial` silently drops updates when the result lock is busy, and frame times are recomputed over the whole run each time

- **Where:** acq4/devices/Camera/Camera.py:928-941 (`_updatePartial`), :1008-1075 (`frameTimes`/`_computeFrameTimes`), :972-985 (`asArray`)
- **Scope:** in-diff
- **Problem:** `_updatePartial` returns without doing anything if a consumer holds `self.lock`. Because `_clearCaches` runs on every change, each dock call to `asMetaArray()` after a partial re-concatenates all frames and recomputes frame times over the entire exposure trace. Frame data cost grows with the run length for every partial. The skip also means settlement can lag by one chunk while a consumer holds the lock, which is a behavior a future reader will not expect from a function called "update". The camera dock only needs the newest frame today, so this is latent rather than live.
- **Importance:** 2 — acceptable now; becomes a surprise if another consumer calls `asMetaArray()` on every partial.
- **Action:** log_friction
- **Solutions:**
  - **F4.1** Note in the `_updatePartial` docstring that a skipped update is made up by the next partial, and keep the `asMetaArray` cost in mind if more consumers are added.

### F5. Partial and empty results lack `validFrames`; the lag report for frames understates

- **Where:** acq4/devices/Camera/Camera.py:970-973 (`info`), :815-826 (`settleSpecs`)
- **Scope:** in-diff
- **Problem:** `info()` returns `{}` when there are no settled frames, so the "every result records `validFrames`" invariant has an exception at exactly the first partials, and consumers must special-case it. `settleSpecs` reports the exposure channel's delay for `frames` in the precise case, but a frame is only settled after its pulse completes (on and off edge) and its frame object has arrived, so the stated lag is a lower bound. The `exposure is None` branch (`math.inf`) appears unreachable, since `_preciseTimingApplies` already requires `exposure` in `bufferedChannels`, and it hides a possible inconsistency instead of failing.
- **Importance:** 2 — small contract gaps that cost consumers a special case or a slightly wrong report.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Return `{"validFrames": 0}` (plus `preciseTiming`) for an empty result, or document the `{}` exception beside the other `validFrames` rule.
  - **F5.2** Replace the `exposure is None` branch with `specs["exposure"]`.

### F6. Related changes (not issues)

- Hoisting the lock out of `frameTimes` into `_computeFrameTimes`, and moving `return self._arr` inside the lock in `asArray`, are small and needed for the in-place result, so they are in scope.
- `_ExposureEdges` keeps its running state on the task (`self._exposureEdges`) rather than on the result. This is fine now, but note that the incremental state and the result it describes have different lifetimes.
