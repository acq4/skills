# Code-health review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Sketch used for comparison: `CameraTask.partialResult()` lazily builds a `CameraTaskResult(complete=False)` around `DAQGenericTask.partialResult()`, peeks at the arrived frames, settles `min(arrived, completed exposure pulses in the settled DAQ prefix)` using the *same* edge detection `frameTimes()` uses, and `getResult()` finishes that object, failing the way the DAQ accumulator fails. The actual change follows this shape, but adds a second edge detector, a second "is timing precise" predicate, its own lock/finish protocol, and a softer failure mode than the DAQ side.

### F1. `_ExposureEdges` re-implements frameTimes()' edge rule, already differs from it, and its docstring says it doesn't

- **Where:** acq4/devices/Camera/Camera.py:865–903 (esp. 868–870, 895), vs. 1037–1048
- **Scope:** in-diff
- **Problem:** Frame settlement is decided by a second, incremental copy of the exposure-edge detection in `_computeFrameTimes()`. The copies already disagree: `_computeFrameTimes()` finds off-edges with `exd < 0.5` (line 1048, i.e. every sample that is not a rising edge), while `_ExposureEdges` uses `exd < -0.5` (line 895). The docstring nevertheless asserts it "Uses CameraTaskResult.frameTimes()' edge rule ... (an off-edge, less by more than 0.5)", which is false about the code it points to. So "frames are settled once the exposure data explaining their timing has settled" rests on a rule that is not the one that computes the timing, and the next person to touch either copy has a comment telling them they are the same. This is exactly the drift two copies invite, and it lands in the one place the PR promises bit-exact agreement between partial and final.
- **Importance:** 4 — duplicated core logic with a demonstrably false equivalence claim in a "settled means final" path.
- **Action:** fix
- **Solutions:**
  - **F1.1** Extract one edge-detection helper (on/off sample indices from an int32 exposure row, with the `startsHigh` rule) and call it from both `_computeFrameTimes()` and `_settledFrameCount()`; recomputing over the settled prefix per partial is cheap enough at 20 Hz, and keep the incremental class only if profiling demands it.
  - **F1.2** At minimum, decide which off-edge rule is intended (the `exd < 0.5` in frameTimes looks like a pre-existing slip for `< -0.5`), make both copies agree, and correct the docstring.

### F2. Camera finishes a non-matching partial with a warning and a new object, unlike the DAQ result's "loud failure" contract

- **Where:** acq4/devices/Camera/Camera.py:774–785 (warning at 778), 949–952; compare acq4/devices/DAQGeneric/resultAccumulator.py:158–175
- **Scope:** in-diff
- **Problem:** The stated intent is that if settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object", and `resultAccumulator._fail()` does exactly that. `CameraTask.getResult()` instead logs a warning and silently returns a fresh `CameraTaskResult`, so a consumer holding the partial object keeps a stale, never-completed result (`isComplete()` stays False forever) and nothing surfaces the error. The camera thus has a second, weaker version of the settle/finish/validate protocol: its own `_partialLock` + `tryLock` skip in `_updatePartial()` (935) + unbounded `with self.lock` in `_finish()` (954), where the DAQ side has a bounded `_FINISH_LOCK_TIMEOUT`. The surrounding code made the simple version hard: the finish/validate logic lives inside DAQGeneric's accumulator and is not reusable by a non-MetaArray result.
- **Importance:** 4 — two devices implementing one documented contract differently, with the camera diverging in the failure path the PR calls out as a feature.
- **Action:** fix
- **Solutions:**
  - **F2.1** Raise (after logging) like `resultAccumulator._fail()` when the final frames don't extend the published ones, and bound the `_finish()` lock wait the same way.
  - **F2.2** If the warning-and-replace is deliberate for cameras (e.g. frames can legitimately be reordered), say so in the PR's contract and in `getResult()`'s docstring, and mark the abandoned partial complete or failed so holders aren't left waiting.
  - **F2.3** Longer term, log friction: lift the finish/validate/lock-timeout part of `resultAccumulator` into `acq4/util/partial_results.py` so non-DAQ results reuse it instead of re-deriving it.

### F3. "Is frame timing precise?" is now decided in two places that can disagree

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), vs. 1057–1083 (branch in `_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies()` restates the trigger-mode/triggerProtocol condition that `_computeFrameTimes()` uses to decide whether to replace camera times with exposure times; its docstring claims it is "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". They already differ in detail (frameTimes also requires at least one on-edge, and checks the column in the DAQ result rather than `bufferedChannels`). Settlement count and `settleSpecs()` both hinge on this predicate, so a future edit to one side changes what "settled" means without touching the other.
- **Importance:** 3 — duplicated decision with an equivalence claim, though the current gap is small.
- **Action:** fix
- **Solutions:**
  - **F3.1** Have `_computeFrameTimes()` call `self._task._preciseTimingApplies()` for its trigger condition so there is one definition.

### F4. Fixed-count detection uses duck typing in one method and `fixedFrameCount` in the next

- **Where:** acq4/devices/Camera/Camera.py:809–811, 821
- **Scope:** in-diff
- **Problem:** `partialResult()` infers "fixed-count acquisition" from `getattr(self._future, "peekAtResult", None)`, while `settleSpecs()` a few lines later checks `self.fixedFrameCount is not None`. The getattr ties behavior to which future class `driverSupportedFixedFrameAcquisition` happens to return, and a reader has to discover that the two express the same condition (the comment helps, but the condition itself should say it).
- **Importance:** 2 — easy, obvious fix; small readability and robustness gain.
- **Action:** fix
- **Solutions:**
  - **F4.1** Use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`.

### F5. `_resultComplete` duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** The task keeps its own completion flag next to the result's `SettlementMixin` completion state, which is set at the same moment. Two flags for one fact; easy to let them drift if one path ever forgets to set both.
- **Importance:** 2 — minor redundancy with an obvious replacement.
- **Action:** fix
- **Solutions:**
  - **F5.1** Replace with `self.resultObj is not None and self.resultObj.isComplete()` (a small `_isFinished()` helper keeps the call sites readable).

### F6. `_clearCaches()` repeats `__init__`'s cache assignments

- **Where:** acq4/devices/Camera/Camera.py:917–921, 927–931
- **Scope:** in-diff
- **Problem:** The four cache fields are reset in `_clearCaches()` and separately initialized in `__init__`; adding a cache later means remembering both.
- **Importance:** 1 — fine to notice.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Call `self._clearCaches()` from `__init__`.
