# Review: acq4/devices/Camera/Camera.py, mini-rig (175c16bf) .. claude/partial-task-results (8fe76c61)

Lens: combined.

**What the change is for:** a camera task can now publish its result while it runs. Frames count as settled only once their final time is known; when timing is precise, that means once the DAQ exposure pulse explaining the frame has settled.

**The requirement that forces the most complexity:** the partial result must be *the same object* that `getResult()` later returns, and every settled frame must already carry its final, bit-identical time. Because of this, Camera.py now has two locks, with a `tryLock`-and-skip on the reader side; an incremental exposure-edge scanner (`_ExposureEdges`) that re-derives the rules `_computeFrameTimes` applies; a separate trigger predicate (`_preciseTimingApplies`); and a prefix check with a fallback in `getResult()`. Most findings below are places where one of those pieces does not quite match the contract it serves or the code it copies.

I checked these and found no problem:
- Lock ordering is `_partialLock` then `result.lock`, and the reader side never blocks, so there is no deadlock.
- Partial frames are always a prefix of the future's final list, because `peekAtResult` copies an append-only list.
- Settled frame times equal the final times: frame i < completePulses always gets onTimes[i], and spurious edges from unsettled zero samples can only fall after the settled prefix.
- `bufferedChannels` and `daqResult.hasColumn('exposure')` agree, because every buffered channel becomes a result column.
- Unsettled DAQ samples are zeros, not NaN, so `astype(int32)` raises no cast warnings.

### F1. Camera `getResult()` breaks the stated "loud failure" contract: it swaps in a new object with a warning, and can wait forever on a held result lock

- **Where:** acq4/devices/Camera/Camera.py:764–791 (esp. 776–783), 954–961
- **Scope:** in-diff
- **Problem:** The PR says: "If settled values, layout or dtype disagree with the final data, or a chunk listener holds the result too long, `getResult()` logs and raises instead of returning a different object." The DAQ side does this: `resultAccumulator` has `_FINISH_LOCK_TIMEOUT = 2.0`, logs an error and raises `RuntimeError`. The camera does neither:
  - If the final frames do not extend the partial, it logs a *warning* and returns a brand-new `CameraTaskResult`. This is intended: `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` asserts it.
  - Every consumer that kept the partial object keeps an object that never becomes `isComplete()`. That includes the TaskRunner camera dock (keyed by `id(result)`), analysis modules and programmatic handlers.
  - `_finish` takes `with self.lock:`. That is pyqtgraph's `Mutex.lock()`, which retries `tryLock(5000)` forever. A partial-result consumer holding `result.lock` (for example during a long `asMetaArray()` on a big recording) therefore stalls `getResult()` with no limit and no log.
  - For whoever maintains this, two device families now handle the same failure in opposite ways, and the PR text says only one of them exists.
- **Importance:** 3 — the fallback path is hard to reach today (frames are append-only), but it contradicts the published API contract, and the unbounded wait is a real stall mode.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Match the DAQ path: log an error and raise `RuntimeError` when the frames are not a prefix, and acquire `result.lock` with a timeout (`tryLock(timeoutMs)`), raising if it expires.
  - **F1.2** If the camera is meant to differ, say so in the `getResult()` docstring and in the PR description, and complete the stale partial object too (`_finish`), so holders of it are not left with an incomplete object.

### F2. "Settled means final" for frames depends on two hand-kept copies of the exposure-timing rules

- **Where:** acq4/devices/Camera/Camera.py:831–837 vs 1057–1061 (trigger predicate); 865–900 vs 1038–1046 (on-edge rule and the `triggerProtocol`/`ex[0] > 0.5` first-edge rule)
- **Scope:** in-diff
- **Problem:** Two pairs of code must stay in sync:
  - `_preciseTimingApplies()` re-states the trigger condition that `_computeFrameTimes` tests inline, in inverted form.
  - `_ExposureEdges` re-implements the on-edge rule (`int32` diff > 0.5) and the "camera triggered the DAQ, so sample 0 counts as an edge" rule.

  Neither copy refers to the other in code; only `_ExposureEdges`' docstring mentions `frameTimes()`. Someone who later changes `frameTimes()` will not know that the settle logic must change with it. Examples: fixing the edge threshold, handling a different trigger mode, or changing how the first frame is anchored. If they miss it, frames get published as settled with times that the final result then rewrites. That is exactly the invariant the PR advertises. The tests outside this file do cover the parametrised modes (`test_partial_frame_times_are_final_times`, `test_settled_frames_follow_complete_pulses_across_chunks`), which limits the risk. Even so, the code itself should carry the coupling.
