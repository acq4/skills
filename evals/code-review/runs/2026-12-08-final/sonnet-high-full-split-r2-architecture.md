Architecture review of `acq4/devices/Camera/Camera.py`, `175c16bf..8fe76c61` (branch claude/partial-task-results), architecture lens.

### F1. The exposure-pulse rule is implemented twice, and the two copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:865–905 (`_ExposureEdges`), 1012–1090 (`_computeFrameTimes`, edge detection at 1041 and 1048), 831–837 (`_preciseTimingApplies`), 1055–1060
- **Scope:** in-diff
- **Problem:** Which frames count as settled is decided by `_ExposureEdges`, a second implementation of the edge detection that `_computeFrameTimes` uses to compute the final frame times. Its docstring says it follows `frameTimes()`' rule, but the two off-edge rules differ. `_ExposureEdges` uses `exd < -0.5`. `_computeFrameTimes` uses `exd < 0.5`, which marks every sample that is not a rising edge. The final times and the "settled frame" count are therefore derived from different definitions of a complete pulse. The PR's central promise is that the partial result is the final result, and this duplication is the part most likely to break it. Any later fix to one rule will silently desynchronise the other. `_preciseTimingApplies()` likewise restates the "triggered or triggerProtocol, with an exposure channel" condition that `_computeFrameTimes` tests inline at 1055–1060, again with a different check for the channel (`bufferedChannels` vs `daqResult.hasColumn`). The result class and the task each carry their own copy of "does precise timing apply". The next person to change frame timing has to know to edit both places.
- **Importance:** 4 — a duplicated rule that is already inconsistent sits under the feature's main correctness invariant
- **Action:** fix
- **Solutions:**
  - **F1.1** Make `_ExposureEdges` (or a small helper beside it) the only edge detector. `_computeFrameTimes` would feed the whole exposure row through it (or a shared pure function), and a single `usesExposureTiming(camCmd, channels)` helper would replace the inline condition and `_preciseTimingApplies`. If the `< 0.5` off-edge rule is an old bug, correcting it is then a one-place change.
  - **F1.2** If the final computation must stay as is, move both implementations into one module with a test that feeds identical traces through both and compares them. That makes the divergence visible instead of silent.

### F2. The task drives the result through underscore-private methods, with two completion flags and two locks that can silently skip updates

- **Where:** acq4/devices/Camera/Camera.py:629–632, 764–790, 793–816, 933–961
- **Scope:** in-diff
- **Problem:**
  - `CameraTask` calls `_updatePartial`, `_isPrefixOf` and `_finish` on `CameraTaskResult`. The lifecycle (create, grow, finish, prefix check) is split across two classes by convention only. The class that owns the invariant (settled counts never shrink, frames are a prefix of the final) does not enforce it. The task checks the prefix in `getResult()` and the result trusts its caller.
  - Completion state is duplicated: `CameraTask._resultComplete` and `CameraTaskResult.isComplete()`/`_complete`. They are set together under `_partialLock`, and the task reads its own flag lock-free at 799/804. They can only agree by discipline.
  - Synchronisation is layered. The task has `_partialLock` (non-blocking acquire, so a reader skips the partial if `getResult` is running). The result has a recursive `lock` and `_updatePartial` uses `tryLock()` and silently returns. A consumer that is reading `frameTimes()` or `asArray()` (both take `result.lock`) therefore causes the reader to drop that chunk's frame and settlement update with no trace in `partialResultErrors`. `Task.partialResultErrors` is the PR's stated reporting channel for this kind of failure. The consequence is that frame partials lag exactly when a consumer is actively using them, and the lag is not reported or bounded.
  - Together this makes the camera result the most lock-heavy part of the feature, with three locks in play: `taskLock` (not held), `_partialLock` and `result.lock`, plus the accumulator lock reached via `DAQGenericTask.partialResult`. It is hard for the next maintainer to reason about.
- **Importance:** 3 — works as intended, but the invariants and the lock ordering are held in the caller's head, and updates can be dropped silently
- **Action:** fix
- **Solutions:**
  - **F2.1** Move the completion and prefix-check protocol into `CameraTaskResult` behind one public-to-the-package method such as `result.advance(frames, daqResult)` and `result.complete(frames, daqResult)`. The result owns the settlement monotonicity and prefix check, the task only decides when to call it, and the duplicated `_resultComplete` flag goes away (use `resultObj.isComplete()`).
  - **F2.2** Replace the two-level locking with one lock on the result and a short critical section that only swaps in references (frames list, daqResult) and clears caches. Readers would take the same lock briefly instead of making the writer skip.
  - **F2.3** At minimum, count skipped updates and surface them through the existing partial-result error reporting.

