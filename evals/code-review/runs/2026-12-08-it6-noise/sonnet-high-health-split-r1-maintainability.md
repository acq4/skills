# Maintainability review: acq4/devices/Camera/Camera.py

Range: `175c16bf4865ef90eb7ad8f97aedd5739e20091d..8fe76c61063b6a874f7cd31ecf585bdf91723002` (mini-rig..claude/partial-task-results). Lens: maintainability. Scope: `acq4/devices/Camera/Camera.py`.

### F1. `_preciseTimingApplies()` claims to mirror `frameTimes()`, but the two conditions are separate copies that can drift

- **Where:** acq4/devices/Camera/Camera.py:826–832 (`_preciseTimingApplies`), :1059–1061 (condition inside `_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** The docstring says "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel." Nothing enforces that. `_computeFrameTimes` re-spells the same `triggerMode != "Normal" or triggerProtocol` test in its own `if ... == "Normal" and not ...: pass / elif len(onTimes) > 0` branch. That branch also requires `len(onTimes) > 0` and the DAQ result to hold an `exposure` column, while `_preciseTimingApplies` checks `"exposure" in self.bufferedChannels`. If someone changes how precise timing is decided in one place, partial results will mark frames settled (or hold them back) under a different rule from the one that computes the final times. That is exactly the "settled means final" guarantee, and the failure would only show up as the final-vs-settled mismatch error at `getResult()`, or not at all. The leftover `pass` branch and its comment ("Can we make a good guess...") sit beside the new predicate and make the duplication harder to see.
- **Importance:** 3 — two copies of one decision, with a docstring asserting they agree.
- **Action:** fix
- **Solutions:**
  - **F1.1** Have `_computeFrameTimes` ask the task (e.g. `self._task._preciseTimingApplies()` combined with the existing `len(onTimes) > 0` check) so the trigger-mode test lives in one place.
  - **F1.2** If the two must differ, reword the docstring to say "approximates" and name the extra conditions.

### F2. `_ExposureEdges` docstring says it uses `frameTimes()`' edge rule, but the off-edge rule it states is not the one `frameTimes()` uses

- **Where:** acq4/devices/Camera/Camera.py:866–872 (docstring), :1052 (`np.argwhere(exd < 0.5)` in `_computeFrameTimes`), :893 (`exd < -0.5`)
- **Scope:** in-diff
- **Problem:** The class docstring says it uses `frameTimes()`' rule, "an off-edge, less by more than 0.5". `frameTimes()` actually selects off-times with `exd < 0.5`, which is every sample that is not a rising edge. Only the on-edge rule (`exd > 0.5`, plus sample 0 when `triggerProtocol`) is shared. The final on-times do not depend on the off-times, so the result is probably still right. But a maintainer who reads the docstring will believe the detection is shared and verified. They may "fix" one side to match the other, or trust the comment when debugging a frame-settlement mismatch. Nothing checks the claim. The new code is also a second hand-written copy of the edge scan, with its own `startsHigh` special case.
- **Importance:** 3 — a comment asserting equivalence that is false for the off-edge half, on code whose whole purpose is bit-exact agreement.
- **Action:** fix
- **Solutions:**
  - **F2.1** Narrow the docstring to what is true: on-edges follow `frameTimes()`' rule; the off-edge is only used to decide that the last pulse has ended, and is deliberately stricter than the `exd < 0.5` used for `offTimes`.
  - **F2.2** Share the on-edge detection (`exd > 0.5`, `startsHigh`) between `_ExposureEdges` and `_computeFrameTimes` so there is one implementation.

### F3. `getResult()` falls back to a brand-new result object with only a log warning

- **Where:** acq4/devices/Camera/Camera.py:781–784
- **Scope:** in-diff
- **Problem:** When the final frames do not extend the partial result, the code logs "Final frames do not extend the partial result; returning a new object" and carries on. The stated design is that a mismatch makes `getResult()` log and raise rather than return a different object. Anyone who was handed the partial result (docks, handlers) now holds an object that silently diverges from the one that is stored. The message has no frame counts or index of the first mismatch, so the person debugging cannot tell why. The failure leaves a log line, so it is not fully silent, but the behaviour differs from the DAQ side's contract and the log says nothing about what went wrong.
- **Importance:** 3 — the fallback contradicts the documented loud-failure policy and gives little to debug with.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Raise instead of falling back, consistent with the DAQ result's behaviour.
  - **F3.2** Keep the fallback, but log how many frames each side had and where they first differ, and mention in the `getResult` docstring that the object identity guarantee can be broken.

### F4. `CameraTaskResult.info()["preciseTiming"]` depends on whether `frameTimes()` has been called, and now also on cache clears from partial updates

- **Where:** acq4/devices/Camera/Camera.py:~955–966 (`info`), :~930 (`_clearCaches` resets `_frameTimesPrecise`)
- **Scope:** in-diff (the cache reset and the new `validFrames` key are new; the dependence on call order was already there)
- **Problem:** `info()` reports `self._frameTimesPrecise`, a field set only as a side effect of `frameTimes()`. The docstring does not say so. `_clearCaches()` now resets it to `False` on every partial that changes the frames or DAQ result. A consumer that calls `info()` on a partial result before `frameTimes()`/`asMetaArray()` gets `preciseTiming: False` even when the timing is precise. `storeResult` happens to build the `asMetaArray()` before `info()`, but only because of the evaluation order of the dict literal.
- **Importance:** 2 — an order-dependent value that is easy to get wrong, with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Have `info()` call `self.frameTimes()` first, or compute precision separately from the cached times.

### F5. `partialResult()` and `_updatePartial()` drop work silently, and the fixed-count case is handled by duck typing

- **Where:** acq4/devices/Camera/Camera.py:802–816 (`partialResult`), :935–946 (`_updatePartial`)
- **Scope:** in-diff
- **Problem:** Three paths give up quietly and leave nothing for someone debugging a "why did the frame update lag" report:
  - the non-blocking `_partialLock.acquire` fails and the stale object is returned;
  - `self._future is None` returns `self.resultObj`, which may be `None`;
  - `_updatePartial` returns without updating when `self.lock.tryLock()` fails.

  The first and third are explained in docstrings and are reasonable. None leaves a trace and none feeds `partialResultErrors`. Separately, `getattr(self._future, "peekAtResult", None)` treats a missing method as "fixed-count acquisition, no frames until the end". The comment above it names that case, but the check is for the method and not for `fixedFrameCount`. A future type that is missing `peekAtResult` for any other reason (or a renamed method) would produce zero frames with no error. `settleSpecs()` already branches on `fixedFrameCount is not None` explicitly.
- **Importance:** 2 — individually defensible, but together they make a silent "no frames" outcome hard to diagnose.
- **Action:** fix
- **Solutions:**
  - **F5.1** Branch on `self.fixedFrameCount is not None` (as `settleSpecs` does) instead of probing for the method, and let a missing `peekAtResult` on the normal path raise.
  - **F5.2** Add a debug-level log or a skipped-partial counter on the lock-contention paths.

### F6. Dead code kept alive by the re-indent of `_computeFrameTimes`

- **Where:** acq4/devices/Camera/Camera.py:~1018–1024 (`try: ... except: raise`), :~1060–1064 (`pass` branch), :~1087 (`if framePeriod is not None`)
- **Scope:** outside-diff (these lines existed before; the diff only re-indents them)
- **Problem:** `try/except: raise` does nothing. The `if ... pass` branch only exists to carry a comment. `framePeriod` is always assigned a number, so the `is not None` test never fails. The diff touches every one of these lines, so the next reader sees them as deliberate.
- **Importance:** 1 — pre-existing and harmless, but the refactor moved up to the code without cleaning it.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Drop the no-op `try/except: raise` and the always-true `framePeriod is not None` check in a separate cleanup.
