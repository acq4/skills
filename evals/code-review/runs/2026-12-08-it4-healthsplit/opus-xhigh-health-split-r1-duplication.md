# Duplication review: acq4/devices/Camera/Camera.py

Change: `mini-rig` 175c16bf4865ef90eb7ad8f97aedd5739e20091d .. `claude/partial-task-results` 8fe76c61063b6a874f7cd31ecf585bdf91723002, limited to `acq4/devices/Camera/Camera.py`. Line numbers are at head.

### F1. Camera re-implements the "complete the published result or fail" protocol, and its failure rule contradicts the DAQ copy and the stated intent

- **Where:** acq4/devices/Camera/Camera.py:629–632, 764–791 (especially 775–785), 954–961; the other copy is acq4/devices/DAQGeneric/resultAccumulator.py:158–217 (`getResult`, `_fail`, `_finish`); the camera behaviour is pinned by acq4/devices/Camera/tests/test_camera_partial_results.py:310
- **Scope:** in-diff
- **Problem:** The partial-to-final handoff exists twice. `ResultAccumulator` keeps a complete flag and a final object, takes the partial lock, allocates if no partial exists, checks the final data against what it already published, fills in place and marks the result complete. `CameraTask.getResult` does the same steps with `_resultComplete`, `resultObj`, `_partialLock`, `_isPrefixOf` and `_finish`. The two copies have already drifted on the part the PR sells as a guarantee. On a mismatch the DAQ copy logs an error and raises `RuntimeError` ("instead of returning a different object", as the intent puts it). The camera copy logs a warning and quietly returns a new `CameraTaskResult`. The DAQ copy also waits at most `_FINISH_LOCK_TIMEOUT` (2 s) for the partial lock and raises after that. The camera waits on `_partialLock` and then on the result's own `lock` with no limit, and GUI-side readers (`asArray`, `frameTimes`, `asMetaArray`) can hold that lock. What this costs: for cameras, "the partial result *is* the final result" and "loud failures" are both false without anyone being told. A dock or analysis module still holding the partial object keeps an object that never completes (`isComplete()` stays False), and frames that were published as settled can turn out not to be the final ones. Only a warning records it. The next change to the finishing rule (another check, a different timeout) has to be made in both places, and nothing makes sure it is.
- **Importance:** 4 — the two copies of one rule already disagree, and the disagreement goes against the PR's headline guarantee.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Make the camera follow the DAQ rule: on a prefix mismatch, log an error and raise; bound the `_partialLock`/`result.lock` waits with the same timeout. Ideally both callers share one helper for this (for example in `acq4/util/partial_results.py`). Update the test at line 310 to expect the raise.
  - **F1.2** If returning a new object is the intended camera behaviour, say so in `CameraTask.getResult`'s docstring and in the PR's "Loud failures" section, so the exception is written down rather than an accidental difference.

### F2. The exposure edge rule is written twice, and the copy's docstring claims an agreement that is already false

- **Where:** acq4/devices/Camera/Camera.py:865–903 (`_ExposureEdges`, docstring 866–871, rule 885–897) and 1036–1049 (`_computeFrameTimes`); the trigger-protocol start rule at 847 + 887 vs 1045
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements `frameTimes()`'s pulse detection step by step: an int32 cast, a difference greater than 0.5 counts as an on-edge, and under `triggerProtocol` a high first sample counts as an on-edge. The settled-frame count comes from this copy, while the times those frames carry come from the original. The two have to agree on which on-edge belongs to which frame. If they drift (a threshold, the cast, the start-high rule), frames are counted as settled while `frameTimes()` gives them extrapolated `framePeriod` times that change as more pulses arrive. That silently breaks "settled means final" for camera frames. The tests only partly cover this: `test_partial_frame_times_are_final_times` uses clean 0/1 traces, where a threshold change would not show up. The copies already differ on off-edges. The docstring says the class "Uses CameraTaskResult.frameTimes()' edge rule … (an off-edge, less by more than 0.5)", but `frameTimes()` counts off-samples as `exd < 0.5` (line 1048: every sample that does not rise). So a later reader is told the rules match when they do not. The off rule happens not to affect `frameTimes()`'s output today, because `txLen`/`expLen` are unused.
- **Importance:** 3 — the on-edge rules agree today, but camera settlement depends on two copies being kept in step by hand, and the comment already misstates one of them.
- **Action:** fix
- **Solutions:**
  - **F2.1** Pull the on-edge detection out into one function (input: the int32 samples, the previous sample or None, and startsHigh) and call it from both `_ExposureEdges.update` and `_computeFrameTimes`.
  - **F2.2** Have `_computeFrameTimes` take `onTimes` from an `_ExposureEdges` run over the whole exposure row (`timeVals[edges._onEdges]`), so only one rule exists. Fix the docstring so it no longer claims to match `frameTimes()`'s off-edge rule.

