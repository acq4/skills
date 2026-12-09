# Duplication review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

### F1. `_ExposureEdges` re-implements `frameTimes()`' exposure edge detection, and the copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:865–903 (`_ExposureEdges`), 1036–1049 (`_computeFrameTimes` edge extraction)
- **Scope:** in-diff
- **Problem:** Partial-result settlement decides how many frames are final by counting exposure pulses with its own incremental copy of the edge rule (on-edge `exd > 0.5`, index +1; sample 0 counts as an on-edge when `triggerProtocol` and `ex[0] > 0.5`). The final frame times come from a separate copy of that rule in `_computeFrameTimes`. "Settled means final" depends on the two agreeing: if one copy changes (a different threshold, scaling before the int32 cast, different handling of the first sample), frames get marked settled whose final times then differ, or are held back for no reason. Nothing ties the two together. The docstring says `_ExposureEdges` "uses CameraTaskResult.frameTimes()' edge rule", but the off-edge half is already different: `_ExposureEdges` uses `exd < -0.5` (a true falling edge), while `frameTimes()` uses `exd < 0.5` (every sample that is not rising). The on-edge half matches today. So the comment's claim is partly false, and the code shows how easily the copies drift.
- **Importance:** 3 — two copies of a rule that must agree for the PR's central guarantee to hold, and they have already drifted once
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the on-edge rule (with the starts-high case) into one helper, e.g. `_exposureOnEdgeIndices(ex, startsHigh, offset)`. Call it from `_computeFrameTimes` and from `_ExposureEdges.update`, so a change to the rule reaches both.
  - **F1.2** At minimum, fix the `_ExposureEdges` docstring so it does not claim the off-edge rule is shared. Add a test that runs `_ExposureEdges` and `frameTimes()` over the same exposure trace and checks that they find the same on-edges.

### F2. `_preciseTimingApplies()` copies the condition under which `frameTimes()` uses exposure times

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 1024–1027 and 1058–1066 (`_computeFrameTimes` exposure / trigger-mode branches)
- **Scope:** in-diff
- **Problem:** `settleSpecs()` and `_settledFrameCount()` rely on `_preciseTimingApplies()`, whose docstring says it is "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". It recomputes that from `camCmd` (triggerMode != Normal or triggerProtocol) and from `"exposure" in self.bufferedChannels`. `frameTimes()` makes its own decision from the same `camCmd` keys, written as the negated condition, and from `daqResult.hasColumn("Channel", "exposure")`. These are two copies of one decision, using different sources for the "exposure present" half. If the trigger-mode logic in `frameTimes()` changes (say a new trigger mode, or the empty "Normal mode" guess branch gets filled in), settlement goes on treating camera timestamps as final while the stored times come from exposure pulses, or the other way round. `triggerProtocol` is also read from `camCmd` in five places (lines 670, 690, 835, 847, 1045, 1059).
- **Importance:** 3 — must stay in step with the final-time computation for settled frames to be final, and nothing enforces that
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` branch on `self._task._preciseTimingApplies()`, or on a shared predicate over `camCmd`, instead of re-deriving the trigger condition. Then one definition controls both the settlement and the final times.

### F3. The "fixed frame count delivers no partial frames" rule is encoded two different ways

- **Where:** acq4/devices/Camera/Camera.py:809–811 (`partialResult`, `getattr(self._future, "peekAtResult", None)`), 821–822 (`settleSpecs`, `self.fixedFrameCount is not None`)
- **Scope:** in-diff
- **Problem:** `settleSpecs()` reports `frames` as never settling (delay inf) based on `fixedFrameCount`. `partialResult()` withholds frames based on whether the future has a `peekAtResult` method. The two only agree because the fixed-count path happens to use an `asynch(...)` future without that method. If that future type, or the frame-acquisition future, changes which methods it has, the TaskRunner `!` report and the frames actually published will disagree.
- **Importance:** 2 — a latent drift between the advertised spec and the published data; the fix is easy
- **Action:** fix
- **Solutions:**
  - **F3.1** Gate `partialResult()` on `self.fixedFrameCount is not None` (the same test `settleSpecs()` uses) instead of probing for `peekAtResult`.

### F4. `CameraTask._resultComplete` duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 783–785, 799, 804; `SettlementMixin._setComplete` used at 924 and 960
- **Scope:** in-diff
- **Problem:** The task keeps its own boolean for "result is final" alongside the result's `isComplete()` flag. The two are only kept in step by hand: both are set inside the `_partialLock` block of `getResult()`, one through `_finish()` or `__init__(complete=True)` and the other by direct assignment. Any future path that completes or replaces `resultObj` without setting the other flag would let `partialResult()` keep publishing a finished object, or let `getResult()` redo the final computation.
- **Importance:** 2 — a mirrored flag that has to be kept in step by hand; easy to remove
- **Action:** fix
- **Solutions:**
  - **F4.1** Replace `_resultComplete` with `self.resultObj is not None and self.resultObj.isComplete()`.

### F5. Three ways to put a `CameraTaskResult` into the same state

- **Where:** acq4/devices/Camera/Camera.py:912–924 (`__init__` cache fields and the `complete=True` branch), 927–931 (`_clearCaches`), 954–961 (`_finish`), 777–783 (`getResult` choosing constructor vs `_finish`)
- **Scope:** in-diff
- **Problem:** `_clearCaches()` repeats the four cache assignments in `__init__`, so a cache added to one place and not the other would keep stale data across partial updates. Separately, "complete with these frames" is written twice: in `__init__(complete=True)` (`_setSettled` + `_setComplete`) and in `_finish()`. `getResult()` picks between them, so both must stay identical.
- **Importance:** 2 — small, local repetition with an obvious fix
- **Action:** fix
- **Solutions:**
  - **F5.1** Have `__init__` call `self._clearCaches()` instead of assigning the cache fields itself.
  - **F5.2** Have the `complete=True` path in `__init__` call `self._finish(frames, daqResult)`, or have `getResult()` always build an incomplete result and then `_finish()` it, so completion is defined in one place.
