# Maintainability review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

### F1. `_ExposureEdges` docstring says it uses `frameTimes()`' edge rule, but its off-edge rule is different

- **Where:** acq4/devices/Camera/Camera.py:865–870, 879–897 (`_ExposureEdges`); compare 1046–1047 (`_computeFrameTimes`: `inds = np.argwhere(exd < 0.5)`)
- **Scope:** in-diff
- **Problem:** The docstring says the class "Uses CameraTaskResult.frameTimes()' edge rule" and defines an off-edge as a drop of more than 0.5 (`exd < -0.5`). `_computeFrameTimes` actually takes off-times from `exd < 0.5`, which matches every sample that does not rise, flat samples included. Only the on-edge rule is the same. Someone who trusts the docstring will think the two detectors match. That matters when they debug why the frame counts settled during the run (which depend on `_lastOff`) disagree with the final timing, or when they "fix" one of the two and expect the other to follow. Nothing checks the claim, and the rule now lives in two hand-copied places.
- **Importance:** 4. A docstring that claims two code paths match when they don't, in timing code that is hard to check.
- **Action:** fix
- **Solutions:**
  - **F1.1** Change the docstring to name only the shared on-edge rule, and say that the off-edge rule here is deliberately stricter than `frameTimes()`'s `exd < 0.5`.
  - **F1.2** Move the on/off-edge rule into one small helper that both `_ExposureEdges.update` and `_computeFrameTimes` call. Then "same rule" holds by construction. If the `< 0.5` in `frameTimes()` is a bug, raise it separately.

### F2. When final frames don't match the partial, the camera quietly returns a different object, against the stated contract and its own docstring

- **Where:** acq4/devices/Camera/Camera.py:765, 774–785 (`getResult`)
- **Scope:** in-diff
- **Problem:** The PR states that if settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object". The `getResult` docstring promises "the object partialResult() returned, if any". The camera path does neither. If `_isPrefixOf` fails, it logs a warning and builds a new `CameraTaskResult`, so any consumer still holding the partial object keeps a stale, never-completed result (`isComplete()` stays False). A maintainer reading the docstring or the PR text will assume identity is guaranteed. They will spend time on a "result never completes" report before finding a warning-level log line that is easy to miss.
- **Importance:** 4. A silent fallback that breaks a documented invariant other code relies on.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Make it fail the same way the DAQ path does: log and raise when the final frames do not extend the published settled frames.
  - **F2.2** If keeping the fallback is intended, update the `getResult` docstring and PR text to say a new object may be returned, and log at error level with the frame counts.

### F3. Fixed-count detection is implicit through `getattr(..., "peekAtResult")`

- **Where:** acq4/devices/Camera/Camera.py:809–811 (`partialResult`)
- **Scope:** in-diff
- **Problem:** Whether frames can be peeked depends on whether `self._future` has a `peekAtResult` attribute. The comment explains that this stands in for "fixed-count acquisitions". `settleSpecs` makes the same decision explicitly with `self.fixedFrameCount is not None`. A reader has to work out that the duck-type check and the explicit check line up. If a future type gains or loses `peekAtResult`, the two can drift apart silently: settleSpecs would report `inf` delay while frames still settle, or the reverse.
- **Importance:** 2. Minor, and the fix is easy and obvious.
- **Action:** fix
- **Solutions:**
  - **F3.1** Branch on `self.fixedFrameCount is not None` (as `settleSpecs` does) and call `self._future.peekAtResult()` directly otherwise.
