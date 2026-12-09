# Code-health review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

**What the change is for:** make `CameraTask` publish, while the task runs, the same `CameraTaskResult` object that `getResult()` will later return, holding only frames whose times are final.

**Requirement that forces the most complexity in:** "frames count as settled only once the DAQ exposure data explaining their timing has settled." To meet it, the camera task needs a second, incremental copy of the exposure-edge detection in `frameTimes()` (`_ExposureEdges`), a second copy of the "is precise timing used?" decision (`_preciseTimingApplies`), and a two-lock handshake between the reader thread and `getResult()`.

---

### F1. The incremental exposure-edge detector copies `frameTimes()`'s edge rule, and the two copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:865–905 (`_ExposureEdges`), 1036–1053 (`_computeFrameTimes` edge extraction)
- **Scope:** in-diff
- **Problem:** Whether a frame counts as settled depends on `_ExposureEdges` finding the same pulses that `_computeFrameTimes()` will later use to time that frame. The rule now exists twice, in two different shapes (incremental with a carried `_last` sample, and whole-array). The docstring says `_ExposureEdges` "Uses CameraTaskResult.frameTimes()' edge rule", but that is already untrue for off-edges: `_ExposureEdges` uses `exd < -0.5`, while `_computeFrameTimes` uses `inds = np.argwhere(exd < 0.5)`, which matches every sample that isn't a rising edge. Rising edges and the `triggerProtocol`/`ex[0] > 0.5` special case match today, but nothing ties the two together. Anyone who later fixes or tunes the timing code in `frameTimes()` (for example the `< 0.5` off-edge rule) will silently change what "settled" means without touching `_ExposureEdges`, or the reverse. The comment also tells the next reader the two are equivalent when they are not.
- **Importance:** 4 — a published contract ("settled means final") depends on two hand-synced implementations that have already drifted, and a comment claims otherwise.
- **Action:** fix
- **Solutions:**
  - **F1.1** Make `_ExposureEdges` the single source of edges: have `_computeFrameTimes` run it over the whole exposure row (or share a small `exposureEdges(ex, startsHigh)` helper both call) so on/off indices come from one place.
  - **F1.2** At minimum, correct the docstring to state the off-edge difference, and add a test that feeds the same exposure trace through both paths and checks that the on-edge indices agree.

### F2. When the final frames don't extend the partial, the camera warns and returns a different object; DAQ tasks raise

- **Where:** acq4/devices/Camera/Camera.py:774–785; compare acq4/devices/DAQGeneric/resultAccumulator.py:160–175
- **Scope:** in-diff
- **Problem:** The PR states the policy as "Loud failures … `getResult()` logs and raises instead of returning a different object", and the DAQ accumulator does exactly that. `CameraTask.getResult()` instead logs a warning and builds a new `CameraTaskResult`. Any consumer that kept the partial object (the camera dock, `AnalysisModule.newPartialFrame` consumers) is left holding an object that never becomes `isComplete()`, and nothing says so beyond a warning. Having two failure policies for one cross-device contract means every consumer has to cope with both, and future device authors have no single rule to copy. Similarly, `_finish()` waits on `self.lock` with no limit, while the DAQ side gives up after `_FINISH_LOCK_TIMEOUT`.
- **Importance:** 4 — the API contract differs by device type, and the camera variant fails quietly in exactly the case the contract calls loud.
- **Action:** fix
- **Solutions:**
  - **F2.1** Log an error and raise, as `ResultAccumulator` does, and give `_finish` a lock timeout in line with `_FINISH_LOCK_TIMEOUT`.
  - **F2.2** If returning a fresh object is the intended camera behaviour, record that in the `partialResult`/`getResult` contract in `Device.py` so consumers know they must handle it, and mark the stale partial complete-with-error rather than leaving it pending forever.

