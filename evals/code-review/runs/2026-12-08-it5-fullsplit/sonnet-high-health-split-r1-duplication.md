# Duplication review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

Line numbers refer to the head version of the file.

### F1. The exposure-edge rule is written twice, and the copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:865-905 (`_ExposureEdges`, `update`), acq4/devices/Camera/Camera.py:1031-1052 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements the on-edge/off-edge detection that `_computeFrameTimes` does over the whole row. Its docstring says it "uses `CameraTaskResult.frameTimes()`' edge rule", but the copies differ. The off-edge test is `exd < -0.5` in `_ExposureEdges` (line 895) and `exd < 0.5` in `_computeFrameTimes` (line 1048), which also matches every flat sample. The start-high handling (`ex[0] > 0.5` when the camera triggers the DAQ) and the int32 cast are repeated as well. The two must agree on which pulses are on-edges, because `_settledFrameCount` decides which frames are settled from `_ExposureEdges`, while the times those frames get come from `_computeFrameTimes`. Today the off-edge difference is harmless: `offTimes` only feeds `txLen`/`expLen`, which are never used. If either copy's on-edge rule changes, frames can be published as settled with times the final computation then changes (the "loud failure" path in `getResult`), or held back forever. The docstring also asserts an equivalence that is already false, so a later reader will trust it.
- **Importance:** 4 — the settled-means-final guarantee rests on two hand-synchronized copies of one rule, and they have already diverged.
- **Action:** fix
- **Solutions:**
  - **F1.1** Extract one module-level helper (sample array to on-edge indices, with the start-high flag). Call it from both `_ExposureEdges.update` and `_computeFrameTimes`.
  - **F1.2** Have `_computeFrameTimes` build its `onTimes` from `_ExposureEdges` run over the whole row, so only one implementation exists. Add a test that chunked and whole-row edge indices are equal.
  - **F1.3** Drop the unused `offTimes`/`txLen`/`expLen` block while there, so the off-edge rule exists once (in `_ExposureEdges`).

### F2. "Frame times come from the exposure channel" is decided in three places

- **Where:** acq4/devices/Camera/Camera.py:818-826 (`settleSpecs`), 831-837 (`_preciseTimingApplies`), 1055-1061 (`_computeFrameTimes`), 847 (`triggerProtocol` read again for `startsHigh`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` restates the condition `_computeFrameTimes` uses (trigger mode not Normal, or `triggerProtocol`) to choose between "precise" and "camera timestamps" timing. The original code in `_computeFrameTimes` keeps its own inline negated copy (`triggerMode == "Normal" and not triggerProtocol`) and was not changed to call the new method. The docstring says it is "True if `CameraTaskResult.frameTimes()` will take frame times from the exposure channel", which is only true as long as the two stay in step. `_computeFrameTimes` also needs `expose is not None` and `len(onTimes) > 0` for precise timing, whereas the task-side check uses `"exposure" in self.bufferedChannels`. If the conditions drift, a frame is declared settled (or `settleSpecs` reports delay 0) while the final computation then rewrites its time from the exposure data, or frames are held back for an exposure channel the final computation ignores.
- **Importance:** 3 — an existing rule is now duplicated with a hand-maintained equivalence and one side's docstring claims it is shared.
- **Action:** fix
- **Solutions:**
  - **F2.1** Make `_computeFrameTimes` call `self._task._preciseTimingApplies()` instead of its inline condition, so one definition is shared.
  - **F2.2** Read `triggerProtocol` once (a small property on `CameraTask`) for `_preciseTimingApplies`, the `_ExposureEdges` constructor and `_computeFrameTimes`.

### F3. Completion is recorded both on the task and on the result

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804 (`CameraTask._resultComplete`), vs `SettlementMixin._complete` / `isComplete()` set in `_finish` (line 961) and `__init__`
- **Scope:** in-diff
- **Problem:** `CameraTask._resultComplete` is a second flag for what `resultObj.isComplete()` already says. They are set together under `_partialLock` in `getResult`, so they agree today. `CameraTaskResult(..., complete=True)` or a future early `_setComplete()` would leave the task flag false and cause a redundant `getResult` run, or a `partialResult()` that keeps updating a finished object.
- **Importance:** 2 — works as written; an easy simplification removes the second source of truth.
- **Action:** fix
- **Solutions:**
  - **F3.1** Replace `_resultComplete` with `self.resultObj is not None and self.resultObj.isComplete()`.

### F4. The settled frame count is kept beside the frame list and set by hand in three places

- **Where:** acq4/devices/Camera/Camera.py:922-925 (`__init__`), 944-945 (`_updatePartial`), 959-961 (`_finish`); `info()` at line 976 (`validFrames`)
- **Scope:** in-diff
- **Problem:** `settlement()["frames"]` and `validFrames` are both defined to equal `len(self._frames)`, but `_setSettled("frames", len(...))` is called separately wherever `_frames` is assigned. A new code path that assigns `_frames` without the matching `_setSettled` leaves the reported settlement out of step with the data.
- **Importance:** 2 — small, currently consistent; one setter would make the coupling structural.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Add one `_setFrames(frames)` method that assigns `_frames`, clears caches and calls `_setSettled`. Use it in all three places.

### F5. The fixed-frame-count rule is stated in two places

- **Where:** acq4/devices/Camera/Camera.py:821-822 (`settleSpecs`), 809-811 (`partialResult` comment and `peekAtResult` fallback)
- **Scope:** in-diff
- **Problem:** "fixed-count acquisitions deliver their frames only at the end" is encoded once as `SettleSpec(math.inf, ...)` in `settleSpecs` and once implicitly through the future's `peekAtResult` returning nothing before the end. If the future ever starts exposing frames early, the declared settle delay and the actual behavior disagree, and the UI report ("won't update during the run") becomes wrong.
- **Importance:** 1 — a documentation-level coupling; fine to leave.
- **Action:** ignore
- **Solutions:**
  - **F5.1** In `partialResult`, drive the "arrived" list from the same `fixedFrameCount` check as `settleSpecs`, instead of relying on the future.

### F6. Cache-reset list repeated in `__init__` and `_clearCaches`

- **Where:** acq4/devices/Camera/Camera.py:917-921, 927-931
- **Scope:** in-diff
- **Problem:** The four cache fields (`_marr`, `_arr`, `_frameTimes`, `_frameTimesPrecise`) are initialized in `__init__` and again in `_clearCaches`. Adding a cache field requires editing both.
- **Importance:** 1 — trivial; call `_clearCaches()` from `__init__` if touching it.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Call `self._clearCaches()` from `__init__`.
