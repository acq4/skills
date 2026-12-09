# Maintainability review: acq4/devices/Camera/Camera.py

Range: `mini-rig` 175c16bf..`claude/partial-task-results` 8fe76c61. Lens: maintainability. Line numbers refer to the head commit.

### F1. Camera getResult() quietly swaps in a new object, which breaks its own docstring and the PR's rule that this case fails loudly

- **Where:** acq4/devices/Camera/Camera.py:764–785, 906–911
- **Scope:** in-diff
- **Problem:** The `getResult()` docstring says it returns "the object partialResult() returned, if any". The `CameraTaskResult` docstring says "getResult() completes the same object". The stated intent says that when settled data disagrees with the final data, `getResult()` "logs and raises instead of returning a different object", and the DAQ path does raise. The camera path does something else. When the final frames do not extend the partial frames, it logs one warning and returns a fresh `CameraTaskResult`. The partial object that docks and handlers are holding stays `isComplete() == False` for good, and nothing on that object says it was abandoned. Someone debugging a dock that never shows the final frame will trust both docstrings and look everywhere except here. `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` locks this behaviour in, so it is a deliberate choice, but no comment explains why the camera breaks the DAQ rule.
- **Importance:** 3 — the docstrings make a promise that one tested path breaks, and the result is an object that stays incomplete with no error raised.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Raise as the DAQ path does, after logging, so the contract is the same everywhere. Update the test to match.
  - **F1.2** If the fallback is intended, say so in both docstrings ("…unless the final frames do not extend the partial ones; then a new object is returned and the partial one never completes"). Add a comment explaining why the camera differs from DAQGeneric.

### F2. The `_ExposureEdges` docstring says it uses frameTimes()' edge rule, but its off-edge rule is different

- **Where:** acq4/devices/Camera/Camera.py:865–871, 1048
- **Scope:** in-diff
- **Problem:** The docstring says it "Uses CameraTaskResult.frameTimes()' edge rule" and defines an off-edge as a drop of more than 0.5 (`exd < -0.5`). `frameTimes()` actually computes off-edges as `exd < 0.5`, which matches every flat or falling sample. The on-edge rules match; the off-edge rules do not. `_ExposureEdges` has the sensible rule and `frameTimes()` has the odd one. A maintainer who believes the docstring might "fix" one side to match the other: change `_ExposureEdges` to `< 0.5` and frames would settle at the wrong time, or reuse `frameTimes()`' offTimes thinking they mean falling edges. The test helper `completePulses` copies `_ExposureEdges`' rule, not `frameTimes()`', so the tests don't catch the mismatch either.
- **Importance:** 3 — a false equivalence claim in a docstring that exists to keep two copies of a timing rule in sync.
- **Action:** fix
- **Solutions:**
  - **F2.1** Limit the claim to on-edges, and state that off-edges are falling edges (drop > 0.5), which `frameTimes()` does not compute.

### F3. Dead txLen/expLen code in frameTimes() now runs on every partial and emits RuntimeWarnings that the tests suppress

- **Where:** acq4/devices/Camera/Camera.py:1048–1055; acq4/devices/Camera/tests/test_camera_partial_results.py:23–28
- **Scope:** in-diff
- **Problem:** `txLen` and `expLen` are computed and never used. On short traces they take the mean of empty slices and emit numpy "Mean of empty slice" RuntimeWarnings. Before this change, `frameTimes()` ran once on the full record. Now it runs on every partial prefix, which is short early in the run, so warnings that used to be rare can show up on each update during acquisition. The new test file adds an autouse fixture that silences every RuntimeWarning ("it always has"). That hides this noise and also any real RuntimeWarning from the new code. Whoever sees these warnings on the rig will chase a numerical problem in code that has no effect on the result.
- **Importance:** 3 — dead code whose only visible effect is log noise, made more frequent by this change and hidden from the tests.
- **Action:** fix
- **Solutions:**
  - **F3.1** Delete the `txLen`/`expLen` lines (and the unused `offTimes` they need), then remove the warning-suppressing fixture so tests show real warnings again.
  - **F3.2** If deleting them is out of scope, at least narrow the fixture to the "Mean of empty slice" message.

### F4. partialResult() detects fixed-count acquisitions by probing for an attribute, while settleSpecs() uses fixedFrameCount

- **Where:** acq4/devices/Camera/Camera.py:808–811, 818–822
- **Scope:** in-diff
- **Problem:** `settleSpecs()` decides that frames never settle during the run by checking `self.fixedFrameCount is not None`. `partialResult()` reaches the same conclusion indirectly: `getattr(self._future, "peekAtResult", None)` falls back to `[]`, and a comment explains that this is the fixed-count case. A reader has to know that the `asynch(...)` future has no `peekAtResult` to connect the two. If that ever changes, or the frame future's method is renamed, the two will disagree with no error. In the rename case, frames would silently stop settling during the run, and the advertised SettleSpec would still say they update.
- **Importance:** 2 — easy to make explicit, and the current form invites a silent mismatch.
- **Action:** fix
- **Solutions:**
  - **F4.1** Branch on `self.fixedFrameCount is not None` (as `settleSpecs()` does) and call `self._future.peekAtResult()` directly otherwise.

### F5. A partial update skipped because the result lock is busy leaves no trace

- **Where:** acq4/devices/Camera/Camera.py:933–948, 799–800
- **Scope:** in-diff
- **Problem:** `_updatePartial` returns without doing anything if `self.lock.tryLock()` fails. That happens whenever a consumer is inside `asArray()`, `asMetaArray()` or `frameTimes()`. `partialResult()` also returns the stale object if `_partialLock` is busy. The behaviour is reasonable, and `_updatePartial`'s docstring mentions it. But `partialResult()`'s docstring says the result holds "the frames settled so far", and nothing is counted or logged when an update is dropped. Someone looking into why a camera dock lags or skips frames during a run has no signal pointing at lock contention.
- **Importance:** 2 — a silent fallback in a path people will debug for lag; cheap to document or count.
- **Action:** fix
- **Solutions:**
  - **F5.1** Mention in `partialResult()`'s docstring that a busy result is returned unchanged and picked up by a later partial. Optionally add a debug log line or counter where the update is skipped.

### F6. `_preciseTimingApplies` says what frameTimes() "will" do, but frameTimes() still falls back to camera timestamps when no exposure pulse is seen

- **Where:** acq4/devices/Camera/Camera.py:831–837, 1066–1090
- **Scope:** in-diff
- **Problem:** The docstring says it is "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". Its trigger test is a hand-copied negation of the branch in `frameTimes()`. But `frameTimes()` also requires `len(onTimes) > 0`, so the honest wording is "may". Precise timing is now decided in three places, kept in sync only by these docstrings and the parity tests: this method, `_ExposureEdges`, and `frameTimes()`.
- **Importance:** 2 — slight overstatement in a docstring that people rely on to keep duplicated logic aligned.
- **Action:** fix
- **Solutions:**
  - **F6.1** Reword to "True if frameTimes() uses exposure-channel times when pulses are present". Optionally have `frameTimes()` call `_task._preciseTimingApplies()` for its trigger test so that test lives in one place.
