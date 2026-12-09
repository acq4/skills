# Duplication review: acq4/devices/Camera/Camera.py

Change: `mini-rig` 175c16bf4..8fe76c610 (`claude/partial-task-results`), limited to `acq4/devices/Camera/Camera.py`. Line numbers refer to head.

### F1. The rule for when frame times come from the exposure channel is written twice: once in frameTimes(), once in the settling code

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), used at 823 and 841; the original rule at 1028–1031 and 1057–1065 (`_computeFrameTimes`); the `"Normal"` default is read again at 651–654
- **Scope:** in-diff
- **Problem:** `_computeFrameTimes` decides whether frame times come from the exposure channel: the DAQ result has an `exposure` column, it is not the case that `triggerMode == "Normal"` with no `triggerProtocol`, and there is at least one on-edge. `_preciseTimingApplies` writes that condition out again (triggered, and `exposure` in `bufferedChannels`). Its answer decides whether frames settle as soon as they arrive (`_settledFrameCount`) and which delay `settleSpecs()` reports. The only link is a docstring on the copy. `_computeFrameTimes` does not point back to it, and its Normal-mode `pass` branch carries a comment ("Can we make a good guess about frame times even without having triggered the first frame?") that invites the very edit that would break the link. If frameTimes starts using exposure data in Normal mode, partials publish frames as settled with camera-timestamp times, and `getResult()` then rewrites those times from exposure edges. That breaks "settled means final" without any error: at finish, `getResult()` only checks that the frame objects are the same (`_isPrefixOf`), not their times. `test_partial_frame_times_are_final_times` runs only in PRECISE mode, so it would not catch the change either.
- **Importance:** 3: if the two copies drift, the PR's main guarantee breaks for camera frames and no check notices.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the trigger condition into one function of `camCmd`, for example a module-level `_framesTimedByExposure(camCmd)`. `_computeFrameTimes` calls it through `self._task` for its Normal/triggered branch, and `_preciseTimingApplies` becomes that function plus the `bufferedChannels` check.
  - **F1.2** At minimum, add a one-line comment at the frameTimes branch pointing to `_preciseTimingApplies` and `settleSpecs`, and add a Normal-mode test that compares partial frame times with final ones.

### F2. `_ExposureEdges` copies frameTimes()' edge detection, and its docstring wrongly says the two match

