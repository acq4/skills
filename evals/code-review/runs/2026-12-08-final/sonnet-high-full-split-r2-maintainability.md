# Maintainability review: acq4/devices/Camera/Camera.py (mini-rig@175c16b..claude/partial-task-results@8fe76c6)

### F1. `_ExposureEdges` docstring claims it uses `frameTimes()`' edge rule, but `frameTimes()` uses a different off-edge rule

- **Where:** acq4/devices/Camera/Camera.py:866-873 (docstring), acq4/devices/Camera/Camera.py:1048 (`np.argwhere(exd < 0.5)`)
- **Scope:** in-diff
- **Problem:** The docstring says an off-edge is a sample "less by more than 0.5", and that this is `CameraTaskResult.frameTimes()`' rule. `_computeFrameTimes` does not do that: it takes `exd < 0.5`, which is every non-rising sample, not just falling edges. The new class implements `exd < -0.5`. Only the on-edge rule really matches. A maintainer who changes one edge rule, trusting the docstring that the two agree, will break the match between the settled-frame count and the frame times computed at the end. Someone who notices the difference later cannot tell which side is the intended rule. The off-edge rule in `frameTimes()` may itself be a typo, and the docstring hides that.
- **Importance:** 3 — a comment claiming the two code paths agree, when they do not, will mislead whoever edits either one.
- **Action:** fix
- **Solutions:**
  - **F1.1** Reword the docstring so it claims the on-edge rule only and states the off-edge rule it actually uses (`< -0.5`). Add a note that `frameTimes()` currently uses `< 0.5`.
  - **F1.2** Log the `exd < 0.5` line in `_computeFrameTimes` as friction (outside the diff) and decide there which rule is right.

### F2. The "is precise exposure timing in play" rule and the edge detection are written out in three places

- **Where:** acq4/devices/Camera/Camera.py:831-837 (`_preciseTimingApplies`), :1045 and :1059 (`_computeFrameTimes` re-checks `triggerMode == "Normal"` and `triggerProtocol` inline), :865-905 (`_ExposureEdges` repeats the on-edge scan)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` says it is "True if `CameraTaskResult.frameTimes()` will take frame times from the exposure channel". `frameTimes()` does not call it. It keeps its own inline copy of the trigger condition, and it also needs a non-empty `onTimes` before it sets `precise`. So the docstring overclaims, and the rule exists twice. If the trigger rule changes in one place (a new trigger mode, say), partials will settle frames by one rule and the final result will compute times by another, with no error. Nothing ties the three copies together.
- **Importance:** 3 — the rules must be edited in step, but nothing says so or enforces it.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` branch on the same task-level predicate as `_preciseTimingApplies`, so there is one definition.
  - **F2.2** Soften the `_preciseTimingApplies` docstring to "when the exposure channel is expected to drive frame times", and add a one-line pointer in each place to the others.

### F3. `info()` omits `validFrames` when there are no frames, though it is documented as always added

- **Where:** acq4/devices/Camera/Camera.py:967-977
- **Scope:** in-diff
- **Problem:** The new docstring says `info()` "Adds 'preciseTiming' and 'validFrames' (number of frames in this result)". The early `return {}` for an empty result still comes first. A consumer, such as a dock watching partials, that reads `info()['validFrames']` on the early (zero-frame) partial gets a `KeyError`. The stated intent, "Every result records ... validFrames (cameras: validFrames)", suggests that is not wanted. The docstring and the behaviour disagree.
- **Importance:** 2 — easy to trip over, and easy to fix.
- **Action:** fix
- **Solutions:**
  - **F3.1** Say in the docstring that both keys are absent for a result with no frames.
  - **F3.2** Return `{"preciseTiming": False, "validFrames": 0}` for an empty result, if empty `info()` is not relied on elsewhere.

### F4. `getResult()` docstring promises the same object, but one path returns a new one

- **Where:** acq4/devices/Camera/Camera.py:765 (docstring), :775-784
- **Scope:** in-diff
- **Problem:** The docstring says getResult returns "the object partialResult() returned, if any". When the final frames do not extend the partial frames, it logs a warning and builds a new `CameraTaskResult`. A caller that kept the partial object then holds a stale one that is never completed, and the docstring says nothing about it. `self.resultObj = result` is also reassigned in the branch where it does not change.
- **Importance:** 2 — the warning is logged, so it is not silent, but the contract in the docstring is wrong for that path.
- **Action:** fix
- **Solutions:**
  - **F4.1** Add "(a new object, with a logged warning, if the final frames do not extend the partial ones)" to the docstring.

### F5. Partial updates are skipped or dropped without a trace

- **Where:** acq4/devices/Camera/Camera.py:810-811 (`getattr(self._future, "peekAtResult", None)`), :934-936 (`_updatePartial` returns when `tryLock()` fails)
- **Scope:** in-diff
- **Problem:** Two quiet fallbacks. (a) `_updatePartial` returns without updating when a consumer holds the result lock, for example while it is reading `asArray()` or `frameTimes()`. That is documented, but there is no log, counter or debug line. Someone asking why the camera dock froze mid-run has no evidence. (b) Fixed-count acquisitions are detected by duck-typing on a missing `peekAtResult` method. The comment explains the intent. A future frame-acquisition future that simply forgets to implement the method would produce no partial frames and no message. The task's own `fixedFrameCount` check already says which case applies.
- **Importance:** 2 — each is small, and together they make live-update problems hard to debug.
- **Action:** log_friction
- **Solutions:**
  - **F5.1** Branch on `self.fixedFrameCount is not None` instead of probing for the method, so a missing method raises.
  - **F5.2** Add a debug log or skipped-update counter in `_updatePartial`.

### F6. `_clearCaches` repeats the cache initialisation in `__init__`

- **Where:** acq4/devices/Camera/Camera.py:915-928
- **Scope:** in-diff
- **Problem:** The four cache fields are reset by hand in `__init__` and again in `_clearCaches`. Adding a cache field needs two edits, and a forgotten one means stale data after a partial update.
- **Importance:** 1 — small and unlikely to bite.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Have `__init__` call `_clearCaches()`.
