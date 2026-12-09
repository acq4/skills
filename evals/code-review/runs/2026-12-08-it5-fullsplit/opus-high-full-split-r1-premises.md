# Premises review: acq4/devices/Camera/Camera.py

Range: `175c16bf4865ef90eb7ad8f97aedd5739e20091d..8fe76c61063b6a874f7cd31ecf585bdf91723002` (mini-rig..claude/partial-task-results), scoped to `acq4/devices/Camera/Camera.py`. Lens: premises.

Three requirements push most of the complexity into the camera change:

1. A frame counts as "settled" only once its timing is final (the exposure pulse is seen).
2. The partial result must be the same object that `getResult()` returns.
3. Partial results are pulled by DAQ reader threads, but the camera's settle spec does not reflect that.

### F1. Holding frames until their exposure pulses settle makes partial `frameTimes()` exact, but nothing reads it

- **Where:** acq4/devices/Camera/Camera.py:818–851 (`settleSpecs`, `_preciseTimingApplies`, `_settledFrameCount`), 865–903 (`_ExposureEdges`), 906–911 (class docstring), 1012–1050 (`_computeFrameTimes`, unchanged edge rule)
- **Scope:** in-diff
- **Problem:** The intent says frames "count as settled only once the DAQ exposure data explaining their timing has settled". The only property this buys is that `frameTimes()` / `asMetaArray()` on a partial result already hold the final times. Two consumers read camera partials, and neither uses that property:
  - The camera dock (`Camera/taskGUI.py:117–132`) reads only `frames()[-1].data()`.
  - `AnalysisModule.newPartialFrame` is a no-op, and no analysis module overrides it.

  A `Frame`'s image data is final when it arrives. Only the derived time axis depends on the DAQ. The `getResult()` check does not test the property either: the camera's final check is frame identity (`_isPrefixOf`), not times. So the partial-times guarantee is checked only by the unit test `test_partial_frame_times_are_final_times`.

  What the premise costs:
  - **A second copy of `frameTimes()`' edge rule.** `_ExposureEdges` re-implements it and `_preciseTimingApplies` mirrors its branch condition, so all three must change together.
  - **The copy has already drifted.** The `_ExposureEdges` docstring says it uses frameTimes' rule with off-edges at "less by more than 0.5". `frameTimes()` actually uses `exd < 0.5` (line 1048), and its off-times feed only `txLen`/`expLen`, which are never used.
  - **A stricter rule than needed.** "Complete pulse" (an on-edge followed by an off-edge) is not something `frameTimes()` depends on. Frame i's time is `onTimes[i]`, which is final as soon as its rising edge has settled. Waiting for the falling edge adds one exposure length of lag to the live image for no benefit. The test oracle `completePulses` repeats the drifted rule and calls it "what frameTimes() would see as complete".
  - **The most intricate camera code is the least verified.** The intent says the camera has not been tested on real hardware; this logic runs only against mocks.
  - **Live image lag.** In triggered modes the live image always trails by the exposure channel's settle delay.

  Without the premise, frames settle on arrival, and partial `frameTimes()`/`asMetaArray()` are documented as provisional (or return camera timestamps until `isComplete()`). That removes `_ExposureEdges`, `_preciseTimingApplies`, `_settledFrameCount`, the `_exposureEdges` state, the "waits for the exposure channel" branch of `settleSpecs`, and roughly five tests.
- **Importance:** 3 — about 80 lines plus tests, including a drifting copy of a rule, all to guarantee something no consumer reads.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Weaken "settled" for `'frames'` to "image data final". Settle every arrived frame, and document (or enforce) that the time axis is final only once `isComplete()`. Then delete `_ExposureEdges`, `_preciseTimingApplies` and `_settledFrameCount`.
  - **F1.2** If exact partial times must stay, settle on rising edges only (drop the off-edge requirement). Derive the shared edge rule from one helper that `_computeFrameTimes` also uses, so the two cannot drift. Fix the `_ExposureEdges` docstring.

