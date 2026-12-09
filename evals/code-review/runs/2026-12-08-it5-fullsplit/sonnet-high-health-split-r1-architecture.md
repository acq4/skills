# Architecture review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

Lens: architecture. Assumes the change works; looks at where responsibilities sit.

### F1. "Which frames have final times" is decided in CameraTask by a second copy of CameraTaskResult's exposure-edge logic

- **Where:** acq4/devices/Camera/Camera.py:831-851 (`_preciseTimingApplies`, `_settledFrameCount`), 865-903 (`_ExposureEdges`), versus 1010-1075 (`CameraTaskResult._computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** The rule that turns recorded exposure data into frame times lives in `CameraTaskResult._computeFrameTimes`. This change adds a parallel implementation in the task, `_ExposureEdges`, to decide how many frames are safe to publish, and it does not reuse the original. The two already disagree. The docstring says `_ExposureEdges` uses "frameTimes()' edge rule" with an off-edge defined as a drop of more than 0.5. `_computeFrameTimes` still uses `exd < 0.5` for off-edges (line 1048, unchanged from base line 877), which matches every non-rising sample. `_ExposureEdges` uses `exd < -0.5`. The "settled" decision and the final frame times therefore come from different definitions of an exposure pulse. The same applies to the precise-timing predicate. `_preciseTimingApplies` re-states the `triggerMode != Normal or triggerProtocol` branch of `_computeFrameTimes` and adds a `bufferedChannels` check, but `_computeFrameTimes` does not call it. Anyone changing how frame times are derived (a new trigger mode, a fix to the off-edge rule) must edit two places in two classes, and nothing checks that the settled prefix still matches what the final computation produces. The task also now knows the internals of the result's timing algorithm (reader-thread state in `_exposureEdges`, row index lookup, `startsHigh` semantics), which the result class owns.
- **Importance:** 4 — a duplicated rule that has already diverged, in the code that decides what counts as final.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the exposure-edge detection into one shared helper (the incremental `_ExposureEdges`, or a pure function over a settled prefix) and have `_computeFrameTimes` call it. Both the "how many frames are settled" and "what are the times" questions then use one edge rule.
  - **F1.2** Make `CameraTaskResult` own the settlement decision: it exposes `settledFrameCount(arrived, daqResult)`, and the task only passes frames and DAQ data to it. Have `_preciseTimingApplies` be the single predicate that `_computeFrameTimes` also calls.
  - **F1.3** If the divergence is intentional, resolve the off-edge rule explicitly (fix `< 0.5` in `_computeFrameTimes`, or document why the two differ) so the "same rule" claim is true.

### F2. Camera partial results are driven by the DAQ reader thread through a duck-typed future and two non-blocking locks

- **Where:** acq4/devices/Camera/Camera.py:629-631, 793-816 (`partialResult`), 931-945 (`_updatePartial`), 768-791 (`getResult`); `peekAtResult` lookup at 810
- **Scope:** in-diff
- **Problem:** `CameraTask.partialResult` is invoked by the DAQ reader on its own cadence, so a camera task with no buffered DAQ channels gets no partials, and camera update timing is coupled to an unrelated acquisition path. Frames are fetched with `getattr(self._future, "peekAtResult", None)`. That duck-types the future's capability: fixed-count futures simply lack the method and silently yield no frames. Mutual exclusion is done with two layers of best-effort locking: a task-level `_partialLock.acquire(blocking=False)` and a result-level `lock.tryLock()` in `_updatePartial`. Either one can quietly skip an update. Callers then see a stale `settlement()['frames']` with no signal for why. `getResult` must also hold `_partialLock` while it builds or finishes the result, and it falls back to constructing a new `CameraTaskResult` if `_isPrefixOf` fails. That fallback logs a warning and returns a different object. The stated design is that final-result mismatches raise rather than return another object, so this path breaks the contract for consumers that hold the partial object. The machinery exists to avoid waiting on the camera thread, and each new partial-result behaviour has to be reasoned about against both locks and the reader thread.
- **Importance:** 3 — works by design but couples the camera to DAQ cadence and adds skip-on-contention synchronisation that is hard to reason about.
- **Action:** log_friction
- **Solutions:**
  - **F2.1** Give the frame-acquisition future a declared `peekAtResult` (an optional capability or a base-class method returning `[]`) instead of `getattr` probing, so fixed-count behaviour is explicit.
  - **F2.2** Replace the two try-locks with one lock owned by the result (the camera thread appends frames under it, the reader takes a snapshot), so the reader can never skip or stall an update.
  - **F2.3** Make the prefix-mismatch fallback raise, as the other device tasks do, or document that cameras are exempt from the "same object" guarantee.

### F3. CameraTaskResult is now a mutable object that clears its own caches in place and reads task internals

- **Where:** acq4/devices/Camera/Camera.py:922-960 (`_clearCaches`, `_updatePartial`, `_finish`), 965-976 (`frames`, `info`), 1010 (`frameTimes`)
- **Scope:** in-diff
- **Problem:** The result class went from an immutable value (frames and DAQ data fixed at construction) to an object mutated from the reader thread and read from GUI threads. `frames()` and `info()` read `self._frames` without the lock, `asArray()` and `frameTimes()` take it, and `_updatePartial` skips if the lock is held. Cache invalidation (`_clearCaches`) is now a correctness duty for every mutator. The result also still reaches back into `self._task.camCmd` for timing mode, so the "result" depends on the task's command dict while the task now depends on the result's frame-time algorithm (F1). This is the largest source of cross-thread reasoning the change adds to this file, and it is what makes later changes (for example adding another derived field) easy to get wrong.
- **Importance:** 2 — acceptable given the stated "partial result is the final result" design; worth noting as the cost of that choice.
- **Action:** ignore
- **Solutions:**
  - **F3.1** Pass the timing mode into the result at construction, so it no longer needs `self._task`.
  - **F3.2** Take the lock in `frames()` and `info()` for a consistent snapshot, or document which accessors are lock-free and why that is safe.
