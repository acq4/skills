# Maintainability review: acq4/devices/Camera/Camera.py

Change: `mini-rig` (175c16bf48) .. `claude/partial-task-results` (8fe76c6106). The merge-base equals the base commit. Line numbers refer to the head version.

### F1. `_ExposureEdges` says it reuses frameTimes()'s edge rule, but the off-edge rule and the wait for the falling edge belong to it alone, and nothing says why

- **Where:** acq4/devices/Camera/Camera.py:865–871, 901–903, 839–850 (context, unchanged: 1048, 1051–1055)
- **Scope:** in-diff
- **Problem:** The class docstring says it "Uses CameraTaskResult.frameTimes()' edge rule", then defines an off-edge as a drop of more than 0.5. frameTimes() uses a different test, `exd < 0.5` (line 1048), which marks every sample that does not rise. Those off-times only feed `txLen`/`expLen`, and nothing reads either value. Frame times come from on-edges alone, so a frame's time is final once its on-edge has settled. Even so, `_settledFrameCount()` waits for the next falling edge (via `completePulses()`), and its docstring says it returns "how many of the *nArrived* frames have final times". The test `test_pulse_straddling_chunk_boundary_settles_on_its_falling_edge` shows the wait is deliberate, but neither the code nor its comments say why. The next maintainer will believe the two detectors share one rule and must change together. They may also "fix" this class to `< 0.5` so it matches what the docstring promises, which quietly moves settlement to the on-edge. Or they will read "final times" and assume the falling-edge wait is needed for exactness, so they cannot tell whether removing it is safe. The `'frames'` SettleSpec ("waits for the exposure channel", delay = the exposure channel's delay) also leaves out this extra wait of one exposure.
- **Importance:** 3 — the docstring states something false about a rule that must stay in step with frameTimes(), and the condition that actually decides settlement has no stated reason.
- **Action:** fix
- **Solutions:**
  - **F1.1** Say that on-edges follow frameTimes()'s rule, that off-edges exist only for this class, and why a frame waits for its exposure pulse to end. Reword `_settledFrameCount()` to "frames whose exposure pulse has ended".
  - **F1.2** If there is no reason for the wait, settle frames at their on-edge and drop the off-edge tracking. The docstring then becomes true, and lag drops by one exposure.

### F2. getResult() and the class docstring promise to complete the partial object, but a mismatch quietly returns a different object

- **Where:** acq4/devices/Camera/Camera.py:765, 775–785, 906–911 (contract it breaks: acq4/devices/Device.py:324, 454–459; DAQ counterpart: acq4/devices/DAQGeneric/resultAccumulator.py:158–207)
- **Scope:** in-diff
- **Problem:** Four places promise the same thing:
  - getResult()'s docstring says it returns "the object partialResult() returned, if any".
  - The class docstring says "getResult() completes the same object".
  - `DeviceTask.partialResult()` says it returns the object getResult() will return.
  - `TaskGui.handlePartialResult()` says the same about the object handleResult() receives.

  But if the final frames do not extend the partial ones, getResult() logs a warning and builds a new `CameraTaskResult`. The old partial object then never completes: its `isComplete()` stays False. The DAQ side handles the same mismatch by logging an error and raising (`ResultAccumulator._fail`), and the PR states that rule ("raises instead of returning a different object"). With the real `FrameAcquisitionFuture`, partial and final frames come from the same append-only list, so this branch runs only after something has already gone wrong. That is exactly when the person debugging needs the failure to be loud and documented. Instead, anyone holding the partial sees a result that never completes, and the only trace is one warning-level log line. This includes a programmatic handler waiting on `isComplete()` and code that checks identity the way the tests do (`final is res`). Someone reading the docstrings has no hint that this branch exists.
- **Importance:** 3 — a documented contract has an undocumented exception, and it is handled more quietly than the same failure in the DAQ tasks.
- **Action:** fix
- **Solutions:**
  - **F2.1** Keep the fallback, but describe it in getResult()'s and the class docstring, and log it at error level with both frame counts.
  - **F2.2** Do what `ResultAccumulator` does: log an error and raise `RuntimeError`, so camera and DAQ results treat a broken partial the same way.

### F3. partialResult() treats a missing peekAtResult as "fixed frame count" and silently reports no frames if that guess is wrong

- **Where:** acq4/devices/Camera/Camera.py:809–811 (compare 821)
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` with a fallback of `[]` stands in for asking whether this is a fixed-count acquisition. `settleSpecs()` asks the same question with `self.fixedFrameCount is not None`. The indefinite-acquisition future could lose `peekAtResult` through a rename, a wrapper, or a camera subclass with its own acquireFrames(). If that happens, partial results settle zero frames and nothing is raised or logged, while `settleSpecs()` still says frames update with a finite delay. The TaskRunner report would claim frames update, the camera dock would never show one, and the person debugging would have nothing to follow. If the method were called directly, the failure would instead go through `Task.emitPartialResults()`, which disables the device and records the error in `partialResultErrors`.
- **Importance:** 3 — a silent fallback, and the same fact is decided two different ways that can drift apart.
- **Action:** fix
- **Solutions:**
  - **F3.1** Branch on `self.fixedFrameCount is not None`, as `settleSpecs()` does, and otherwise call `self._future.peekAtResult()` directly so a missing method raises.

### F4. info()'s new docstring lists 'preciseTiming' as if it were reliable, but its value depends on whether frameTimes() has run since the last partial update

- **Where:** acq4/devices/Camera/Camera.py:967–977, 927–931
- **Scope:** in-diff
- **Problem:** `'preciseTiming'` is read from the frameTimes() cache. `_clearCaches()` resets it to False every time the frame count changes. So info() reports False for a precisely timed acquisition when called on a running result, or on the final result before asMetaArray()/frameTimes(). This order dependence is older than the change: the legacy code behaved the same way, and storeResult() calls asMetaArray() first. But the docstring now names the key without a caveat, and partial results make calling info() before frameTimes() common. Making info() compute frame times itself would break parity with the frozen legacy oracle in `test_final_matches_legacy`, so a note in the docstring is the easy fix.
- **Importance:** 2 — a misleading new docstring with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Add to the docstring that `'preciseTiming'` is valid only after frameTimes() has run (asMetaArray() runs it).
