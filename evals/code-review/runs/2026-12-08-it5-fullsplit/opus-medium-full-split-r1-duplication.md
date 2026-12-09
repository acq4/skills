# Duplication review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Line numbers are for the head commit.

### F1. Exposure edge detection is written twice, and the two copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:865–902 (`_ExposureEdges`), 1036–1049 (`CameraTaskResult._computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements the pulse detection in `_computeFrameTimes`: an int32 cast, the diff, `exd > 0.5` for on-edges, and the "sample 0 counts as an on-edge when `triggerProtocol` is set and it is above 0.5" rule. The camera's "settled means final" promise depends on these copies matching. A frame is published as settled only once `_ExposureEdges` has seen its pulse, and that is only right if `frameTimes()` finds the same on-edges. The two copies have already drifted on off-edges. The docstring says `_ExposureEdges` "Uses CameraTaskResult.frameTimes()' edge rule", where an off-edge is a drop of more than 0.5. `_ExposureEdges` does use `exd < -0.5` (line 895), but `_computeFrameTimes` uses `exd < 0.5` (line 1048), which matches every sample that doesn't rise. So the docstring's claim is false today. The off-edge mismatch happens not to change frame times, because `offTimes` only feeds `txLen`/`expLen`, which are never used. But the next edit to either copy's on-edge or first-sample rule will quietly publish "settled" frames whose times change later. Nothing ties the copies together, and the frozen-oracle tests compare final data, not partial frame times against final frame times.
- **Importance:** 3 — two copies of a correctness-critical rule with no shared code, already out of step, and documented as identical.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the edge rule into one helper that returns on-edge and off-edge indices for a block of int32 samples, with an optional previous sample, and call it from both `_ExposureEdges.update` and `_computeFrameTimes`. At minimum, fix the docstring so it states the real difference in off-edges.
  - **F1.2** Add a test that, for a chunked exposure trace, checks every frame counted as settled has the same time in the partial `frameTimes()` as in the final one.

### F2. "Will frame times come from the exposure channel?" is decided in two places using different facts

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 1043–1045 and 1057–1069 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` repeats the trigger condition that `_computeFrameTimes` writes as its negation (`triggerMode == "Normal" and not triggerProtocol` → `pass`). It then decides whether exposure data exists from `"exposure" in self.bufferedChannels`, while `_computeFrameTimes` checks `daqResult.hasColumn("Channel", "exposure")`. Its docstring promises it matches `frameTimes()` exactly. If the trigger rule changes in one place only, or the column exists without being buffered (or the reverse), two things can go wrong. `settleSpecs()` and `_settledFrameCount` might trust camera timestamps while `frameTimes()` later rewrites them from the exposure trace, so settled times change. Or frames might be held back that never needed to wait.
- **Importance:** 3 — a second copy of a branch condition that the settled-frame guarantee depends on.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` call `self._task._preciseTimingApplies()`, or a shared `_triggered(camCmd)` predicate, instead of its own trigger test, so one function owns the decision.

### F3. Task-level `_resultComplete` flag duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** `CameraTask._resultComplete` records the same fact as `self.resultObj.isComplete()` from `SettlementMixin`. Both are set together in `getResult` today. But both `getResult` and `partialResult` branch on the task flag, while consumers read the result's flag. Any future path that completes or replaces `resultObj` without updating both breaks things. For example, `partialResult` might keep updating a finished object, or `getResult` might recompute and replace the object consumers already hold.
- **Importance:** 2 — kept in step by hand today, and easy to remove.
- **Action:** fix
- **Solutions:**
  - **F3.1** Replace the flag with a small `_isResultComplete()` that returns `self.resultObj is not None and self.resultObj.isComplete()`.

### F4. "Fixed-count acquisitions have no partial frames" is encoded twice in different ways

- **Where:** acq4/devices/Camera/Camera.py:809–811 (`partialResult`, via `getattr(self._future, "peekAtResult", None)`), 821–822 (`settleSpecs`, via `self.fixedFrameCount is not None`), 711–731 (where the future type is chosen)
- **Scope:** in-diff
- **Problem:** `settleSpecs()` says frames never settle mid-run when `fixedFrameCount` is set. `partialResult()` reaches the same outcome only because the fixed-count future happens to have no `peekAtResult`. If the fixed-count future gains `peekAtResult`, or a non-fixed future loses it, the reported `SettleSpec` and the actual partial behaviour disagree, and the TaskRunner `!` report becomes wrong.
- **Importance:** 2 — agrees by construction today, but through two unrelated signals.
- **Action:** fix
- **Solutions:**
  - **F4.1** Branch in `partialResult` on `self.fixedFrameCount is not None`, the same test `settleSpecs` uses, and treat a missing `peekAtResult` as an error instead.

### F5. Cache reset and "install frames + settle" steps are repeated

- **Where:** acq4/devices/Camera/Camera.py:918–921 vs 927–931 (`__init__` vs `_clearCaches`), 940–945 vs 956–960 (`_updatePartial` vs `_finish`)
- **Scope:** in-diff
- **Problem:** `__init__` resets the four cache fields itself instead of calling `_clearCaches()`. A cache added later to one list and not the other would be left stale, or never initialised. `_updatePartial` and `_finish` each assign frames/daqResult, clear caches and call `_setSettled("frames", ...)`.
- **Importance:** 2 — small, local, with an obvious fix.
- **Action:** fix
- **Solutions:**
  - **F5.1** Call `self._clearCaches()` from `__init__`. Optionally add a private `_install(frames, daqResult)` that both `_updatePartial` and `_finish` use.

### F6. `triggerProtocol` lookup is repeated across the task and result

- **Where:** acq4/devices/Camera/Camera.py:835, 847, 1045, 1059 (and the existing 670, 690)
- **Scope:** in-diff
- **Problem:** `self.camCmd.get("triggerProtocol", False)` is read in several places with the same default. Each copy is trivial. Together they are part of the F1/F2 rule set that has to agree.
- **Importance:** 1 — fine to notice; it goes away if F1/F2 are fixed.
- **Action:** ignore
- **Solutions:**
  - **F6.1** A `triggerProtocol` property on `CameraTask`, used by the result through `self._task`.
