### F1. Exposure-edge detection is reimplemented in `_ExposureEdges` and the copy's off-edge rule differs from `frameTimes()`

- **Where:** acq4/devices/Camera/Camera.py:865–905 (`_ExposureEdges.update`), acq4/devices/Camera/Camera.py:1030–1050 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_computeFrameTimes` still finds on-edges (`exd > 0.5`, plus the `triggerProtocol and ex[0] > 0.5` special case) and off-edges inline. `_ExposureEdges` now repeats this logic incrementally, and the two must agree: `_settledFrameCount` uses the edge count to decide which frames count as settled, and `frameTimes()` then maps those frames onto the same pulses. The docstring says `_ExposureEdges` "uses frameTimes()' edge rule", but the off-edge rules differ. `_ExposureEdges` uses `exd < -0.5`, while `frameTimes()` uses `exd < 0.5` (every non-rising sample). The partial count therefore comes from a different definition of a "complete pulse" than the one used to compute the times. Any later change to one copy (threshold, handling of sample 0, start-high) silently desynchronises "frame is settled" from "frame time is final". Nothing in the diff asserts that the incremental result equals the whole-trace result.
- **Importance:** 4 — two copies of a rule that must agree, one of which already disagrees with the docstring that claims they match. It sits on the path that decides whether a published frame time is final.
- **Action:** fix
- **Solutions:**
  - **F1.1** Have `_computeFrameTimes` obtain `onTimes` and `offTimes` from one shared edge-detection helper (or from `_ExposureEdges` fed the whole trace), so the rule exists once. Decide deliberately which off-edge rule is correct and fix the docstring or the code accordingly.
  - **F1.2** If the two must stay separate, add a test that feeds random exposure traces to both, in several chunkings, and asserts identical on and off edge sets.

### F2. The "does precise timing apply" predicate is written three times

- **Where:** acq4/devices/Camera/Camera.py:827–836 (`_preciseTimingApplies`), acq4/devices/Camera/Camera.py:1056–1059 (`_computeFrameTimes`), acq4/devices/Camera/Camera.py:847 (`triggerProtocol` read again for `startsHigh`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` has a docstring saying it is true "if `CameraTaskResult.frameTimes()` will take frame times from the exposure channel". Its condition (`triggerMode != 'Normal' or triggerProtocol`, plus `'exposure' in bufferedChannels`) is a hand-written copy of the branch in `_computeFrameTimes`, which tests `triggerMode == 'Normal' and not triggerProtocol` against the presence of an exposure column. `settleSpecs` and `_settledFrameCount` use the copy; `frameTimes()` uses the original. If someone changes the condition in `frameTimes()` (a new trigger mode, say), the settle spec and the settled-frame count will still say "wait for exposure" or "settled now" for the old condition. Frames would then be published as final with times that later change, which breaks the settled-means-final promise. `triggerProtocol` is also read from `camCmd` separately in `_settledFrameCount` and in `_computeFrameTimes`.
- **Importance:** 3 — the copies are small and sit in one file, but the failure is silent and breaks a core guarantee of the change.
- **Action:** fix
- **Solutions:**
  - **F2.1** Make `_computeFrameTimes` call `self._task._preciseTimingApplies()` for its `Normal`/not-`Normal` branch, so both paths share one definition. Read `triggerProtocol` through one accessor.

### F3. Frame-time correction is duplicated between the settled-count path and the final path only by convention (the "frames" settle delay is a second statement of the same fact)

- **Where:** acq4/devices/Camera/Camera.py:817–825 (`settleSpecs`), acq4/devices/Camera/Camera.py:838–851 (`_settledFrameCount`)
- **Scope:** in-diff
- **Problem:** `settleSpecs` states how far `'frames'` lags (the exposure channel's delay, infinity for fixed counts, 0 for camera timestamps). `partialResult` separately decides how many frames are settled using different code (`_settledFrameCount`, plus the `fixedFrameCount` case handled implicitly by `peekAtResult` returning nothing). The reported "expected lag" in the TaskRunner `!` report and the real settling behaviour are two statements of one fact, kept in step by hand. A fixed-count task is the example: `settleSpecs` says `inf`, but nothing in `_settledFrameCount` enforces it, because it relies on the camera future not exposing frames early.
- **Importance:** 2 — a documentation-grade mismatch risk; worth tightening only if F2.1 is done anyway.
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Derive both from one small description of the frame-settling mode (fixed count, precise timing, camera timestamps), for example an enum computed once, rather than re-deriving the mode in each method.

### F4. Result-state reset logic repeated in three places

- **Where:** acq4/devices/Camera/Camera.py:925–930 (`__init__` and `_clearCaches`), acq4/devices/Camera/Camera.py:940–951 (`_updatePartial`, `_finish`)
- **Scope:** in-diff
- **Problem:** `__init__` sets `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` to their empty values, and `_clearCaches` lists the same four. Adding a new cached field requires editing both. `_updatePartial` and `_finish` also repeat the same sequence (assign frames and daqResult, clear caches, `_setSettled("frames", len(...))`).
- **Importance:** 1 — small and local; mention only because a missed cache field would serve stale data from a result that is meant to be updated in place.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Call `_clearCaches()` from `__init__` instead of repeating the assignments.
