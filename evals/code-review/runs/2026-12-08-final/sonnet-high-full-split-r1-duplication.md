# Duplication review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

### F1. Exposure edge-detection rule is re-implemented incrementally beside frameTimes(), and the two already differ

- **Where:** acq4/devices/Camera/Camera.py:865-905 (`_ExposureEdges`), acq4/devices/Camera/Camera.py:1037-1049 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` is a second copy of the on/off-edge rule in `_computeFrameTimes`, and it decides how many frames are published as "settled". Its docstring says it uses frameTimes()' rule ("off-edge, less by more than 0.5"), but `_computeFrameTimes` finds off times with `exd < 0.5`, which also matches every flat sample, not just falling edges. The copies have already drifted. The startsHigh rule (`ex[0] > 0.5` with `triggerProtocol`) is also written twice, with the sample-0 case handled in different places. If either copy changes (for example someone fixes the `< 0.5` off-edge test), the settled-frame count stops matching the times `frameTimes()` produces. The frame-time guarantee then breaks: a frame published as settled gets a different time in the final result. Nothing checks that the two agree.
- **Importance:** 4: the settle decision and the final frame times must agree for "settled means final" to hold, and the docstring already misdescribes the other copy.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the on/off-edge rule into one helper (a function or `_ExposureEdges` itself) that both `_ExposureEdges.update` and `_computeFrameTimes` call, so there is a single definition of what counts as an edge.
  - **F1.2** If the rules must stay different (the final pass is deliberately looser), correct the `_ExposureEdges` docstring and add a test that feeds the same exposure trace to both and asserts the settled frame times equal the final ones.

### F2. "Triggered, with exposure" predicate is written twice and can drift

- **Where:** acq4/devices/Camera/Camera.py:831-837 (`_preciseTimingApplies`), acq4/devices/Camera/Camera.py:1057-1059 (`_computeFrameTimes`), acq4/devices/Camera/Camera.py:847 (`_ExposureEdges` construction)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` documents itself as "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel", but it re-states the condition (`triggerMode != "Normal"` or `triggerProtocol`) that `_computeFrameTimes` still tests by hand. The two use different sources for "has an exposure channel": `bufferedChannels` in one, `daqResult.hasColumn` in the other. `triggerProtocol` is also read separately in three places. If the timing condition changes in `frameTimes()`, the settle logic still holds frames back, or releases them, on the old condition. `settleSpecs()` then reports a wrong delay for 'frames', and frames are published before their times are final.
- **Importance:** 3: the copies agree today, but the coupling is stated only in a docstring.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` call `self._task._preciseTimingApplies()`, or a shared predicate on the command, instead of re-deriving the trigger condition.

### F3. Completion flag kept beside the result's own completion state

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799-805 (`CameraTask._resultComplete`); `CameraTaskResult._setComplete()` / `isComplete()` at 922-924 and 960
- **Scope:** in-diff
- **Problem:** `CameraTask._resultComplete` records the same fact as `resultObj.isComplete()`. Both are set by hand at the end of `getResult()`, in two separate statements, and checked in three places. If a path sets one without the other (an exception between `_finish` and the flag, or a future early return), `partialResult()` may keep updating a completed result, or `getResult()` may re-run its final computation.
- **Importance:** 2: it is currently set inside one lock and only a small window exists, but a derived flag is easy to drop.
- **Action:** fix
- **Solutions:**
  - **F3.1** Drop `_resultComplete` and test `self.resultObj is not None and self.resultObj.isComplete()`.

### F4. Settled-frame count is stored three ways

- **Where:** acq4/devices/Camera/Camera.py:922-924, 945-947, 959-960 (`_setSettled("frames", len(...))`), 969-977 (`info()['validFrames']`)
- **Scope:** in-diff
- **Problem:** The number of valid frames exists as `len(self._frames)`, as `settlement()['frames']`, and as `info()['validFrames']`. `settlement()['frames']` is pushed with `_setSettled("frames", len(...))` in `__init__`, `_updatePartial` and `_finish`, and nothing forces any other path that changes `_frames` to do the same. `validFrames` is recomputed on each `info()` call, so it is safe. The settlement counter is the one that can silently fall behind `_frames`.
- **Importance:** 2: only three writers, all in this class; the risk is a future edit that updates `_frames` and forgets the counter.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Make `_frames` assignment go through one method (for example `_setFrames`) that also updates the settlement.
