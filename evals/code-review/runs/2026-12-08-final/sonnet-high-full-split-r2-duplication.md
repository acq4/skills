# Duplication review: acq4/devices/Camera/Camera.py (base 175c16b..head 8fe76c6)

### F1. The exposure edge rule and the precise-timing rule exist twice (incremental copy and `frameTimes()`), and the copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:831–838 (`_preciseTimingApplies`), 865–907 (`_ExposureEdges`), 1037–1049 and 1057–1059 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` is a second implementation of the on/off edge detection in `_computeFrameTimes`, and its docstring says it "uses frameTimes()' edge rule". It does not. The off-edge rule differs: `_computeFrameTimes` uses `exd < 0.5` (line 1048) and the copy uses `exd < -0.5` (line 895). The start-high rule is also written twice, as `triggerProtocol and ex[0] > 0.5` at line 1045 and `startsHigh and ex[0] > 0.5` in `_ExposureEdges.update`. `_preciseTimingApplies` repeats, in positive form, the "triggered" test that `_computeFrameTimes` writes in negated form at lines 1057–1059. The partial result decides which frames are settled (`completePulses`) using the copy. The final result then gets frame times from the original. If the two disagree about where pulses are, a frame counted as settled can get a different time in the final result. `_finish` would then change a published settled value, which the feature says must never happen. A later fix to one rule (the off-edge threshold, or what counts as triggered) will not reach the other.
- **Importance:** 4 — a rule that must agree is written in two places, it already disagrees, and the code and its docstring claim otherwise.
- **Action:** fix
- **Solutions:**
  - **F1.1** Extract one edge-detection helper (on-edge indices, off-edge indices, start-high handling) that both `_computeFrameTimes` and `_ExposureEdges` call, so the threshold lives in one place. Decide deliberately which off-edge rule is right and test both paths against it.
  - **F1.2** Have `_computeFrameTimes` use `task._preciseTimingApplies()` for its "Normal and not triggerProtocol" branch instead of re-deriving it.
  - **F1.3** If the two rules are meant to differ, correct the docstring and add a test that pins the settled frame count to the frame times the final result computes.

### F2. Completion is recorded twice: `CameraTask._resultComplete` beside the result's own completeness

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804 (task flag); 922–924, 960 (`_setComplete` on the result)
- **Scope:** in-diff
- **Problem:** `CameraTaskResult` already tracks completion through `SettlementMixin` (`isComplete()`, `_setComplete`). `CameraTask` keeps a separate boolean, `_resultComplete`, and sets it by hand next to `_finish`. The two must change together. If one is updated without the other, `getResult()` can skip finishing a result that is still partial. `partialResult()` could also keep mutating a result that already reports complete. The flag is still useful where it can be read without taking the result's lock, but that is not stated.
- **Importance:** 2 — the two stay in step in the current code, and `_resultComplete` is set and read in only a few places.
- **Action:** fix
- **Solutions:**
  - **F2.1** Replace `_resultComplete` with `self.resultObj is not None and self.resultObj.isComplete()`, if reading that without the result's lock is safe.
  - **F2.2** Keep the flag, but set it in one place and comment that it mirrors `isComplete()`.

### F3. The frame count is kept in three places: `settlement()['frames']`, `info()['validFrames']`, and `len(self._frames)`

- **Where:** acq4/devices/Camera/Camera.py:921–924, 941–946, 955–960, 975 (`validFrames`)
- **Scope:** in-diff
- **Problem:** Every method that replaces `_frames` must also call `_setSettled("frames", len(...))`: the constructor, `_updatePartial` and `_finish`. `info()` adds a third copy, `validFrames`, computed from `len(frames)`. Camera frames are all-or-nothing, so the settled count is always `len(_frames)`. The stored counter is a derived fact that has to be updated by hand at each of the three mutation sites. A new mutation path that forgets the call would leave `settlement()` out of step with `frames()`.
- **Importance:** 2 — the count is derivable and the three sites are adjacent, so the risk is small.
- **Action:** fix
- **Solutions:**
  - **F3.1** Route all `_frames` replacement through one `_setFrames(frames)` method that also updates the settlement and clears the caches.

### F4. Cache fields are initialised in `__init__` and again in `_clearCaches`

- **Where:** acq4/devices/Camera/Camera.py:918–921 and 927–931
- **Scope:** in-diff
- **Problem:** The same four assignments (`_marr`, `_arr`, `_frameTimes`, `_frameTimesPrecise`) appear in the constructor and in the new `_clearCaches`. Adding a cached field means editing both. If a new field is only added to the constructor, `_clearCaches` will leave it stale after a partial update.
- **Importance:** 1 — a trivial duplication that is easy to avoid.
- **Action:** fix
- **Solutions:**
  - **F4.1** Have `__init__` call `self._clearCaches()` instead of repeating the assignments.

### F5. The delay a frame has before it settles is written in `settleSpecs()` and again in `_settledFrameCount()`

- **Where:** acq4/devices/Camera/Camera.py:809–819 (`settleSpecs`), 840–852 (`_settledFrameCount`)
- **Scope:** in-diff
- **Problem:** `settleSpecs()` reports the "frames" delay by branching on `fixedFrameCount`, `_preciseTimingApplies()` and the exposure delay. `_settledFrameCount` and `partialResult` decide the real settling by branching on the same conditions (the fixed-count behaviour is in a comment in `partialResult`, and the precise-timing branch is in `_settledFrameCount`). The TaskRunner uses the first to tell the user what will not update live and by how much. If the actual behaviour changes and the spec text does not, the "!" report will describe the wrong lag.
- **Importance:** 2 — the spec is advisory, and both sides share `_preciseTimingApplies`.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Add a test that compares the reported delay with the observed settling for the three modes (fixed count, precise timing, camera timestamps).
