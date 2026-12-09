# Review: acq4/devices/Camera/Camera.py, mini-rig (175c16bf) .. claude/partial-task-results (8fe76c61)

Lens: combined (correctness and code health). Scope: acq4/devices/Camera/Camera.py only. I read the callers and helpers too: DAQGenericTask/ResultAccumulator, SettlementMixin, FrameAcquisitionFuture.peekAtResult, Camera taskGUI.handlePartialResult, and the list of tests in test_camera_partial_results.py.

### F1. When the final frames do not extend the partial, getResult() quietly returns a different object, which goes against the PR's own failure rule

- **Where:** acq4/devices/Camera/Camera.py:774–785, 950–953
- **Scope:** in-diff
- **Problem:** The stated intent says that when settled data disagrees with the final data, `getResult()` "logs and raises instead of returning a different object". The camera does the opposite. It logs a warning, builds a fresh `CameraTaskResult` and returns that. The object handed to every partial handler is never `_finish`ed, so `isComplete()` on it stays False for good. Any consumer that kept the partial object, relying on "the partial result *is* the final result", is left holding a stale, incomplete result, and the only sign is a log line. `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` locks this behaviour in, so it looks deliberate. Either way the camera breaks the contract that DAQ devices keep. In normal use the case should not happen: `peekAtResult()` copies an append-only list, and the future resolves with that same list. A warning is too quiet for a case that only shows up when something is genuinely broken.
- **Importance:** 3 — goes against the PR's stated guarantee for one device type. It is rare, but it hides a real bug when it happens.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Raise (after logging), the way ResultAccumulator does on a settled-value mismatch, and change the test to expect the raise.
  - **F1.2** If a new object really is wanted, call `_setComplete()` on the old partial object too (or flag it), and state the exception in the PR description and in `getResult()`'s docstring.

### F2. The frame-timing rules exist twice and are kept in step by hand; the docstring that claims they match is wrong

- **Where:** acq4/devices/Camera/Camera.py:832–838 (`_preciseTimingApplies`), 865–906 (`_ExposureEdges`), 1036–1069 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** Whether a frame is settled depends on getting two things exactly the same as `_computeFrameTimes`: (a) when precise timing applies, and (b) where the on-edges fall. The change re-implements both instead of sharing them. `_preciseTimingApplies` repeats the trigger test (`triggerMode != "Normal" or triggerProtocol`) that `_computeFrameTimes` writes as its inverse. `_ExposureEdges` repeats the `exd > 0.5`, `+1` index and `triggerProtocol and ex[0] > 0.5` rules. The `_ExposureEdges` docstring says it "Uses CameraTaskResult.frameTimes()' edge rule", including off-edges at "less by more than 0.5". But `_computeFrameTimes` actually finds off-edges with `exd < 0.5`, which matches every sample that is not rising. So the claim is false for off-edges. (The difference does not change frame times today, because `offTimes` only feeds the unused `txLen`/`expLen`.) If either copy changes, for example someone fixes that `< 0.5`, or adds a trigger mode, or changes the triggerProtocol first-edge rule, partial frames will be published with times that differ from the final ones. Only `test_partial_frame_times_are_final_times` / `test_final_matches_legacy` would notice, and only for the modes they cover. Whoever next touches frame timing pays for this.
- **Importance:** 3 — two copies of a rule that "settled means final" depends on, plus a comment that claims something the code does not do.
- **Action:** fix
- **Solutions:**
  - **F2.1** Pull a single helper out of `_computeFrameTimes`, e.g. `_usesPreciseTiming(camCmd)` and an on-edge-index function. Have `_ExposureEdges` and `_computeFrameTimes` both call it.
  - **F2.2** At minimum, fix the docstring so it only claims the on-edge rule is shared, and say the off-edge rule differs on purpose.

### F3. The "fixed frame count means no frames until the end" rule is detected two different ways

- **Where:** acq4/devices/Camera/Camera.py:809–811, 821–822
- **Scope:** in-diff
- **Problem:** `settleSpecs()` decides that frames never settle during the run by checking `self.fixedFrameCount is not None`. `partialResult()` reaches the same conclusion by duck-typing the future with `getattr(self._future, "peekAtResult", None)`. If the fixed-count future ever gains `peekAtResult`, or the indefinite one loses it, the two disagree without any error. The TaskRunner `!` report would then say "frames arrive when acquisition ends" while partials publish frames, or the reverse. Anyone changing the acquisition futures has to know about this hidden link.
- **Importance:** 2 — easy, obvious fix. There is no bug today.
- **Action:** fix
- **Solutions:**
  - **F3.1** Branch on `self.fixedFrameCount is not None` in `partialResult()` too, and call `self._future.peekAtResult()` directly.

### F4. The settle delay reported for 'frames' leaves out the exposure length

- **Where:** acq4/devices/Camera/Camera.py:823–826, 851–852
- **Scope:** in-diff
- **Problem:** In precise-timing mode, `_settledFrameCount` counts a frame only once its pulse's *off*-edge has settled (`completePulses`). The frame must also have arrived from the camera. Yet `settleSpecs()` reports the exposure channel's delay as the frames' delay. The real lag is at least one exposure (plus readout) longer. That can be tens to hundreds of ms for long exposures, which matters next to 50 ms updates. The TaskRunner report that shows "expected lag" understates it for cameras.
- **Importance:** 2 — a misleading number in a diagnostic display. The data itself is correct.
- **Action:** fix
- **Solutions:**
  - **F4.1** Change the reason text to say the delay is "exposure channel delay + exposure/readout time". Or add the configured exposure time from `camCmd['params']` to the delay when it is known.

### F5. While running, info()['preciseTiming'] can read a cache that was just cleared

- **Where:** acq4/devices/Camera/Camera.py:966–974, 922–926
- **Scope:** in-diff
- **Problem:** `info()` reads `self._frameTimesPrecise` and `self._frames` without taking `self.lock`. On the reader thread, `_updatePartial` → `_clearCaches()` resets `_frameTimesPrecise` to False every time the frame count grows. A consumer that calls `info()` on a partial result (other than through `asMetaArray`, which computes frame times first under the lock) can see `preciseTiming: False` even though precise timing applies. It can also see a `validFrames` that does not match the `frames()` it fetched separately. This only affects metadata read mid-run; the final result is computed after `_finish`.
- **Importance:** 2 — wrong metadata on partial results only, and only for callers that skip `asMetaArray`.
- **Action:** fix
- **Solutions:**
  - **F5.1** Take `self.lock` in `info()` and call `self._computeFrameTimes()` before reading `_frameTimesPrecise`.