### F3. "Frames are timed by the exposure channel" is decided in two places that must agree

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`) vs 1028–1031 and 1057–1065 (`_computeFrameTimes`); the default `"Normal"` also appears at 651–654
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` is a hand-written De Morgan mirror of `frameTimes()`'s branch: `triggerMode != "Normal" or triggerProtocol` against `== "Normal" and not triggerProtocol → pass`, and `"exposure" in bufferedChannels` against `daqResult.hasColumn("Channel", "exposure")`. Its docstring says it is a mirror ("True if CameraTaskResult.frameTimes() will take frame times from the exposure channel"). Both `settleSpecs()` and `_settledFrameCount()` rely on it. The `pass` branch in `frameTimes()` asks to be filled in ("Can we make a good guess about frame times even without having triggered the first frame?"). If someone does that, Normal-mode frames are still settled immediately using camera timestamps, while `frameTimes()` later recomputes them from the exposure channel. Settled times change at the end and `settleSpecs()` still says "camera timestamps", delay 0, with no error anywhere.
- **Importance:** 3 — a rule kept in two places, where drift silently breaks the settled guarantee and the TaskRunner report.
- **Action:** fix
- **Solutions:**
  - **F3.1** Define the predicate once (a module function of `camCmd` plus whether exposure is recorded) and use it in both `_preciseTimingApplies` and `_computeFrameTimes`.

### F4. "Fixed frame count has no partial frames" is encoded once by command and once by duck typing

- **Where:** acq4/devices/Camera/Camera.py:821–822 (`settleSpecs`) vs 809–811 (`partialResult`); the future type is chosen at 711–712 and 730–731
- **Scope:** in-diff
- **Problem:** `settleSpecs()` reports `inf` / "frames arrive when acquisition ends" because `self.fixedFrameCount is not None`. `partialResult()` publishes no frames for a different reason: the `asynch(...)` future happens to have no `peekAtResult`. `FrameAcquisitionFuture` does have `peekAtResult` even for fixed counts (line 1368). So if `start()` switched to `self.dev.acquireFrames(n=self.fixedFrameCount)`, partials would start publishing fixed-count frames while `settleSpecs()` and the TaskRunner `!` report still say they never update.
- **Importance:** 2 — easy to bring into line, and the coupling is invisible from either site.
- **Action:** fix
- **Solutions:**
  - **F4.1** Base `partialResult()` on the same fact: `arrived = self._future.peekAtResult() if self.fixedFrameCount is None else []`.

### F5. `CameraTask._resultComplete` duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804; the result's own state is set at 925 and 961
- **Scope:** in-diff
- **Problem:** The task keeps a flag next to a status the result object already holds through `SettlementMixin`, and `getResult` sets the two one after the other by hand. Any future path that completes or replaces `resultObj` without also setting the flag (an abort path, a reset for re-execution) would let `partialResult()` keep calling `_updatePartial` on a finished result. `ResultAccumulator` has the same flag-beside-status pattern (`_complete`, set at resultAccumulator.py:170 and 214).
- **Importance:** 2 — small and correct today; the fix is trivial.
- **Action:** fix
- **Solutions:**
  - **F5.1** Drop the flag and test `self.resultObj is not None and self.resultObj.isComplete()`. The lock-free fast path in `partialResult()` behaves the same, including on the new-object path.

### F6. `CameraTaskResult.__init__` repeats the cache list of `_clearCaches` and the completion steps of `_finish`

- **Where:** acq4/devices/Camera/Camera.py:918–925 vs 927–931 and 958–961
- **Scope:** in-diff
- **Problem:** The four cache fields (`_marr`, `_arr`, `_frameTimes`, `_frameTimesPrecise`) are listed in both `__init__` and `_clearCaches`. `__init__(complete=True)` repeats `_finish`'s `_setSettled("frames", len(frames)); _setComplete()`. If a cache is added to one list but not the other, a stale cache survives a partial update and serves frames or times from an earlier partial.
- **Importance:** 2 — minor, with an obvious fix.
- **Action:** fix
- **Solutions:**
  - **F6.1** Have `__init__` call `self._clearCaches()`, and when `complete` is set, finish through the same steps as `_finish` (or call it).