- **Importance:** 3 — the long-term maintenance hazard sits right on the PR's central guarantee. The tests reduce it but do not remove it.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` call one shared trigger predicate (for example, move `_preciseTimingApplies`' trigger test into a helper that both call). Have both code paths get on-edge indices from one module-level function, e.g. `_exposureOnEdges(ex_int32, startsHigh)`. `_ExposureEdges` can still apply it incrementally.

### F3. `_ExposureEdges` docstring misstates the off-edge rule used by `frameTimes()`

- **Where:** acq4/devices/Camera/Camera.py:865–871 vs 1048
- **Scope:** in-diff
- **Problem:** The docstring says it "Uses CameraTaskResult.frameTimes()' edge rule: ... (an off-edge, less by more than 0.5)". But `frameTimes()` defines off-edges as `exd < 0.5`, which matches nearly every sample. Its `offTimes` feed only the dead `txLen`/`expLen` values (see F4). The "complete pulse" criterion is the camera code's own choice, not something it inherits from `frameTimes()`. A reader who trusts the comment and tries to "align" the two could break one of them.
- **Importance:** 2 — a false comment, with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F3.1** Say that only the on-edge and first-sample rules are shared with `frameTimes()`. Describe the off-edge requirement as this scanner's own completeness criterion.

### F4. Partial results now routinely run `frameTimes()`' dead, warning-emitting computations

- **Where:** acq4/devices/Camera/Camera.py:1048–1055, 1074–1077
- **Scope:** in-diff (function body re-indented by this change; the logic is older)
- **Problem:** Several computations warn on short traces:
  - `txLen` and `expLen` are computed and never used.
  - `expLen` takes the mean of an empty slice whenever `len(onTimes) <= 1`.
  - `framePeriod` divides 0/0 when one frame and one pulse exist.

  Before this change these only ran on a finished record. Now any consumer that calls `frameTimes()`/`asMetaArray()` on an early partial (one settled frame, one pulse) gets "Mean of empty slice" and "invalid value encountered in scalar divide" `RuntimeWarning`s. I confirmed both with numpy. The new tests hide this with an autouse fixture that ignores *all* `RuntimeWarning`s ("frameTimes() takes means of empty slices for short traces; it always has"). That fixture would also hide any real numeric warning in the code under test.
- **Importance:** 2 — noisy logs for partial consumers, and the tests are kept quiet by suppression rather than by fixing the cause. The fix deletes dead code.
- **Action:** fix
- **Solutions:**
  - **F4.1** Delete the unused `txLen`/`expLen` (and the `offTimes` that only feeds them). Compute `framePeriod` from camera times only when `len(times) > 1`. Then drop the blanket `RuntimeWarning` suppression from the tests.

### F5. "Fixed-count acquisitions have no partial frames" is decided two different ways

- **Where:** acq4/devices/Camera/Camera.py:809–811 vs 821–822
- **Scope:** in-diff
- **Problem:**
  - `settleSpecs()` keys on `self.fixedFrameCount is not None`.
  - `partialResult()` duck-types on whether the future happens to lack `peekAtResult` (`getattr(..., None)`).

  If `driverSupportedFixedFrameAcquisition` or `asynch` ever returns a future that has `peekAtResult`, partial frames would appear while `settleSpecs` still reports `inf`, "frames arrive when acquisition ends". The reverse also holds: a continuous future without the method would silently publish nothing.
- **Importance:** 2 — a latent inconsistency, with an obvious one-line fix.
- **Action:** fix
- **Solutions:**
  - **F5.1** Use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`.

### F6. `info()['preciseTiming']` on a partial reflects cache state, not the result

- **Where:** acq4/devices/Camera/Camera.py:925–929, 967–977
- **Scope:** in-diff
- **Problem:** `_clearCaches()` resets `_frameTimesPrecise` to False on every partial update. `info()` reports it without computing frame times. So a partial consumer that calls `info()` (now advertised along with `validFrames`) sees `preciseTiming: False` for a precise-timing task, unless something else called `frameTimes()` since the last update. The value flips between partials. `storeResult` is unaffected because it calls `asMetaArray()` first. This was latent before the change, but nothing used to read `info()` on a changing result.
- **Importance:** 2 — wrong metadata visible to the newly supported partial consumers. The fix is easy.
- **Action:** fix
- **Solutions:**
  - **F6.1** In `info()`, take `self.lock` and call `self._computeFrameTimes()` before reading `_frameTimesPrecise`.