### F3. The "does precise timing apply?" decision is restated instead of shared

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 1055–1062 (`_computeFrameTimes` trigger-mode branch), 1023–1026 (`hasColumn("Channel","exposure")`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` claims to say when `frameTimes()` will use the exposure channel, but it re-derives that answer with different inputs. It checks `"exposure" in self.bufferedChannels`, while `frameTimes()` checks `daqResult.hasColumn(...)`. Its trigger test is a re-spelled negation of the `triggerMode == "Normal" and not triggerProtocol` branch. Also, `frameTimes()` only marks timing precise when `len(onTimes) > 0`. If either copy changes, settleSpecs and settled-frame counting stop matching the times actually stored, and nothing would catch it.
- **Importance:** 3 — the same kind of hazard as F1, but a smaller surface.
- **Action:** fix
- **Solutions:**
  - **F3.1** Pull the trigger-mode predicate into one method and call it from both `_computeFrameTimes` and `_preciseTimingApplies`.

### F4. Fixed-count acquisitions are detected two different ways

- **Where:** acq4/devices/Camera/Camera.py:809–811 (`getattr(self._future, "peekAtResult", None)`), 821 (`self.fixedFrameCount is not None`)
- **Scope:** in-diff
- **Problem:** `settleSpecs()` branches on `fixedFrameCount`. `partialResult()` instead duck-types on whether the future happens to have `peekAtResult`, which works only because the `asynch(...)` future used for fixed-count acquisition lacks that method. If someone adds `peekAtResult` to that future type, or wraps `FrameAcquisitionFuture`, the two would disagree about whether frames settle during the run.
- **Importance:** 2 — easy fix with a clear benefit.
- **Action:** fix
- **Solutions:**
  - **F4.1** Use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`, and drop the comment, since the condition then states itself.

### F5. Two locks and three try-lock early returns make the partial-result path hard to reason about

- **Where:** acq4/devices/Camera/Camera.py:631 (`_partialLock`), 793–815 (`partialResult`), 935–948 (`_updatePartial` tryLock), 774–785 (`getResult`)
- **Scope:** in-diff
- **Problem:** A partial update can be skipped silently at three points: `_partialLock` busy, `_resultComplete` already set (checked both before and after the lock), and `result.lock` busy in `_updatePartial`. Each skip leaves `settlement()['frames']` stale until the next chunk, which is fine, but none of the reasons is written down in one place. The only explanation is a `_partialLock` comment saying it is "never held while waiting on the camera". Yet `getResult()` does hold `_partialLock` while `_finish` blocks on `result.lock`. That is safe only because `partialResult` never blocks on `_partialLock`. A maintainer adding a blocking acquire anywhere in this path could deadlock the reader thread against `getResult()`.
- **Importance:** 3 — the design is sound now, but the invariants it depends on live in the reviewer's head.
- **Action:** fix
- **Solutions:**
  - **F5.1** Write the lock ordering (`_partialLock` before `result.lock`; the reader thread never blocks on either) and the "skipping a partial is harmless" rationale in one comment on `partialResult`.
  - **F5.2** Consider dropping the inner `tryLock` in `_updatePartial`, since `_partialLock` already serializes producers, so only consumer readers can contend for `result.lock`. If it is kept, say why.

### F6. Cache reset is written out twice in CameraTaskResult

- **Where:** acq4/devices/Camera/Camera.py:917–921 (`__init__`), 927–931 (`_clearCaches`)
- **Scope:** in-diff
- **Problem:** `__init__` assigns the same four cache fields that `_clearCaches` resets. A fifth cache added later must be remembered in both places.
- **Importance:** 2 — trivial fix.
- **Action:** fix
- **Solutions:**
  - **F6.1** Call `self._clearCaches()` from `__init__`.

### F7. `CameraTaskResult(..., complete=False)` is a boolean flag that switches the constructor's mode

- **Where:** acq4/devices/Camera/Camera.py:913–925, 806
- **Scope:** in-diff
- **Problem:** The same constructor builds either a finished result or an empty pending one. This works, but `CameraTaskResult(self, [], daqResult, complete=False)` reads less clearly than a named constructor would.
- **Importance:** 1 — fine to notice.
- **Action:** ignore
- **Solutions:**
  - **F7.1** A `CameraTaskResult.pending(task, daqResult)` classmethod, if the class gets touched again.
