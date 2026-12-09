# Duplication review: acq4/devices/Camera/Camera.py

Range: `mini-rig` 175c16bf..`claude/partial-task-results` 8fe76c61. Line numbers refer to the head version.

### F1. The rule for whether frame times come from the exposure channel is written twice

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`CameraTask._preciseTimingApplies`), 1028–1031 and 1057–1065 (`CameraTaskResult._computeFrameTimes`); used by 817–829 (`settleSpecs`) and 839–850 (`_settledFrameCount`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` is a separate copy of the branch condition inside `_computeFrameTimes`, and its docstring says it must match it ("True if CameraTaskResult.frameTimes() will take frame times from the exposure channel"). The two copies already test different things. The copy checks `"exposure" in self.bufferedChannels` and the triggered condition. `_computeFrameTimes` checks `daqResult.hasColumn("Channel", "exposure")`, the negated triggered condition, and `len(onTimes) > 0`. Today they agree closely enough, but nothing ties them together. The `triggerMode == "Normal"` branch of `_computeFrameTimes` is an empty `pass` whose comment says exposure-based timing could be added there. If someone fills it in, or changes the trigger test in only one copy, partials will report frames as settled using camera timestamps while the final result times them from the exposure channel, or the reverse. That breaks the "settled means final" guarantee for cameras without any error, and `settleSpecs` will report the wrong lag in the TaskRunner `!` report.
- **Importance:** 4. The camera's central partial-result guarantee depends on two hand-synchronized copies of one rule, and the code already invites one of them to change.
- **Action:** fix
- **Solutions:**
  - **F1.1** Have `_computeFrameTimes` branch on the same predicate: move the triggered check into one helper on the task, such as `_isTriggered()`, and call it from both `_preciseTimingApplies` and the `if/elif` at 1057–1065. The frozen legacy oracle tests will confirm the final times are unchanged.
  - **F1.2** At minimum, have `_preciseTimingApplies` and `_computeFrameTimes` read the exposure column from the same source: the daqResult column, or `bufferedChannels`, but not one each.

### F2. Exposure edge detection is reimplemented incrementally, and its off-edge rule already differs from the original it claims to copy

- **Where:** acq4/devices/Camera/Camera.py:865–903 (`_ExposureEdges`), 1037–1049 (`_computeFrameTimes`), 847 and 1045 (`triggerProtocol` start-high rule in both)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-codes the edge rule from `_computeFrameTimes`: cast to int32, difference, `> 0.5` for on-edges, and with `triggerProtocol` a high sample 0 counts as an on-edge. Its docstring says it "Uses CameraTaskResult.frameTimes()' edge rule … an off-edge, less by more than 0.5", and it uses `exd < -0.5`. `_computeFrameTimes` actually uses `exd < 0.5` (line 1048), which matches every sample that is not rising. So the docstring is false and the two copies already disagree. The off-edges currently feed only the unused `txLen`/`expLen` in `_computeFrameTimes`, so behaviour matches for now. But the incremental copy decides which frames are settled while the batch copy decides their final times. If either copy's on-edge rule or start-high rule changes without the other, frames will be published with times that differ from the final ones. The test module adds a third copy (test_camera_partial_results.py:37), so a test checking that the copies agree would not catch a change made to one of them.
- **Importance:** 3. Two copies that must agree exactly have already drifted, with a docstring saying they have not. The current harm is latent.
- **Action:** fix
- **Solutions:**
  - **F2.1** Pull the edge rule into one module-level function, for example `_edgeIndices(ex_int32, prev=None, startsHigh=False) -> (on, off)`. `_ExposureEdges.update` calls it per chunk and `_computeFrameTimes` calls it once on the whole row. Then decide which off-edge threshold is intended and state it once.
  - **F2.2** If the rules stay separate, correct the `_ExposureEdges` docstring so it does not claim to share an off-edge rule it does not use.

### F3. The camera's partial-to-final lifecycle copies ResultAccumulator's but handles failures differently

- **Where:** acq4/devices/Camera/Camera.py:764–791 (`getResult`), 793–815 (`partialResult`), 949–961 (`_isPrefixOf`, `_finish`); compare acq4/devices/DAQGeneric/resultAccumulator.py:84–89, 158–217
- **Scope:** in-diff
- **Problem:** `CameraTask` builds its own version of what `ResultAccumulator` does for DAQ channels: a completion flag checked before locking, a partial-state lock, a check that the final data agrees with what was published, and in-place completion of the published object. The shared rule, stated in the PR intent ("getResult() logs and raises instead of returning a different object"), has two implementations, and they already disagree. The accumulator logs an error and raises `RuntimeError` when settled values disagree, and it gives up after `_FINISH_LOCK_TIMEOUT` if a listener holds the result. The camera logs only a warning when the final frames do not extend the partial ones, then returns a different object. Consumers holding the partial object keep a stale one that never completes. `_finish` also waits on `self.lock` with no timeout. A future change to the failure policy in one place will not reach the other.
- **Importance:** 3. One rule is enforced two ways in one feature, and the camera's version does not match what the PR promises.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Make the camera follow the accumulator's policy: log an error and raise when `_isPrefixOf` fails, and bound the `_finish` lock wait with the same timeout constant, imported rather than redefined.
  - **F3.2** If returning a new object is intended for cameras, say so in `getResult`'s docstring and in the PR's "Loud failures" description, so the difference is a decision rather than drift.

### F4. The steps for replacing frames are repeated in three places, including a verbatim cache reset

- **Where:** acq4/devices/Camera/Camera.py:913–925 (`__init__`), 927–931 (`_clearCaches`), 933–947 (`_updatePartial`), 954–961 (`_finish`)
- **Scope:** in-diff
- **Problem:** `__init__`, `_updatePartial` and `_finish` each assign `_frames`/`_daqResult`, reset the derived caches, and call `_setSettled("frames", len(...))`. `__init__` resets the four cache fields inline, and `_clearCaches` repeats the same four lines. In this class the settled count `settlement()['frames']` is always `len(self._frames)`, so it is the same fact stored a second time, kept in step by hand at three sites. If a cache field is added to only one of `__init__`/`_clearCaches`, stale `asArray()`/`frameTimes()` values survive a partial update. If a future path assigns `_frames` without `_setSettled`, `settlement()` and `frames()` will disagree.
- **Importance:** 2. Small and easy to fix, though each copy is correct today.
- **Action:** fix
- **Solutions:**
  - **F4.1** Have `__init__` call `self._clearCaches()` instead of the four inline assignments.
  - **F4.2** Add one `_setFrames(frames, daqResult)` helper that assigns, clears caches and updates the settled count, and call it from all three sites.

### F5. `CameraTask._resultComplete` duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 784–785, 799, 804
- **Scope:** in-diff
- **Problem:** The task keeps a `_resultComplete` flag next to the result's own `isComplete()`, and `getResult` sets both by hand in the same block. `partialResult` reads the task flag outside the lock to decide whether the result is final. If any path completes or replaces `resultObj` without also setting the flag, for example by constructing `CameraTaskResult(..., complete=True)` elsewhere, partials will either keep updating a finished result or stop early. `ResultAccumulator` follows the same pattern (`_complete` beside `_result._complete`), so the pair is at least consistent across the feature.
- **Importance:** 2. Two flags with one meaning, set in one place today.
- **Action:** fix
- **Solutions:**
  - **F5.1** Replace the flag with `self.resultObj is not None and self.resultObj.isComplete()`. This also covers the case where getResult swaps in a new object, provided `isComplete()` is read on the current `resultObj`.
