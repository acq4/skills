# Maintainability review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

Lens: maintainability. Assumes the code works; looks at what the next reader or debugger would get wrong.

### F1. `_ExposureEdges` docstring says it uses `frameTimes()`' edge rule, but the off-edge rule differs and nothing ties the two together

- **Where:** acq4/devices/Camera/Camera.py:865-870 (`_ExposureEdges` docstring), 1033-1041 and 1050 (`_computeFrameTimes`: `exd > 0.5` on-edges, `exd < 0.5` off-edges), 889-899 (`_ExposureEdges.update`: `exd < -0.5`)
- **Scope:** in-diff
- **Problem:** The docstring claims "Uses CameraTaskResult.frameTimes()' edge rule: ... an off-edge, less by more than 0.5". `_computeFrameTimes` actually computes off-times with `exd < 0.5` (every sample that is not a rising step), not `exd < -0.5`. The claim is therefore false for the off-edge half. The on-edge half is a second copy of the same logic (including the "triggerProtocol and ex[0] > 0.5 counts as an on-edge at sample 0" special case), kept in step only by this docstring. Someone changing the pulse rule in `_computeFrameTimes` (or "fixing" `< 0.5` to `< -0.5`) will not know the settlement code in `_settledFrameCount` has to change with it. If the two disagree, frames get published as settled while their final times still move, and the tests that check final data against partial data would be the only signal. A reader trusting the docstring will also assume the existing off-edge rule is `-0.5`.
- **Importance:** 3 — a comment asserting an equivalence that is false and unchecked, over duplicated logic that must stay identical.
- **Action:** fix
- **Solutions:**
  - **F1.1** Correct the docstring to say what is true (on-edge rule and sample-0 rule are copied from `_computeFrameTimes`; off-edge is a proper falling-edge test, deliberately different) and add a cross-reference comment at the on-edge lines in `_computeFrameTimes` ("keep in step with `_ExposureEdges`").
  - **F1.2** Extract the on-edge detection (including the `startsHigh` rule) into one helper that both `_computeFrameTimes` and `_ExposureEdges` call.

### F2. "Does precise timing apply" is decided in two places, and the helper's docstring overstates what it checks

