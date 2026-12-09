# Simplicity review: acq4/devices/Camera/Camera.py

Range: `mini-rig` 175c16bf..`claude/partial-task-results` 8fe76c61, limited to `acq4/devices/Camera/Camera.py`. Lens: simplicity.

### F1. `_ExposureEdges` is a 40-line stateful scanner where a stateless scan of the settled prefix would do

- **Where:** acq4/devices/Camera/Camera.py:865–903, 632, 839–850
- **Scope:** in-diff
- **Problem:** Counting exposure pulses that have finished goes through a class with five fields of carried state (`_scanned`, `_last`, `_onEdges`, `_lastOff`, `_row`). It has separate first-chunk and later-chunk branches (the `ex[1:] - ex[:-1]` / `base = scanned + 1` path versus the `concatenate([last], ex)` path), a Python list of every on-edge index that only grows, and a `bisect` lookup. The task also keeps the instance in `_exposureEdges`, created lazily. All of that buys one thing: each partial avoids rescanning samples it has already seen. The same answer comes from a function of about five lines: take `data[row, :nSettled]` as int32, `np.diff` it, find the last falling edge, and count the rising edges before it, plus the `startsHigh` case for sample 0. At acq4's exposure sample rates and an update every 50 ms or more, rescanning the whole prefix costs a few vectorised numpy passes over at most a few million samples. Carrying state also makes correctness depend on chunk boundaries. The tests make that visible: `chunkSchedule` with 1-sample chunks and `test_pulse_straddling_chunk_boundary...` exist only because the scan is incremental. Separately, the class docstring says it uses "frameTimes()' edge rule", with an off-edge being "less by more than 0.5". But `_computeFrameTimes` (line 1048) uses `exd < 0.5`, so the two copies of the rule already disagree. The disagreement is harmless only because `offTimes` there feeds the unused `txLen`/`expLen`.
- **Importance:** 3: a whole class and a task field exist for an optimisation the problem doesn't need, and they bring chunk-boundary hazards and a second copy of the edge rule.
- **Action:** fix
- **Solutions:**
  - **F1.1** Replace `_ExposureEdges` and `_exposureEdges` with one module function, `_completeExposurePulses(row, nSettled, startsHigh)`, that rescans the settled prefix on each call. Drop the `bisect` import and the tests that exist only for incremental scanning.
  - **F1.2** If profiling on a real rig shows the rescan matters, keep the incremental class. In that case, fix its docstring so it no longer claims to match `frameTimes()`'s off-edge rule.

### F2. The "final frames do not extend the partial" fallback guards an invariant the frame future already guarantees, and it contradicts the stated loud-failure contract

- **Where:** acq4/devices/Camera/Camera.py:776–783, 949–952
- **Scope:** in-diff
- **Problem:** `getResult()` checks `result._isPrefixOf(frames)`. If the check fails, it logs a warning and builds a fresh `CameraTaskResult`, which needs the `_isPrefixOf` method and a three-way branch. The check can't fail. Partial frames are always `peekAtResult()[:n]`, a prefix of the future's list, which only ever has frames appended (`_monitorAcquisition`, `_resolveOnStop`). `wait()` returns that same list. For fixed-count futures the partial holds `[]`. No test reaches the branch. The branch also does the opposite of what the PR promises: the description and `ResultAccumulator.getResult()` say a result that disagrees with its partial makes `getResult()` "log and raise instead of returning a different object". Here the camera quietly hands back a different object with only a warning.
- **Importance:** 3: an unreachable defensive branch plus a helper method, and its behaviour conflicts with the documented contract a reader would rely on.
- **Action:** fix
- **Solutions:**
  - **F2.1** Delete `_isPrefixOf` and the fallback. If `resultObj` exists, call `_finish(frames, daqResult)` on it; if not, construct it.
  - **F2.2** If keeping a guard is preferred, make it log an error and raise, matching `ResultAccumulator._fail`, rather than swapping in a new object.

### F3. `_resultComplete` stores state the result object already holds

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** `CameraTask._resultComplete` is set to True in exactly the place where `resultObj` becomes a result whose `isComplete()` is True (via `_finish` or the `complete=True` constructor). It is read in three places. That gives two flags that must stay in step across a lock. Deriving it, as `self.resultObj is not None and self.resultObj.isComplete()`, removes a field and an assignment, and the two can no longer drift.
- **Importance:** 2: a small piece of redundant state with an obvious, easy fix.
- **Action:** fix
- **Solutions:**
  - **F3.1** Remove `_resultComplete` and add a small `_isFinished()` helper (or inline the expression) based on `resultObj.isComplete()`.

### F4. `getattr(self._future, "peekAtResult", None)` probes the future's type instead of testing the condition that matters

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** Whether frames can be peeked depends on `fixedFrameCount`: fixed-count tasks use the `asynch(...)` future, which has no `peekAtResult`. `settleSpecs()` (line 821) already branches on `fixedFrameCount` directly. Duck-typing the future here hides that condition behind attribute probing and needs a comment to explain it. `if self.fixedFrameCount is not None: arrived = [] else: arrived = self._future.peekAtResult()` says the same thing with no getattr and no comment. Tests would then use `FakeFixedFuture` only together with `minFrames` set, which matches real use.
- **Importance:** 2: minor indirection with an obvious replacement that matches the neighbouring code.
- **Action:** fix
- **Solutions:**
  - **F4.1** Branch on `self.fixedFrameCount` and call `self._future.peekAtResult()` directly, dropping the comment.

### F5. The `complete=` constructor flag gives `CameraTaskResult.__init__` two modes

- **Where:** acq4/devices/Camera/Camera.py:913, 922–925, 781, 808
- **Scope:** in-diff
- **Problem:** The constructor marks itself settled and complete by default, and `partialResult()` opts out with `complete=False, frames=[]`. Completion is also done by `_finish()`. So "becoming complete" is coded in two places (`__init__` and `_finish`), and the reader has to know which path a given object took. If F2.1 is applied, `getResult()` can always construct an incomplete result when none exists and then call `_finish()`. That leaves one completion path. The default `complete=True` would then serve only the tests that build finished results directly (test_camera_partial_results.py:332, test_camera_task_gui.py:119).
- **Importance:** 2: a mode flag worth removing only if it falls out of F2 cheaply.
- **Action:** fix
- **Solutions:**
  - **F5.1** After F2.1, have `getResult()` create `CameraTaskResult(self, [], daqResult, complete=False)` when `resultObj` is None and always finish through `_finish()`. Keep the default only if the tests still need it.

### F6. `_preciseTimingApplies()` duplicates `frameTimes()`'s trigger-mode predicate in a second place

- **Where:** acq4/devices/Camera/Camera.py:831–837, 1057–1065
- **Scope:** in-diff
- **Problem:** The rule "triggered, or the camera triggered the protocol" now exists twice. `_preciseTimingApplies()` (task side) and the `elif` in `_computeFrameTimes()` (result side) both read `camCmd`, and the docstring of the first claims it predicts what the second will do. If either changes alone, frames will be held back (or released) by a rule that no longer matches how their times are computed. `_computeFrameTimes()` could call `self._task._preciseTimingApplies()` for the trigger part, keeping its own check for whether exposure data is present. Then there would be one copy.
- **Importance:** 2: a small duplicated predicate tied to distant code by a docstring claim.
- **Action:** fix
- **Solutions:**
  - **F6.1** Factor the trigger test into one task method, used by both `_preciseTimingApplies()` and `_computeFrameTimes()`.
