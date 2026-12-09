# Maintainability review: acq4/devices/Camera/Camera.py (mini-rig 175c16b .. claude/partial-task-results 8fe76c6)

### F1. getResult() docstrings promise the same object, but the code can silently hand back a different one

- **Where:** acq4/devices/Camera/Camera.py:765-786 (CameraTask.getResult), 905-910 (CameraTaskResult docstring)
- **Scope:** in-diff
- **Problem:** `getResult()` is documented as returning "the object partialResult() returned, if any", and the class docstring says "getResult() completes the same object". If the final frames do not extend the settled prefix, the code logs a warning and builds a brand-new `CameraTaskResult`. Anyone holding the partial object (a dock, an analysis module) keeps frames that disagree with the stored result, and the docstrings do not say this can happen. The stated design for the DAQ side is to raise in this case, so a reader will assume the camera does too. The only trace is one warning line. The `self.resultObj = result` assignment is also redundant on the reuse path.
- **Importance:** 3 — the guarantee readers rely on is stated unconditionally but is conditional, and the failure leaves only a log line.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Raise, as the DAQ path does, so the failure is loud and the docstrings stay true.
  - **F1.2** Keep the fallback, but say in both docstrings that identity is not guaranteed, and mark the replacement on the result (for example `info()`) so consumers can tell.

### F2. `_ExposureEdges` docstring claims the same edge rule as frameTimes(), but the off-edge rule differs

- **Where:** acq4/devices/Camera/Camera.py:866-873 (docstring), 1049 (`inds = np.argwhere(exd < 0.5)` in `_computeFrameTimes`), 897 (`exd < -0.5`)
- **Scope:** in-diff
- **Problem:** The docstring says it "uses CameraTaskResult.frameTimes()' edge rule" and defines an off-edge as "less by more than 0.5". `frameTimes()` selects off-times with `exd < 0.5`, which matches every non-rising sample, not only falling ones. The on-edge rule does match. Whoever later changes one detector, or debugs a frame-count mismatch between the incremental and whole-record paths, will trust a claim that is false for half of the rule. The false half currently has no effect, because those off-times only feed values that are never used (see F5). If that code ever starts using them, the two detectors will disagree and nothing flags it.
- **Importance:** 3 — an unverified "same rule" claim guards a settlement decision, and part of it is wrong.
- **Action:** fix
- **Solutions:**
  - **F2.1** Reword the docstring: only the on-edge rule is shared with `frameTimes()`, and say why the off-edge definition is stricter.
  - **F2.2** Have both code paths call one shared edge-finding helper, so the claim cannot drift.

### F3. The "exposure timing applies" condition is written twice