### F2. The same-object contract adds state and a fallback to the camera, and the fallback breaks the PR's own rule for failures

- **Where:** acq4/devices/Camera/Camera.py:629–631, 764–791 (`getResult`), 793–816 (`partialResult`), 916–964 (`complete=` flag, `_updatePartial`, `_isPrefixOf`, `_finish`)
- **Scope:** in-diff
- **Problem:** The PR requires a device's partial result to be the object `getResult()` will return, filled in place. For the camera this forces:
  - a `_resultComplete` flag
  - a `_partialLock` with double-checked reads on both paths
  - a `complete=False` constructor mode
  - in-place `_finish()`
  - `_isPrefixOf()` and a fallback branch

  For DAQ results, identity avoids copying a full-length buffer on every chunk. The camera gets no such saving: a partial `CameraTaskResult` only holds references to `Frame` objects and the shared DAQ array, so a fresh lightweight object per partial costs about nothing. On consumers:
  - `Manager.Task.addPartialResultHandler` tells handlers to read the object "only until fn returns".
  - The camera dock already resets its state in `handleResult`.
  - No in-tree consumer relies on the partial object later turning into the final one.

  The fallback (line 778) logs a warning and returns a *different* object when the final frames do not extend the partial ones. `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` locks this in. The stated intent says the opposite: "getResult() logs and raises instead of returning a different object" (DAQ's `resultAccumulator._fail` does raise). So the camera adds code for the contract and then quietly breaks it in the one case where it matters.
- **Importance:** 3 — the cost is moderate, the camera gets no benefit, and it is inconsistent with the stated rule for failures.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Let device tasks declare that their partial is a snapshot rather than the final object; LaserTask already falls outside the contract. For the camera, build a `CameraTaskResult(frames[:n], daqResult, complete=False)` per partial and keep the base `getResult()` unchanged. That drops `_resultComplete`, `_finish` and `_isPrefixOf`.
  - **F2.2** If identity stays universal, make the camera follow the stated rule: log and raise in the non-prefix case instead of returning a new object, and update the test to match.

### F3. The camera says its frames update with 0 s delay, but camera partials only flow when some DAQ task in the run is reading in chunks

- **Where:** acq4/devices/Camera/Camera.py:818–829 (`settleSpecs`, the "camera timestamps" branch); related: acq4/devices/NiDAQ/nidaq.py:253–268, acq4/Manager.py:1366–1380
- **Scope:** in-diff (cause partly outside-diff)
- **Problem:** Camera partials only arrive when some DAQ task's reader thread calls `emitPartialResults()` (the docstring says so: "there are no partials unless the task records buffered DAQ channels"). That only happens when a NiDAQ task has a chunk handler. Yet `settleSpecs` returns `SettleSpec(0.0, "camera timestamps")` whenever timing is not precise. That includes the case where the run has no buffered DAQ input at all (`test_no_daq_channels_settles_every_arrived_frame`), and the case where NiDAQ declined chunking because the interval is not shorter than the acquisition. The TaskRunner `!` report lists only components with `not spec.updates`. So a camera-only task with an "Update every" interval set shows no live image and no explanation, which is exactly the situation the indicator is meant to explain. The settle-spec contract describes when a component becomes final, but it gets read as "will update during the run", and that second meaning depends on a delivery mechanism the camera does not control.
- **Importance:** 3 — the user-facing diagnostic is wrong in a plausible setup (camera recording with updates turned on and no DAQ inputs).
- **Action:** fix
- **Solutions:**
  - **F3.1** In `Manager.Task.settleSpecs`, when no device task installed a chunk handler, mark every component as not updating (reason "no buffered DAQ channels drive partial results"). Only the Manager can see whether any task pumps partials.
  - **F3.2** At minimum, have `CameraTask.settleSpecs` report `math.inf` for `'frames'` when its own DAQ part has no buffered channels and the parent task has no other DAQ input, so the `!` report shows the gap.
