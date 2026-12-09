# Code-health review: acq4/devices/Camera/Camera.py

Change: `mini-rig` 175c16bf4865 .. `claude/partial-task-results` 8fe76c61063b. Line numbers are from the head version.

### F1. The settled-frame logic restates frameTimes()' timing rules in a second place, linked only by docstrings

- **Where:** acq4/devices/Camera/Camera.py:831–850, 865–903, 1036–1046, 1057–1065
- **Scope:** in-diff
- **Problem:** A frame counts as "settled" once `CameraTaskResult._computeFrameTimes()` would give it its final time. The change restates that rule instead of sharing it:
  - `_preciseTimingApplies()` re-encodes frameTimes()' "Normal trigger and no triggerProtocol means camera timestamps" branch. It checks `bufferedChannels` where frameTimes checks the result's exposure column.
  - `_ExposureEdges` re-implements the on-edge detection: the int32 cast, the `> 0.5` difference, and the triggerProtocol sample-0 rule.

  Only the docstrings tie the copies to the original: "True if CameraTaskResult.frameTimes() will …" and "Uses CameraTaskResult.frameTimes()' edge rule". The tests add a third copy (`completePulses` in tests/test_camera_partial_results.py). Anyone who changes frameTimes() has to know about two other places. frameTimes()' off-edge line already looks wrong (see F3). If the copies drift, "settled means final" breaks silently in any mode the synthetic tests don't cover. The simple version was blocked because frameTimes() is one big method with no reusable pieces. The change works around it instead of splitting it, even though it already edits that method (the `_computeFrameTimes` split).
- **Importance:** 3. The camera's "settled equals final" guarantee depends on the copies agreeing. Tests cover today's modes, so a reviewer may leave it.
- **Action:** fix
- **Solutions:**
  - **F1.1** In a separate `refactor:` commit first, move on-edge detection out of `_computeFrameTimes()` into one function that takes a segment and the previous sample. frameTimes() calls it on the whole trace and `_ExposureEdges.update` calls it per chunk. Also have `_computeFrameTimes()` make its "use exposure timing" decision with the same predicate that `_settledFrameCount()` and `settleSpecs()` use.
  - **F1.2** Move the settled-frame count onto `CameraTaskResult`, next to `frameTimes()`, so the rule and the code it predicts sit in one class.

### F2. getResult()'s "final frames do not extend the partial" fallback cannot be reached and breaks the PR's loud-failure contract

- **Where:** acq4/devices/Camera/Camera.py:765, 775–785, 949–952 (test: acq4/devices/Camera/tests/test_camera_partial_results.py:310–318)
- **Scope:** in-diff
- **Problem:** The partial frames are always a prefix of the final frames, so the `_isPrefixOf` identity check can never fail in production:
  - `FrameAcquisitionFuture` only ever appends to `_frames`. `peekAtResult()` returns a copy of that list, and `wait()` returns the list itself.
  - The fixed-count future has no `peekAtResult`, so its partial frames stay `[]`.
  - No subclass overrides `acquireFrames`.
  - The only test that reaches the branch replaces a fake's internal list.

  If the check ever did fail, getResult() logs a warning and returns a *different* object. The stated intent rules that out ("getResult() logs and raises instead of returning a different object"), and `ResultAccumulator._fail` does the opposite for DAQ results. Consumers that hold the partial (docks, partial handlers) would keep an object that never completes. getResult()'s own docstring ("the object partialResult() returned, if any") would also be false. So this is dead code whose failure policy is the opposite of the rest of the PR.
- **Importance:** 3. It gives the "same object" guarantee a failure policy that disagrees with the DAQ side, though it cannot be reached today.
- **Action:** fix
- **Solutions:**
  - **F2.1** Drop `_isPrefixOf()`, the fallback and its test, and always `_finish()` the existing object.
  - **F2.2** If a guard is wanted, make it fail the way `ResultAccumulator._fail` does: log an error and raise `RuntimeError`. Never return a second object.

### F3. frameTimes() does not wait for each pulse's falling edge, though `_ExposureEdges` does and its docstring says this is frameTimes()' rule

- **Where:** acq4/devices/Camera/Camera.py:866–871, 879, 895–897, 901–903; 1048–1055
- **Scope:** in-diff
- **Problem:** A settled frame's final time is `onTimes[i]`; frame times come only from on-edges. `_ExposureEdges` also tracks off-edges (`_lastOff`, `bisect`) and settles a frame only after its pulse has ended. That adds state, and can add up to one exposure of delay (when the DAQ settle delay is longer than the camera readout), without making any time more final. The docstring calls this "CameraTaskResult.frameTimes()' edge rule … (an off-edge, less by more than 0.5)". In fact frameTimes()' off-edge test is `exd < 0.5`, which is true for every sample that isn't rising. Those off-edges feed only `txLen` and `expLen`, which are never used. A reader who trusts the docstring gets the wrong idea of both methods.
- **Importance:** 2. Small extra state and delay, plus a misleading comment, with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F3.1** Count settled on-edges instead (`completePulses()` returns `len(self._onEdges)`), drop `_lastOff` and the `bisect` import, and correct the docstring.
  - **F3.2** If waiting for the falling edge is deliberate (for example, a camera whose exposure output leads the real exposure), keep it and give that reason in the docstring instead of attributing it to frameTimes().

### F4. partialResult() spots fixed-count acquisitions by probing for `peekAtResult`, while settleSpecs() uses `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:809–811, 821–822
- **Scope:** in-diff
- **Problem:** The code makes one decision ("fixed-count frames arrive only at the end") in two ways. `settleSpecs()` tests `self.fixedFrameCount`, while `partialResult()` uses `getattr(self._future, "peekAtResult", None)`. The probe hides the real condition. If the fixed-count future ever gained `peekAtResult`, partials would start publishing frames that the declared `SettleSpec(inf, …)` says never settle early.
- **Importance:** 2. Minor, with an easy and obvious fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Write `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`.

### F5. `CameraTask._resultComplete` repeats the result's own `isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804; 922–925, 954–961
- **Scope:** in-diff
- **Problem:** The task keeps its own completion flag alongside the `SettlementMixin` flag on the result it owns. getResult() sets both together, so two sources of truth have to stay in step for no gain.
- **Importance:** 2. Minor, easy to fold away.
- **Action:** fix
- **Solutions:**
  - **F5.1** Replace the flag with `self.resultObj is not None and self.resultObj.isComplete()`, wrapped in a small private helper if it reads better.

### F6. `CameraTaskResult.__init__` repeats the body of the new `_clearCaches()`

- **Where:** acq4/devices/Camera/Camera.py:918–921, 927–931
- **Scope:** in-diff
- **Problem:** The four cache resets now appear twice. A cache added later could be cleared in one place and not the other.
- **Importance:** 1. Fine to notice.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Call `self._clearCaches()` from `__init__`.