- **Where:** acq4/devices/Camera/Camera.py:865–903 (docstring claim at 868–870); the original at 1037–1049; a third copy in the test oracle `completePulses`, acq4/devices/Camera/tests/test_camera_partial_results.py:31–43
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements frameTimes' on-edge rule incrementally: cast to int32, a step above 0.5 is an edge, index + 1, and sample 0 counts as an edge when `triggerProtocol` is set and `ex[0] > 0.5`. Its docstring says it "Uses CameraTaskResult.frameTimes()' edge rule", and that rule supposedly includes off-edges as a step down of more than 0.5. In fact frameTimes detects off-edges with `exd < 0.5` (line 1048; this predates the change), so the copies already disagree and the docstring is false from the start. The off-edge difference does no harm today, because frameTimes' off-edge times only feed `txLen` and `expLen`, which are never used. The on-edge copy, however, has to match frameTimes exactly. Suppose someone changes the threshold or the missed-first-transition rule at 1044–1046. `completePulses()` then miscounts, and frames get released before their on-edge appears in the settled data. frameTimes extrapolates times for those frames from `framePeriod`, then `getResult()` rewrites them. The settled-count tests compare `_ExposureEdges` with the test's own copy of the rule, not with frameTimes. Only `test_partial_frame_times_are_final_times` (PRECISE mode, without the sample-0 rule) checks against frameTimes itself.
- **Importance:** 3: two live copies plus one in the tests must stay identical to keep the settled guarantee, and a docstring already claims they match when they do not.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` get its on-edge indices from `_ExposureEdges`: run one `update()` over the whole exposure row and expose the indices through an `onEdges()` accessor. The rule then lives in one place, and the test oracle can call it too.
  - **F2.2** At minimum, fix the docstring: the off-edge rule is `_ExposureEdges`' own test for whether a pulse is complete, not frameTimes' rule.

### F3. Reconciling the final data with the published partial is done separately for cameras, with the opposite failure policy to the DAQ code

- **Where:** acq4/devices/Camera/Camera.py:775–785, 954–961; compare acq4/devices/DAQGeneric/resultAccumulator.py:158–217 (`getResult`/`_fail`/`_finish`, `_FINISH_LOCK_TIMEOUT` at 12); the behaviour is pinned by acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** The rule "the final data must extend the published partial, or `getResult()` fails" is written twice. In `ResultAccumulator`, a mismatch, or a listener that holds the result longer than 2 s, makes `getResult()` log an error and raise. That is the "Loud failures … instead of returning a different object" contract that the stated intent promises. `CameraTask.getResult()` does the opposite: if the frames do not extend the partial, it logs a warning and returns a new object. It also waits on `_partialLock` and on `CameraTaskResult.lock` (in `_finish`) with no timeout. So inside one camera result, the DAQ part (from `DAQGenericTask.getResult`) fails loudly while the frames part quietly swaps in a different object. Any consumer that kept the live partial, such as the camera dock or an analysis module, is left with an object that never completes. The two lifecycles have drifted in other ways too. `ResultAccumulator.reset()` clears per-run state in `configure()`, but `CameraTask.resultObj`, `_resultComplete` and the new `_exposureEdges` are never reset when a `Manager.Task` is executed again (the stale `resultObj` predates this change). In practice the mismatch path is hard to reach, because `FrameAcquisitionFuture` only appends. The cost is two policies for one contract, and a PR description that documents only one of them.
- **Importance:** 3: one rule, two implementations that disagree, one of which contradicts the author's stated contract.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Make the camera mismatch path log an error and raise, as `ResultAccumulator._fail` does, and put a time limit on the wait for `CameraTaskResult.lock` like `_FINISH_LOCK_TIMEOUT`. Update the pinned test to match.
  - **F3.2** If cameras are meant to return a new object, record that exception in the `getResult()` docstring and in the PR's "Loud failures" paragraph.

### F4. `CameraTask._resultComplete` duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799–800, 804–805; the result's own flag is set at 925 and 961
- **Scope:** in-diff
- **Problem:** The task keeps a completion flag that copies the result object's own completeness. Both are set together in `getResult()` (the constructor or `_finish`, then line 785). Any later path that completes, replaces or resets the result has to update both. If they drift, `partialResult()`'s early return either keeps mutating a completed object or returns early for an incomplete one. `ResultAccumulator` has the same pairing (`_complete` beside the result's `_complete`), so the pattern is spreading.
- **Importance:** 2: easy fix, removes something that has to be kept in step by hand.
- **Action:** fix
- **Solutions:**
  - **F4.1** Replace the flag with `self.resultObj is not None and self.resultObj.isComplete()`, in a small helper used at 766, 799 and 804. This is also correct in the mismatch path, where `resultObj` becomes the new, complete object.

### F5. "Fixed-count acquisitions have no frames until the end" is encoded two different ways

- **Where:** acq4/devices/Camera/Camera.py:821–822 (`settleSpecs`, keyed on `fixedFrameCount`), 809–811 (`partialResult`, which duck-types `peekAtResult` on the future); the futures are created at 711–712 and 730–731; existing code that keys the same fact on `fixedFrameCount`: acq4/devices/MockCamera/mock_camera.py:600–601
- **Scope:** in-diff
- **Problem:** `settleSpecs()` reports `frames` as never updating when `fixedFrameCount is not None`. `partialResult()` reaches the same conclusion by checking whether the future happens to have `peekAtResult`. `FrameAcquisitionFuture` already supports a frame count. If the fixed-count path ever switches to it, partials start publishing frames while `settleSpecs()` still reports infinity, and the TaskRunner `!` report tells the user frames will not update when they do. `MockCameraTask` already keys `peekAtResult` availability on `fixedFrameCount`.
- **Importance:** 2: small drift risk, obvious one-line fix.
- **Action:** fix
- **Solutions:**
  - **F5.1** `arrived = self._future.peekAtResult() if self.fixedFrameCount is None else []`. The existing test sets `minFrames`, so it still passes.

### F6. CameraTaskResult spells out its cache reset and completion steps in more than one place

- **Where:** acq4/devices/Camera/Camera.py:918–921 vs 927–931 (cache fields); 923–925 vs 958–961 (settle and complete); 940–945 (`_updatePartial`)
- **Scope:** in-diff
- **Problem:** `__init__` initialises the same four cache fields that `_clearCaches()` resets, so a cache added later has to be added in both places. Missing it in `_clearCaches` means partials serve stale arrays or times. `__init__(complete=True)` also repeats `_finish`'s tail (`_setSettled("frames", len(frames))`, `_setComplete()`), so "what completing a result means" is written twice.
- **Importance:** 2: minor, with an easy and obvious fix.
- **Action:** fix
- **Solutions:**
  - **F6.1** In `__init__`, call `self._clearCaches()`. When `complete` is set, call `self._finish(frames, daqResult)`; the lock is recursive, so this is safe.

### F7. The settled frame count is stored next to the list it counts

- **Where:** acq4/devices/Camera/Camera.py:924, 945, 960 (`settlement()['frames']`) beside `len(self._frames)` and `info()['validFrames']` at 976; the camera dock reads both (acq4/devices/Camera/taskGUI.py `handlePartialResult` uses `settlement()` for its key and `frames()` for the image)
- **Scope:** in-diff
- **Problem:** For cameras, `settlement()['frames']` always equals `len(self._frames)`, but it is stored separately and updated by hand in three places. Readers without the lock can briefly see the two disagree, between the assignment at 941 and `_setSettled` at 945. The stored copy is what lets the shared `SettlementMixin` interface and its never-decreasing check work, so deriving the count would make this one class a special case.
- **Importance:** 1: worth noticing, not worth changing.
- **Action:** ignore
- **Solutions:**
  - **F7.1** Leave as is.
