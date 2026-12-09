# Maintainability review: acq4/devices/Camera/Camera.py

Range: mini-rig 175c16bf..claude/partial-task-results 8fe76c61. Only `acq4/devices/Camera/Camera.py` is in scope. Line numbers are at head.

### F1. getResult() quietly swaps in a new result object, which goes against its own docstring and the PR's "loud failures" rule

- **Where:** acq4/devices/Camera/Camera.py:764–785 (docstring at 765, fallback at 776–783)
- **Scope:** in-diff
- **Problem:** The docstring promises "the object partialResult() returned, if any", and the stated intent says that when settled data disagrees with the final data, `getResult()` "logs and raises instead of returning a different object". The camera does neither. When the final frames do not extend the partial frames, it logs a warning and returns a new `CameraTaskResult`. The object handed to partial-result handlers is left behind: it is never `_finish`ed, `isComplete()` stays False, and its frames are stale. A dock or analysis module that kept the partial and waits for `isComplete()` will wait forever, or will show data that differs from what was stored. The only clue is a warning line in the log. The behaviour is deliberate (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`), so this is a policy that differs from the DAQ path, and nothing in the code or the docstring tells the reader that.
- **Importance:** 3. The next maintainer will trust either the docstring or the PR's invariant, and both are wrong for the camera.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Do what the DAQ path does and raise (after logging), so the invariant "the partial result is the final result" holds everywhere.
  - **F1.2** Keep the fallback, but say in the `getResult()` docstring that this case returns a new object, and mark the abandoned partial (for example complete it, or flag it) so consumers holding it are not left waiting.

### F2. The `_ExposureEdges` docstring claims to use frameTimes()' edge rule, but the off-edge rule is different

- **Where:** acq4/devices/Camera/Camera.py:865–871 (docstring), 1048 (`frameTimes` off-edge rule)
- **Scope:** in-diff
- **Problem:** The docstring says the class "Uses CameraTaskResult.frameTimes()' edge rule" and defines an off-edge as a sample that is "less by more than 0.5". `_ExposureEdges.update` does use `exd < -0.5`. But `_computeFrameTimes` finds off-edges with `np.argwhere(exd < 0.5)`, which matches every sample that does not rise, flat samples included. So the two rules differ. Today this does no harm, because in `frameTimes` the off times feed only the unused `txLen` and `expLen`. But the docstring states a coupling that nothing checks. A maintainer who changes one detector and trusts the docstring will think the other still matches. One who "fixes" `frameTimes` to agree may change behaviour they did not mean to change.
- **Importance:** 3. A false claim of equivalence between two pieces of timing code.
- **Action:** fix
- **Solutions:**
  - **F2.1** Restate the docstring to cover only what `_ExposureEdges` shares with `frameTimes` (the on-edge rule and the start-high rule), and say that its off-edge rule is its own.
  - **F2.2** Have both use one shared edge-detection helper, so the claim holds by construction.

### F3. `_preciseTimingApplies()` repeats frameTimes()' trigger condition instead of sharing it

- **Where:** acq4/devices/Camera/Camera.py:831–837, 1057–1066
- **Scope:** in-diff
- **Problem:** The docstring says it returns "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". It works this out by restating the trigger test (`triggerMode != "Normal" or triggerProtocol`, plus an exposure channel), while `_computeFrameTimes` keeps its own inverted copy (`== "Normal" and not triggerProtocol`) and checks `daqResult.hasColumn` instead of `bufferedChannels`. Frame settlement depends on the two staying in agreement: if `frameTimes` starts using exposure data in Normal mode and the helper is not updated, frames are published as settled before their times are final. Nothing ties the two together except the docstring.
- **Importance:** 3. Hidden coupling between the settlement gate and the computation it guards.
- **Action:** fix
- **Solutions:**
  - **F3.1** Have `_computeFrameTimes` decide whether to use exposure times by calling `self._task._preciseTimingApplies()` (or a shared module-level predicate), so there is one copy of the rule.

### F4. Fixed-count acquisitions are detected two different ways, and one of them is a silent duck-typing fallback

- **Where:** acq4/devices/Camera/Camera.py:809–811, 821–822
- **Scope:** in-diff
- **Problem:** `settleSpecs()` decides "frames never settle during the run" with `self.fixedFrameCount is not None`. `partialResult()` makes the same decision with `getattr(self._future, "peekAtResult", None)` and treats a missing method as zero frames. If `peekAtResult` is renamed, or a future type is swapped in that lacks it, partials quietly publish zero frames for normal acquisitions, while `settleSpecs()` still reports frames updating at "camera timestamps". The TaskRunner `!` report would then say nothing is wrong, and nothing would be logged.
- **Importance:** 2. Two sources of truth for one fact, and the failure mode leaves no trace.
- **Action:** fix
- **Solutions:**
  - **F4.1** Branch on `self.fixedFrameCount is not None` in `partialResult()` as well, and call `self._future.peekAtResult()` directly otherwise, so a missing method raises instead of hiding.

### F5. Partial updates are dropped silently when either lock is busy

- **Where:** acq4/devices/Camera/Camera.py:801–802, 933–936
- **Scope:** in-diff
- **Problem:** `partialResult()` returns the previous object without updating it if `_partialLock` is held, and `_updatePartial` does nothing if `result.lock` is held (for example while a GUI thread builds `asMetaArray()` over many frames). The second case is noted in a docstring, but neither path leaves any trace at runtime, and the `partialResult()` docstring says the result holds "the frames settled so far". Someone debugging a camera dock that stalls during a run has no sign that updates are being skipped rather than not arriving.
- **Importance:** 2. Intended behaviour, but invisible when you are debugging.
- **Action:** fix
- **Solutions:**
  - **F5.1** Mention in the `partialResult()` docstring that an update may be skipped, leaving the previous settlement in place, and log a debug-level message when a skip happens.

### F6. `_clearCaches()` resets `_frameTimesPrecise`, so `info()['preciseTiming']` goes back to False after each update

- **Where:** acq4/devices/Camera/Camera.py:927–931, 967–977
- **Scope:** in-diff
- **Problem:** `info()` reports `preciseTiming` from a cache that only `frameTimes()` fills. `_clearCaches()` (which runs on each partial update and in `_finish`) resets the flag to False. So a caller that reads `info()` before anything has called `frameTimes()` sees `preciseTiming: False` for a precisely timed result, even though it read True a moment earlier. `asMetaArray()` happens to call `frameTimes()` first, which hides the problem. Before this change the flag could only move from False to True. Now it can move back.
- **Importance:** 2. `info()` reports a stale cache as if it were a fact.
- **Action:** fix
- **Solutions:**
  - **F6.1** Have `info()` call `self.frameTimes()` (under the lock) before it reads `_frameTimesPrecise`.

### F7. The `try: ... except: raise` wrapper in `_computeFrameTimes` does nothing

- **Where:** acq4/devices/Camera/Camera.py:1020–1023
- **Scope:** in-diff (the block was re-indented by this change; the code itself is older)
- **Problem:** A bare `except: raise` around the frame-time extraction does nothing. It makes the reader look for error handling that isn't there.
- **Importance:** 1. Noise in lines the diff already touches.
- **Action:** ignore
- **Solutions:**
  - **F7.1** Drop the wrapper while the block is being re-indented anyway.