- **Where:** acq4/devices/Camera/Camera.py:829-837 (`_preciseTimingApplies`), 1057-1063 (inline `triggerMode == "Normal" and not triggerProtocol` check in `_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies()` claims to say whether `frameTimes()` will take times from the exposure channel. It restates the trigger condition that `_computeFrameTimes` tests on its own, inverted and attached to an empty `pass` branch. It tests `"exposure" in self.bufferedChannels`, while `_computeFrameTimes` tests `daqResult.hasColumn("Channel", "exposure")` plus `len(onTimes) > 0`. If someone changes the trigger rules in only one place, partials will mark frames settled using the wrong rule. They would then publish frames whose times later change, or hold back frames forever. The docstring is the only link between the two.
- **Importance:** 3 — two copies of a decision with distant consumers, kept in sync only by a docstring.
- **Action:** fix
- **Solutions:**
  - **F3.1** Make `_computeFrameTimes` call `_preciseTimingApplies()` for the trigger part and delete the empty `pass` branch.
  - **F3.2** If the duplication stays, add a pointer comment in `_computeFrameTimes` saying `_settledFrameCount` depends on this condition.

### F4. `_settledFrameCount` reads like a query but mutates state, and holds frames back with no trace

- **Where:** acq4/devices/Camera/Camera.py:839-851
- **Scope:** in-diff
- **Problem:** The name and the docstring ("Return how many of the nArrived frames have final times") suggest a pure computation. It lazily creates `self._exposureEdges` and advances it with `edges.update(...)`. It is only correct when called once per partial, in order, from one thread, and the docstring's "Reader thread." is the only hint. It also returns 0 when the exposure column is missing, and uses `settlement().get("exposure", 0)` as a default of 0. A person debugging "no camera frames appear during the run" sees nothing in the logs for a missing column, an unsettled exposure channel, or an unexpected row layout.
- **Importance:** 2 — the surprise is real but contained; the fix is easy.
- **Action:** fix
- **Solutions:**
  - **F4.1** Rename it (for example `_advanceSettledFrameCount`) and state in the docstring that it is stateful and must be called in order.
  - **F4.2** Log once at debug or warning level when the exposure column is absent while exposure timing applies.

### F5. Dead computations in `_computeFrameTimes` now run on small partial prefixes

- **Where:** acq4/devices/Camera/Camera.py:1049-1063 (`offTimes`, `txLen`, `expLen`, the `pass` branch)
- **Scope:** outside-diff (the lines are only re-indented by this change; they date from 2020)
- **Problem:** `offTimes`, `txLen` and `expLen` are computed and never read afterwards, and the first branch is a bare `pass` with a comment. Before this change they ran once, on a whole record. Partial results now run them on every growing prefix, with as few as one frame. Each `.mean()` there can be over an empty slice, which logs numpy RuntimeWarnings. A reader chasing those warnings, or the "what are txLen and expLen for" question, finds nothing that uses them. Because the lines are in the file being reworked, the next person will assume they matter.
- **Importance:** 2 — the dead code is harmless, but it is more visible now. Deleting it needs care, because it also decides what `frameTimes()` does for off-edges (see F2).
- **Action:** log_friction
- **Solutions:**
  - **F5.1** Delete `offTimes`, `txLen`, `expLen` and the `pass` branch in a separate cleanup commit.

### F6. State and construction are spread over redundant flags and duck typing

- **Where:** acq4/devices/Camera/Camera.py:629-630, 766, 799, 810-812 (`_resultComplete`, `getattr(self._future, "peekAtResult", None)`), 914-931 (`__init__` versus `_clearCaches`), 975 and 1010 (underscore methods called across the two classes)
- **Scope:** in-diff
- **Problem:** Four small points that add up:
  - `_resultComplete` repeats what `resultObj.isComplete()` already says, and the two must be set together.
  - A fixed-frame acquisition is recognised in `settleSpecs` by `fixedFrameCount`, but in `partialResult` by whether the future happens to have `peekAtResult`. Nothing says these two tests are meant to agree.
  - `_clearCaches` repeats four assignments that `__init__` also makes. Adding a cache to one and not the other leaves a stale value.
  - `CameraTask` drives `CameraTaskResult` through `_isPrefixOf`, `_finish` and `_updatePartial`. This is a protocol between two classes under private names.
- **Importance:** 2 — each is a small trap, and each has a cheap fix.
- **Action:** fix
- **Solutions:**
  - **F6.1** Drop `_resultComplete` and test `resultObj is not None and resultObj.isComplete()`.
  - **F6.2** In `partialResult`, test `self.fixedFrameCount is not None` instead of using `getattr`, so both places share one rule.
  - **F6.3** Have `__init__` call `_clearCaches()`.

### F7. A result with no frames has no `validFrames`, although every result is described as recording it

- **Where:** acq4/devices/Camera/Camera.py:970-976 (`CameraTaskResult.info`)
- **Scope:** in-diff
- **Problem:** `info()` returns `{}` when there are no frames, and the docstring says it "Adds ... 'validFrames'". Early partials, and any task that ends with no frames, therefore carry no `validFrames` key. A consumer reading `info()['validFrames']` hits a `KeyError` exactly when no frames have settled yet. The docstring does not mention the empty case.
- **Importance:** 2 — the quirk was there before, but the new key makes the empty case matter.
- **Action:** fix
- **Solutions:**
  - **F7.1** Document in the `info()` docstring that the empty case has no `validFrames`.
  - **F7.2** Return `{"validFrames": 0}` for the empty case, if no caller relies on `info() == {}`.