- **Where:** acq4/devices/Camera/Camera.py:827-833 (`_preciseTimingApplies`), 1064-1071 (`_computeFrameTimes` branch), 818-826 (`settleSpecs`), 836-846 (`_settledFrameCount`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` is documented as "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". `frameTimes()` re-derives that from `camCmd` with its own `triggerMode == "Normal" and not triggerProtocol` test, and also needs an exposure column in the DAQ result and `len(onTimes) > 0`, none of which the helper checks. The two conditions are written differently (one positive, one a negated `if ...: pass elif`), so a change to either, for instance a new trigger mode, silently makes `settleSpecs()` report frames as settling at 0 delay (or after exposure) when the final times are computed the other way. The only coupling is the docstring. In the opposite direction, a reader debugging "why are no frames settling" will look at the helper believing it mirrors `frameTimes()` fully.
- **Importance:** 3 — a duplicated decision with an unchecked claim of equivalence; a future edit to one half causes a quiet mismatch.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` call `self._task._preciseTimingApplies()` for its branch, so the decision lives in one place, and narrow the docstring to what the helper really tests (trigger configuration plus a buffered exposure channel).
  - **F2.2** If the duplication is kept, reword the docstring ("mirrors the branch in `_computeFrameTimes`; update both") and place a matching note at the branch.

### F3. `CameraTaskResult` and `getResult()` docstrings promise "the same object", but the fallback path returns a different one

- **Where:** acq4/devices/Camera/Camera.py:765 (`getResult` docstring), 779-783 (fallback), 909-913 (class docstring: "getResult() completes the same object"), `partialResult` docstring ("Return the CameraTaskResult getResult() will return")
- **Scope:** in-diff
- **Problem:** The three docstrings state an invariant that handlers rely on (the partial object is the final object), but the code deliberately breaks it when `_isPrefixOf` fails, with a warning and a brand-new `CameraTaskResult`. The warning is good, but a consumer reading the docstrings has no indication it can happen, and what it does with a partial it already holds is not stated. The docstring should say "normally" and name the exception.
- **Importance:** 2 — the claim is mostly true, and the divergence is logged; only the documentation is slightly overconfident.
- **Action:** fix
- **Solutions:**
  - **F3.1** Add "unless the final frames do not extend the partial ones (logged); then a new object is returned" to the `getResult()` docstring.

### F4. A skipped partial update leaves no trace

- **Where:** acq4/devices/Camera/Camera.py:798-802 (`partialResult` non-blocking `_partialLock.acquire` falling back to `return self.resultObj`), 935-948 (`_updatePartial`: `if not self.lock.tryLock(): return`)
- **Scope:** in-diff
- **Problem:** Two places drop an update when a lock is busy and return silently. The behaviour is documented in a docstring ("Skipped while the lock is held") but nothing is counted or logged. Someone looking at "the camera dock shows frames 40 ms late" or "settled count did not advance this partial" cannot tell a deliberate skip from a bug, and `partialResult()` returns a stale object that looks like a normal result. The feature is built around a user-visible report of why components lag (`partialResultErrors`, the red `!` button), and this lag cause never reaches it. The consequence is bounded because the next chunk catches up.
- **Importance:** 2 — contention-induced lag is by design and self-healing, but undiagnosable when it happens.
- **Action:** log_friction
- **Solutions:**
  - **F4.1** Keep a skipped-update counter on the task/result and include it in the lag report or at debug log level.
  - **F4.2** Accept as is, and mention in the `partialResult` docstring that a result may be returned unchanged when a consumer holds the result lock.

### F5. Duplicate state: `_resultComplete` alongside `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:629-630, 765-766, 797, 806, 785 (`_resultComplete`)
- **Scope:** in-diff
- **Problem:** The task keeps its own `_resultComplete` flag next to a result object that already carries `isComplete()`. Both are set in `getResult()` under `_partialLock` (and `_resultComplete` also guards the fast path of `partialResult()`), so they can't disagree today. A later edit that completes the result somewhere else (for example the `LaserTask`-style "compute once" path, or an error path) would need to remember both. The inline comment on `resultObj` ("created by the first partialResult() or getResult()") does not mention the flag.
- **Importance:** 1 — two flags that currently agree; not worth changing unless this area is touched again.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Read `self.resultObj is not None and self.resultObj.isComplete()` instead of keeping a separate flag.

### F6. `getattr(self._future, "peekAtResult", None)` encodes "fixed frame count" as duck typing

- **Where:** acq4/devices/Camera/Camera.py:808-811
- **Scope:** in-diff
- **Problem:** The only reason a future lacks `peekAtResult` is `fixedFrameCount is not None` (that future is an `asynch(...)` wrapper rather than the `acquireFrames` future), and the comment ("fixed-count acquisitions deliver their frames only at the end") gives that reason indirectly. If a future type gains or loses `peekAtResult` the behaviour changes quietly: `[]` is returned and frames just never settle, with no log. `settleSpecs()` branches on `self.fixedFrameCount` for the same fact, so the code decides it two different ways.
- **Importance:** 2 — works and is explained by the comment, but the same fact is expressed by two different mechanisms.
- **Action:** fix
- **Solutions:**
  - **F6.1** Branch on `self.fixedFrameCount is not None` (as `settleSpecs` does) and call `peekAtResult()` directly otherwise.

### F7. Dead and vestigial code is re-indented into the diff in `_computeFrameTimes`

- **Where:** acq4/devices/Camera/Camera.py:1020-1030 (`try: ... except: raise`), 1052-1066 (`pass` branch with a comment about a guess it does not make), ~1082 (`if framePeriod is not None`, always true)
- **Scope:** outside-diff (existing code, touched only by re-indentation)
- **Problem:** The bare `try/except: raise` does nothing, the `if ... : pass elif` carries a comment describing a feature that does not exist, and `framePeriod is not None` can never be false. A reader will try to find what the `pass` branch is supposed to do. These bear on the partial-results work because `_computeFrameTimes` is now run on partial frame lists, so readers will study it more than before.
- **Importance:** 1 — pre-existing; removal is only worth it as a separate change.
- **Action:** ignore
- **Solutions:**
  - **F7.1** Remove the no-op `try/except`, restructure the `pass` branch as `if not normal_trigger:`, and drop the always-true `framePeriod` check in a separate tidy-up.
