# Review: acq4/devices/Camera/Camera.py, mini-rig (175c16bf) .. claude/partial-task-results (8fe76c61)

Lens: combined (what goes wrong once merged, plus what a long-term maintainer would want changed).

**What the change is for:** a camera task can now publish partial results while it runs. `partialResult()` returns the same `CameraTaskResult` that `getResult()` will finish, holding only frames whose times are already final.

**Requirement that forces the most complexity:** "settled means final" for frames whose timing comes from the DAQ exposure channel. Because of it the camera has to hold frames back until their exposure pulse has completed in the settled DAQ prefix. That needs a second, incremental copy of `frameTimes()`' edge detection (`_ExposureEdges`), a gate deciding when precise timing applies (`_preciseTimingApplies`, which has to stay in step with `frameTimes()`' branch conditions), and a two-lock protocol so the reader thread never waits on the camera.

### F1. A final result that does not extend the partial is swapped for a new object with only a warning, breaking the PR's "loud failure" contract

- **Where:** acq4/devices/Camera/Camera.py:774–785 (`CameraTask.getResult`)
- **Scope:** in-diff
- **Problem:** The stated intent says that when settled data disagree with the final data, `getResult()` "logs and raises instead of returning a different object". The camera path does the opposite: if `_isPrefixOf(frames)` fails, it logs a warning, builds a new `CameraTaskResult` and returns it. Anyone who kept the partial object (TaskRunner camera dock, `AnalysisModule.newPartialFrame` consumers, programmatic handlers) still holds an object that never becomes complete: `isComplete()` stays False forever, and its settled frames were never final. A consumer that waits for `isComplete()` on the object it was handed will hang or silently drop the run. A test enshrines this (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`), so it is deliberate. That makes it a contract question rather than a slip, but the camera now disagrees with what the PR promises for every other device.
- **Importance:** 3. Rare in practice, because frames come from `peekAtResult()` copies of the same list. When it does happen, the published contract is broken quietly, which is exactly what the "loud failures" design set out to prevent.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Raise, as the DAQ path does, after logging. This keeps the camera consistent with the PR's stated guarantee.
  - **F1.2** If returning a new object is the intended camera behaviour, mark the abandoned partial complete (or flag it, like `partialsFailed`) and say in the PR text that the camera is the exception.

### F2. Partials make `frameTimes()` routinely take means of empty slices, emitting RuntimeWarnings from the DAQ reader thread

- **Where:** acq4/devices/Camera/Camera.py:1046–1050 (`txLen`, `expLen` in `_computeFrameTimes`), reached from partials via `asMetaArray()` / `frameTimes()`
- **Scope:** in-diff (the function was restructured in this change; the dead code itself is older)
- **Problem:** `txLen` and `expLen` are computed and never used. `expLen` is `offTimes[1:len(onTimes)] - onTimes[1:...]` averaged. With exactly one settled frame, which is the normal state of the first precise-timing partial, that slice is empty and numpy emits "Mean of empty slice" and "invalid value" RuntimeWarnings. Before this change, `frameTimes()` ran once, on a full record. Now any consumer that renders a partial (the camera dock shows the newest settled frame) runs it on short prefixes, so the warnings show up in normal runs. The new test file already has to suppress `RuntimeWarning` around `frameTimes()` for this reason (test_camera_partial_results.py:25–27). That is a sign the noise is real and is being hidden, not fixed.
- **Importance:** 3. Log noise on every early partial in precise-timing mode, and a test that suppresses warnings wholesale could hide real ones.
- **Action:** fix
- **Solutions:**
  - **F2.1** Delete the unused `txLen`/`expLen` computations (and the now-unused `offTimes`), then drop the `warnings.catch_warnings` in the test.

### F3. `_ExposureEdges` claims to use `frameTimes()`' edge rule, but its off-edge rule is different

- **Where:** acq4/devices/Camera/Camera.py:866–871 (docstring), 892–895; compare 1043 (`inds = np.argwhere(exd < 0.5)`)
- **Scope:** in-diff
- **Problem:** The docstring says an off-edge is a sample that is "less by more than 0.5", following `frameTimes()`. But `frameTimes()` treats every sample that does not rise as an off-edge (`exd < 0.5`, not `< -0.5`). Settlement does not depend on `frameTimes()`' off-edges, so the counts happen to agree. Still, the docstring states a correspondence that is false. A maintainer who "fixes" either rule to match the comment, or fixes the pre-existing `exd < 0.5` bug in `frameTimes()`, gets no warning that the two implementations are coupled. The agreement tests (`_complete_pulses` reference in the test file) check pulse counts, not the edge rules.
- **Importance:** 2. The comment is misleading but there is no behavioural bug today.
- **Action:** fix
- **Solutions:**
  - **F3.1** Reword the docstring: on-edges follow `frameTimes()`'s rule; off-edges are only used here to decide that a pulse has completed.
  - **F3.2** Better long-term: have `frameTimes()` and `_ExposureEdges` share one on-edge helper, so the frame-to-pulse correspondence lives in one place.

### F4. Cache invalidation in `_updatePartial` depends on an unstated invariant

- **Where:** acq4/devices/Camera/Camera.py:933–946 (`_updatePartial`)
- **Scope:** in-diff
- **Problem:** `changed = daqResult is not self._daqResult` is always False after the first partial, because the DAQ publishes the same `TaskResultArray` and fills it in place. So `_frameTimes`/`_marr` are only cleared when the frame count grows, even though the exposure data under them keeps changing. That is correct only because the settled frames' times depend solely on settled exposure samples, which never change. Nothing in the code says so. A later change that settles frames differently, or that puts DAQ-derived data into `_marr`, would serve stale caches.
- **Importance:** 2. Correct today, but fragile, and the reason cannot be recovered from reading the method.
- **Action:** fix
- **Solutions:**
  - **F4.1** Drop the identity check and invalidate only on frame growth, with a one-line comment giving the invariant (cached times cover only settled frames, whose exposure samples are final).

### F5. `_preciseTimingApplies` duplicates `frameTimes()`' branch condition

- **Where:** acq4/devices/Camera/Camera.py:830–837 vs 1052–1059
- **Scope:** in-diff
- **Problem:** Whether frames are held back depends on `_preciseTimingApplies()`. Whether their final times are precise depends on a separately written condition inside `_computeFrameTimes()` (`triggerMode != "Normal" or triggerProtocol`, plus an exposure column). The two match today. If one changes without the other, partial frames get published as settled with camera-timestamp times, and the final result then rewrites them with exposure times. Nothing checks for that.
- **Importance:** 2. A drift hazard for whoever next touches the trigger-mode logic.
- **Action:** fix
- **Solutions:**
  - **F5.1** Have `_computeFrameTimes()` call `self._task._preciseTimingApplies()` (or a shared predicate) for its triggered-mode branch, so the two cannot diverge.
