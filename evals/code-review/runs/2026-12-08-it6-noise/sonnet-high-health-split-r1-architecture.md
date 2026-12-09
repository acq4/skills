# Architecture review: acq4/devices/Camera/Camera.py

Base 175c16bf4865ef90eb7ad8f97aedd5739e20091d (mini-rig), head 8fe76c61063b6a874f7cd31ecf585bdf91723002 (claude/partial-task-results). Lens: architecture. Scope: Camera.py only.

### F1. The exposure-pulse timing rule now lives in two places, in two classes, and the copies already differ

- **Where:** acq4/devices/Camera/Camera.py:831–838 (`CameraTask._preciseTimingApplies`), 841–850 (`_settledFrameCount`), 865–902 (`_ExposureEdges`), and 1033–1062 (`CameraTaskResult._computeFrameTimes`, unchanged logic)
- **Scope:** in-diff
- **Problem:** Which frames are "settled" is decided by `CameraTask`, using a new incremental edge detector (`_ExposureEdges`). How those frames get their final times is decided by `CameraTaskResult._computeFrameTimes`, with its own inline edge detection and its own inline copy of the "triggered and exposure channel present" predicate. The settling rule is only correct if it matches the timing rule exactly. Nothing enforces that, and the two already differ. `_ExposureEdges`' docstring says it follows "frameTimes()' edge rule", with an off-edge being a drop of more than 0.5 (`exd < -0.5`). But `_computeFrameTimes` still finds off-edges with `exd < 0.5` (line ~1051), which matches almost every sample. For anyone changing the timing rule, such as how frame 0 is handled, how extra frames are extrapolated, or which edge counts, there is now a second place to change, and nothing flags the omission. The result is frames reported settled whose times later move, or frames held back that were already final. `_preciseTimingApplies` also repeats the `triggerMode`/`triggerProtocol` condition that `_computeFrameTimes` tests separately at ~1058.
- **Importance:** 4 — a settled-means-final guarantee rests on two hand-synchronised implementations of one rule, and they already disagree.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the exposure-edge and precise-timing logic into one helper owned by neither class (an `ExposureTiming` object). `_computeFrameTimes` would use its on/off edge times, and `_settledFrameCount` would use its incremental `completePulses()`. Both would share one predicate for "precise timing applies".
  - **F1.2** If the rewrite is deferred, have `_computeFrameTimes` call `CameraTask._preciseTimingApplies()` and the same edge-detection function, and add a test that settled counts agree with the final `frameTimes()` for the same exposure record.

### F2. CameraTask drives CameraTaskResult through private methods, with a back-reference in the other direction

- **Where:** Camera.py:773–781 (`_isPrefixOf`, `_finish`), 807–813 (`_updatePartial`), 931 (`self._task = task`), 1033–1062 (`self._task.camCmd`)
- **Scope:** in-diff
- **Problem:** `CameraTask` holds the result's lifecycle (create incomplete, update, check prefix, finish) by calling `_`-prefixed methods on `CameraTaskResult`. `CameraTaskResult` in turn reads `self._task.camCmd`, so the two classes are mutually dependent. The result's contract is split: the task owns "when is it settled" and "does the final data extend the partial one", while the result owns the storage and the lock. This makes the result hard to construct or test without a task. The new tests already build `CameraTaskResult(None, frames, None)` and `CameraTaskResult(makeTask(NORMAL), …)`, which is a symptom. Changes to the result's caching or locking now have to be checked against the task's call sequence.
- **Importance:** 3 — works, but the seam is awkward and widens the surface a future change must keep in step.
- **Action:** log_friction
- **Solutions:**
  - **F2.1** Make the lifecycle methods public on the result, with documented semantics (`extendWith`, `complete`, `extends`). Pass the two `camCmd` values the result needs (trigger mode and protocol) at construction instead of the task.
  - **F2.2** Fold F1.1 in: the timing helper is what the result would need from the task, so the back-reference can go once it exists.

### F3. Machinery added to keep partial updates from blocking: two locks, a skip-on-contention path, and a duplicated "complete" flag

- **Where:** Camera.py:629–631, 765–787 (`getResult`), 793–813 (`partialResult`), 934–946 (`_updatePartial`, `tryLock`)
- **Scope:** in-diff
- **Problem:** The change adds `_partialLock` (a non-blocking acquire on the task) on top of the result's recursive `lock` (`tryLock` in `_updatePartial`). It also adds `_resultComplete` on the task, which duplicates the result's own `isComplete()` and is read outside any lock as a double-check. `partialResult()` returns the unchanged `resultObj` whenever either lock is busy. Each lock exists because a reader thread must never wait on the camera or a consumer. The `peek`/`_updatePartial` path therefore silently skips updates under contention, and the consumer cannot tell a skipped update from "nothing new". Anyone adding a field to the result now has to decide which of three pieces of state (`_partialLock`, `lock`, `_resultComplete`) guards it. `info()` and `frames()` read `_frames` without the lock.
- **Importance:** 3 — the synchronisation is limited to this file and probably sound, but it is the machinery the lens asks to be called out, and it raises the cost of every later change to the result.
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Use `resultObj.isComplete()` instead of `_resultComplete`, and publish new frame lists by swapping an immutable tuple so readers need no lock.
  - **F3.2** Use a single lock on the result, taken briefly in `_updatePartial`, and drop `_partialLock` if the camera wait in `getResult` is moved outside it.

### F4. Fixed-count handling is split between an `if` in `settleSpecs` and a `getattr` duck-type in `partialResult`

- **Where:** Camera.py:807–809, 821–823
- **Scope:** in-diff
- **Problem:** "A fixed-count acquisition has no frames until the end" is encoded twice, in different ways. `settleSpecs` tests `self.fixedFrameCount is not None`. `partialResult` instead probes the future with `getattr(self._future, "peekAtResult", None)`. The real `FrameAcquisitionFuture` defines `peekAtResult` even for fixed counts (line ~1368), so its fixed-count case only works if the future returns nothing early. The test fake only simulates fixed-count by omitting the method. The task is reaching into the future's capabilities rather than asking it. A future subclass that defines `peekAtResult` for a fixed count would make `settleSpecs` and the actual partial data disagree.
- **Importance:** 2 — a small coupling, easy to fix, with little cost today.
- **Action:** fix
- **Solutions:**
  - **F4.1** Branch on `self.fixedFrameCount` in `partialResult` too and call `peekAtResult()` directly otherwise. Then `settleSpecs` and `partialResult` share one condition.

### F5. `getResult` swaps in a new result object on mismatch, which is looser than the contract the rest of the PR states

- **Where:** Camera.py:774–781
- **Scope:** in-diff
- **Problem:** The stated design is that the partial result is the final result and that a mismatch is a loud failure, with `getResult()` raising rather than returning a different object. For cameras, a mismatch logs a warning and constructs a fresh `CameraTaskResult`. Consumers holding the partial object then hold something that is not the final result, and nothing reports this through `partialResultErrors` as the DAQ path does. The contract for "what a mismatch means" is therefore defined per device rather than once in the partial-results machinery. A consumer relying on identity must handle both. The fallback can hide a real ordering bug.
- **Importance:** 3 — an inconsistency between devices in the one invariant the feature relies on.
- **Action:** ask_human
- **Solutions:**
  - **F5.1** Raise the same error as the DAQ path, or report through the shared partial-result error channel, instead of replacing the object.
  - **F5.2** Keep the fallback, but document it as the intended camera behaviour in the shared partial-results contract and test it explicitly.
