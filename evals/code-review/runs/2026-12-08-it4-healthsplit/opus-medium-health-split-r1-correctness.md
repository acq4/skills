# Correctness review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

I traced `CameraTask.partialResult()` / `getResult()` / `settleSpecs()`, `_ExposureEdges`, and `CameraTaskResult`. The callers I followed were `Manager.Task._emitPartialResults`, `DAQGenericTask` / `ResultAccumulator`, `FrameAcquisitionFuture.peekAtResult` and `CameraTaskGui.handlePartialResult`. The core claim holds. In precise mode a frame counts as settled only once on-edge i and a later off-edge sit in the settled exposure prefix. Its partial time is then `onTimes[i]`, which is also its final time. Frames held back never need extrapolation. The locking holds up: the reader uses non-blocking `_partialLock` and `tryLock` on the result, `getResult` takes `_partialLock` blocking, and I found no lock-order cycle. The tests cover chunk-straddling pulses, legacy equivalence, partial-equals-final frame times and a busy lock. I could not run them: the review environment's PyQt5 is broken (`No module named 'PyQt5.QtCore'`), so the findings below come from reading the code.

### F1. The camera returns a different object when final frames disagree with the partial, which the stated intent says never happens

- **Where:** acq4/devices/Camera/Camera.py:774–785, 765
- **Scope:** in-diff
- **Problem:** The intent says: "If settled values, layout or dtype disagree with the final data … `getResult()` logs and raises instead of returning a different object". `ResultAccumulator` does this for DAQ data. `CameraTask.getResult()` does not: if the published frames are not a prefix of the final frames, it logs a *warning* and builds a new `CameraTaskResult`. `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` locks that behaviour in. Partial consumers then hold an object that is never completed, and settled frames they were shown can differ from what gets stored. Nothing tells them apart from a normal run except a warning-level log line. The `getResult` docstring ("the object partialResult() returned, if any") is false in this path. The case should be rare: it needs the future to drop or reorder frames it already exposed. That is why this is not rated higher.
- **Importance:** 3 — contradicts the PR's "settled means final / loud failures" contract on one device, quietly.
- **Action:** fix
- **Solutions:**
  - **F1.1** Log at error level and raise `RuntimeError`, as `ResultAccumulator._fail` does. Update the test to match.
  - **F1.2** If the camera is meant to be an exception, say so in the PR description and the `getResult` docstring, and log at error level.

### F2. The `_ExposureEdges` docstring claims to use `frameTimes()`' edge rule, but its off-edge rule differs

- **Where:** acq4/devices/Camera/Camera.py:866–871 (docstring); compare 1040 (`inds = np.argwhere(exd < 0.5)` in `_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** The docstring says it "Uses CameraTaskResult.frameTimes()' edge rule … an off-edge, less by more than 0.5". `frameTimes()` actually counts any `exd < 0.5` as an off-edge, which includes flat samples. `_ExposureEdges` uses `exd < -0.5`. The code's choice is the right one for counting complete pulses. Off-times only feed the unused `txLen`/`expLen`, so frame times are unaffected. The comment, though, claims an equivalence that does not hold. A later reader who "aligns" the two would break `completePulses()`.
- **Importance:** 2 — a misleading rationale comment; easy fix.
- **Action:** fix
- **Solutions:**
  - **F2.1** Narrow the claim: on-edges match `frameTimes()`; off-edges are true falling edges (`exd < -0.5`).

### F3. Calling `frameTimes()` on a partial with exactly one settled frame likely emits numpy RuntimeWarnings

- **Where:** acq4/devices/Camera/Camera.py:1044–1045, 1063–1066 (pre-existing code, newly reachable through partials at 919–962 and 790–814)
- **Scope:** outside-diff
- **Problem:** Take precise mode with one complete pulse and no second rising edge yet in the settled prefix. Then `len(onTimes) == 1` and `len(times) == 1`. In that state:
  - `expLen = (offTimes[1:1] - …).mean()` takes the mean of an empty array ("Mean of empty slice").
  - `framePeriod = (times[-1] - times[0]) / (len(times) - 1)` computes 0.0/0 ("invalid value encountered").

  Neither value affects the returned times. Final results almost never hit this case. Partials hit it routinely at the start of any triggered acquisition whose frame period is longer than the update interval. Any programmatic consumer that calls `frameTimes()` / `asMetaArray()` on a partial will then spew warnings. The camera dock is not affected: it only uses `frames()[-1]`. I did not confirm this by running it (environment broken).
- **Importance:** 2 — log noise only, but in a path this PR opens up.
- **Action:** fix
- **Solutions:**
  - **F3.1** Guard `expLen` / `framePeriod` with length checks, e.g. compute `framePeriod` only when frames outnumber `onTimes`. Add a partial test with one settled frame that runs under `-W error::RuntimeWarning`.