### F3. Camera partials are driven by DAQ reader-thread callbacks, and the camera device now depends on DAQ internals

- **Where:** acq4/devices/Camera/Camera.py:793–816 (docstring "Called on DAQ reader threads"), 839–852
- **Scope:** in-diff
- **Problem:** Frame partials exist only if the camera task also records buffered DAQ channels, because `partialResult()` is invoked from the DAQ reader. In the other cases, including a camera task with no DAQ channels, there are no frame partials at all, although the camera's own frames and timestamps could settle independently. Frame arrival is a camera-thread event, but it is polled from an unrelated thread whose cadence is the DAQ chunk size. `_settledFrameCount` also reads the DAQ result's layout directly: `listColumns("Channel").index("exposure")`, `asarray()` row indexing and `settlement().get("exposure")`. The camera task therefore knows the DAQ result's array layout and how its settlement counts are named. The PR lists "tasks with no buffered DAQ channels get none" as a known limit, but the cause is a structural coupling rather than a missing feature. The camera and the DAQ will have to change together.
- **Importance:** 3 — an accepted limitation, but the coupling will make the next change to either side (for example DAQ-less cameras, or a different chunking scheme) harder
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Log the friction: partial delivery should be driven by the producer of the data (camera frames) or by a task-level scheduler, not piggy-backed on one device's reader thread.
  - **F3.2** Have `DAQGenericTask` expose a small accessor ("settled prefix of channel X as an array and its count") so the camera does not index into the result array itself.

### F4. The task asks the same question two ways: `fixedFrameCount` in `settleSpecs()` and `getattr(self._future, "peekAtResult", None)` in `partialResult()`

- **Where:** acq4/devices/Camera/Camera.py:808–812, 820–822
- **Scope:** in-diff
- **Problem:** `settleSpecs()` branches on `self.fixedFrameCount is not None` to say that frames arrive only at the end. `partialResult()` finds out the same thing by duck-typing whether the future has `peekAtResult`, a method that exists only on the frame-acquisition future (Camera.py:1368) and that the test fake for the fixed-count future deliberately lacks. The two answers agree only because the two future types happen to differ in that one way. A future type gaining `peekAtResult`, or the fixed-count path changing, would make the declared settle spec and the actual behaviour disagree. The interface also returns a full copy of the frame list on every chunk.
- **Importance:** 2 — small, but it creates a hidden coupling between a config flag and an unrelated method's existence
- **Action:** fix
- **Solutions:**
  - **F4.1** Branch on `self.fixedFrameCount` in `partialResult()` as `settleSpecs()` does, and call `peekAtResult()` directly.
  - **F4.2** Or give both future types a `peekAtResult()` that returns `[]` for fixed-count acquisitions, so callers need no branch.

### F5. `getResult()` falls back to a different object where the feature's design says to fail loudly, so the "partial is final" invariant is enforced per device

- **Where:** acq4/devices/Camera/Camera.py:775–787
- **Scope:** in-diff
- **Problem:** The stated design is that if a published partial is inconsistent with the final data, `getResult()` raises rather than returning a different object. The camera does the opposite. If `_isPrefixOf` fails it logs a warning and builds a new `CameraTaskResult`. Consumers that kept the partial object (docks, analysis modules, handlers) then hold an object that never completes, and nothing marks it as failed (compare the DAQ side's `partialsFailed` flag). The invariant ("the object you got from `partialResult()` is the object `getResult()` returns, or the task fails") is enforced in each device with its own policy, rather than once in the shared `Task`/`SettlementMixin` layer. Each new device then has to choose its own failure behaviour.
- **Importance:** 3 — a policy inconsistency within the feature, on a path that should be rare but is the one that matters when it happens
- **Action:** ask_human
- **Solutions:**
  - **F5.1** Raise (or mark the result as failed) consistently with the DAQ devices, so a consumer holding the partial object learns the partial will not complete.
  - **F5.2** Keep the fallback but have it flag the abandoned partial object (for example by completing it in a failed state), and record that in `partialResultErrors`.
  - **F5.3** Move the prefix and identity check into a shared helper next to `SettlementMixin` so every device gets the same policy.
