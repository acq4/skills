# Architecture review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

### F1. The rule for when a frame's time is final sits in a second copy of frameTimes()' exposure logic, and the two copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:831–853 (`_preciseTimingApplies`, `_settledFrameCount`), 865–903 (`_ExposureEdges`), 1012–1084 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** "Settled" for frames is only correct if it matches how `_computeFrameTimes()` picks frame times. But the change works this out in separate code. `_preciseTimingApplies()` copies the trigger condition from `_computeFrameTimes()`. `_ExposureEdges` copies the edge detection, and its docstring says it "uses CameraTaskResult.frameTimes()' edge rule". The off-edge rule is already different: `_computeFrameTimes()` uses `exd < 0.5` (line 1048), which also matches flat samples, while `_ExposureEdges` uses `exd < -0.5`. Correctness also rests on an unstated invariant: frames up to `completePulses()` get times from `onTimes` and never from the `framePeriod` extrapolation, which keeps changing as more pulses arrive. That invariant can only be seen by reading inside `_computeFrameTimes()`. Anyone who later changes how frame times are computed (trigger modes, the missed-first-edge handling, the extrapolation) has to know a second implementation in `CameraTask` must change with it. Otherwise frames can be reported as settled before their times are actually final, and no error is raised.
- **Importance:** 4. Two implementations of the same domain rule, already out of step, and the "settled means final" guarantee depends on them agreeing.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move edge extraction and the "precise timing applies" test into one helper used by both `_computeFrameTimes()` and the partial path, for example `_ExposureEdges` with a whole-record mode that frameTimes calls. Then the count of final frames and the computed times come from the same edges.
  - **F1.2** At minimum, make `CameraTaskResult` own the question "how many leading frames have final times for this daqResult". That puts the rule next to `_computeFrameTimes()` instead of in the task, and the docstring claim should be fixed to match the actual off-edge rule.

### F2. The camera task has its own partial/final protocol that does not match the DAQ accumulator's: on a mismatch it logs a warning and returns a different object, where the DAQ accumulator raises

- **Where:** acq4/devices/Camera/Camera.py:764–791 (`getResult`), 793–816 (`partialResult`), 933–961 (`_updatePartial`, `_isPrefixOf`, `_finish`)
- **Scope:** in-diff
- **Problem:** The stated design says that if settled data disagrees with the final data, `getResult()` "logs and raises instead of returning a different object". `ResultAccumulator.getResult()` (acq4/devices/DAQGeneric/resultAccumulator.py:158–175) does this, and it also takes its lock with a timeout and fails if a listener holds it too long. `CameraTask` writes the same protocol again by hand: a non-blocking `_partialLock`, a `tryLock` on the result, a prefix check, and `_finish`. It also handles a mismatch differently. Line 778 logs a warning and hands back a new `CameraTaskResult`, so consumers holding the partial object keep a stale object that will never complete. `_finish` takes `self.lock` with no timeout, so a consumer holding the result lock blocks `getResult()` with no time limit. Every device that adds partials will copy one of these two versions, and consumers can't rely on one contract (same object, or a loud failure).
- **Importance:** 4. It breaks the cross-device contract the feature advertises, and a protocol duplicated per device will keep drifting.
- **Action:** fix
- **Solutions:**
  - **F2.1** Make the camera follow the accumulator's contract: log an error and raise on a prefix mismatch, and acquire the result lock with the same timeout.
  - **F2.2** Move the shared "publish the in-place object, finish it once, fail loudly if final does not extend settled" steps into `SettlementMixin` or a small helper in `acq4/util/partial_results.py`, so both `ResultAccumulator` and `CameraTaskResult` use it.

### F3. `partialResult()` tells the two acquisition modes apart by duck-typing the future instead of using `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` treats "has no `peekAtResult`" as meaning a fixed-count driver acquisition. But the task already records that choice in `self.fixedFrameCount`, and `settleSpecs()` (line 820) uses `fixedFrameCount` for the same decision. If a fixed-count driver future ever gains a `peekAtResult` (or a streaming future loses it), the reported settle spec and the actual partial behaviour separate without any error. The comment documents a property of the future types rather than the interface.
- **Importance:** 3. A hidden coupling to the shape of the future classes, worth noticing.
- **Action:** fix
- **Solutions:**
  - **F3.1** Branch on `self.fixedFrameCount is not None` (as `settleSpecs()` does) and call `self._future.peekAtResult()` directly otherwise.

### F4. Partial updates are silently skipped whenever any consumer holds the result's lock

- **Where:** acq4/devices/Camera/Camera.py:801, 933–947
- **Scope:** in-diff
- **Problem:** The partial path takes two locks without blocking (`_partialLock.acquire(blocking=False)` and `self.lock.tryLock()`). If either is busy, it returns the old object without updating it. `frameTimes()` now holds `self.lock` for the whole computation (line 1009). So a dock or analysis module reading `frameTimes()`/`asArray()` on the published result stops the reader thread from advancing settlement. Nothing reports the skip: no `partialResultErrors`, no lag figure in the settle specs. Consumers can't tell "no new frames" apart from "update skipped because I was reading". This ties how fresh the data is to how consumers lock, and it is hard to reason about for anyone adding consumers.
- **Importance:** 2. Each skip delays only one partial and the next chunk catches up, but it adds more locking machinery that someone has to reason about.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Build the new frame list and settled count outside the result lock, and swap them in under a short critical section that does not need consumers to release `self.lock` (for example a separate small state lock), so a long `frameTimes()` read cannot stall settlement.
