# Maintainability review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: maintainability. Assumes the code works; judges whether the next reader/debugger will understand it.

### F1. `_ExposureEdges` docstring claims it uses `frameTimes()`' edge rule; the off-edge rule is not the same

- **Where:** acq4/devices/Camera/Camera.py:865-875 (`_ExposureEdges` docstring), acq4/devices/Camera/Camera.py:1043-1050 (`_computeFrameTimes`, `inds = np.argwhere(exd < 0.5)`)
- **Scope:** in-diff
- **Problem:** The docstring says "Uses CameraTaskResult.frameTimes()' edge rule: an on-edge is a sample whose int32 value exceeds the previous one by more than 0.5 (an off-edge, less by more than 0.5)." The on-edge half is true. The off-edge half is not: `_computeFrameTimes` computes off times with `exd < 0.5`, which selects every sample that is not a rising edge, not only falling edges. `_ExposureEdges` uses `exd < -0.5`. A reader who trusts the docstring will assume the settled-frame count and the final frame times come from identical edge logic, and will "fix" one side to match the other, or will not think to check the other side when changing either rule. The comment is a claim nothing verifies.
- **Importance:** 3 — an unsound comment on the one invariant (partial edges == final edges) that the "settled means final" guarantee for camera frames rests on.
- **Action:** fix
- **Solutions:**
  - **F1.1** Correct the docstring to say only the on-edge rule (and the `startsHigh` first-sample rule) is shared, and that the off-edge test is deliberately the strict falling edge.
  - **F1.2** Drop the claim of sameness and instead point at the test that checks `_ExposureEdges` against `frameTimes()` on the same trace, if one exists; add one if not.

### F2. The same "is exposure-channel timing in effect / where are the edges" rule now lives in three places with only docstrings linking them

- **Where:** acq4/devices/Camera/Camera.py:`_preciseTimingApplies` (~line 828), `_ExposureEdges.update` (~line 880), `_computeFrameTimes` (~lines 1030-1075, the inline `triggerMode == "Normal" and not triggerProtocol` test and the `ex[0] > 0.5` startsHigh test)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` re-states the triggered-vs-Normal predicate that `_computeFrameTimes` evaluates inline (inverted, and additionally requiring `len(onTimes) > 0` and the exposure column to exist), and `_ExposureEdges` re-implements the on-edge scan. Its docstring says it is true "if CameraTaskResult.frameTimes() will take frame times from the exposure channel", which is only approximately so: `frameTimes()` also needs the exposure column present and at least one on-edge. A later change to the trigger logic in `_computeFrameTimes` (e.g. a new trigger mode) will not touch the other two, and the failure shows up as partial frames being released too early or never, which is hard to trace back.
- **Importance:** 3 — three copies of one rule with no shared code or test tying them together.
- **Action:** log_friction
- **Solutions:**
  - **F2.1** Extract the predicate into one method on the task (or a small module-level function) used by both `_preciseTimingApplies` and `_computeFrameTimes`.
  - **F2.2** Have `_computeFrameTimes` take its on-times from `_ExposureEdges` (or a shared function), so there is a single edge detector.
  - **F2.3** At minimum, add a comment in `_computeFrameTimes` naming the two other places that must change with it.

### F3. `getResult()` falls back to a different object with only a warning; its docstring says it returns the partial object

- **Where:** acq4/devices/Camera/Camera.py:`getResult` (~lines 764-790)
- **Scope:** in-diff
- **Problem:** The docstring reads "Return the completed CameraTaskResult: the object partialResult() returned, if any." When `_isPrefixOf(frames)` is false, the code logs a warning and builds a brand-new `CameraTaskResult`, so any consumer holding the partial object now holds one that never completes and disagrees with the stored result. The stated intent for this change is that such disagreement "logs and raises instead of returning a different object"; the camera path does the opposite, and the docstring does not mention the exception. Someone debugging a dock that froze on a stale camera frame has only one warning line to go on, and the code reads as if the identity guarantee always held.
- **Importance:** 3 — the fallback contradicts both the docstring and the stated contract for every other device.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Raise (after logging) to match the DAQ behaviour in the stated intent.
  - **F3.2** Keep the fallback, but document it in the docstring and flag it on the result (e.g. in `info()`), as is done for `partialsFailed` on DAQ channels, so it is discoverable.

### F4. `info()` docstring says it adds `validFrames`, but returns `{}` (no `validFrames`) when there are no settled frames

- **Where:** acq4/devices/Camera/Camera.py:`CameraTaskResult.info` (~lines 957-968)
- **Scope:** in-diff
- **Problem:** The docstring says "Adds 'preciseTiming' and 'validFrames' (number of frames in this result)", and the stated intent says every result records `validFrames`. The early return for zero frames keeps the old `{}`. During a run the first partials will routinely have zero settled frames, so a consumer doing `info()['validFrames']` gets a KeyError precisely in the new partial-result case, while a reader of the docstring would not expect that.
- **Importance:** 2 — easy to fix, small blast radius, but the docstring is misleading for the new use.
- **Action:** fix
- **Solutions:**
  - **F4.1** Return `{"validFrames": 0}` (and `preciseTiming`) for the empty case, or
  - **F4.2** State in the docstring that the keys are absent when there are no frames.

### F5. Partial updates are skipped silently when a lock is busy, leaving nothing to debug with

- **Where:** acq4/devices/Camera/Camera.py:`CameraTask.partialResult` (~lines 797-817, `acquire(blocking=False)`), `CameraTaskResult._updatePartial` (~lines 936-950, `tryLock`)
- **Scope:** in-diff
- **Problem:** Both paths drop the update with no log, counter or return value. In `partialResult` the caller gets back `self.resultObj` (possibly `None`, or stale) as if the call had succeeded. In `_updatePartial`, the docstring "Skipped while the lock is held" does not say which lock (the result's `lock`, versus `CameraTask._partialLock` and `CameraTask.lock`, three locks with near-identical names). Skipping is a reasonable design, but when the camera dock stops updating, nobody can tell whether partials are being skipped, how often, or why.
- **Importance:** 2 — design is defensible; observability and naming are the gap.
- **Action:** fix
- **Solutions:**
  - **F5.1** Count skipped updates (or log at debug level once per task) so a stuck dock is diagnosable.
  - **F5.2** Reword the docstring to name the lock ("skipped if a consumer holds this result's lock; the next partial retries") and rename `_partialLock` to something that says what it guards (e.g. `_partialStateLock`).

### F6. Cache-reset fields duplicated between `__init__` and `_clearCaches`

- **Where:** acq4/devices/Camera/Camera.py:`CameraTaskResult.__init__` (~lines 916-920) and `_clearCaches` (~lines 926-930)
- **Scope:** in-diff
- **Problem:** Four cache fields (`_marr`, `_arr`, `_frameTimes`, `_frameTimesPrecise`) are initialised in `__init__` and again in the new `_clearCaches`. Adding a fifth cache means remembering both places; forgetting `_clearCaches` yields stale data across partial updates, which is exactly the failure mode the new method exists to prevent.
- **Importance:** 2 — one-line fix (call `self._clearCaches()` from `__init__`).
- **Action:** fix
- **Solutions:**
  - **F6.1** Have `__init__` call `_clearCaches()` instead of assigning the four fields itself.

### F7. Dead code and no-op branches in `_computeFrameTimes` (pre-existing, re-indented by this diff)

- **Where:** acq4/devices/Camera/Camera.py:`_computeFrameTimes` (`try: ... except: raise`; `txLen`/`expLen` computations; the `if ...Normal...: pass` branch with its comment)
- **Scope:** outside-diff (lines are touched only by indentation)
- **Problem:** `try/except: raise` does nothing. `txLen` and `expLen` are computed and never used. The `if triggerMode == "Normal" and not triggerProtocol:` branch is `pass` plus a comment about an unimplemented idea. Together with the `exd < 0.5` off-edge test (F1), a reader modelling "how exposure edges feed frame times" has to work out which parts actually matter, and the new `_ExposureEdges` copy makes that question more pressing because it has to match only the live parts.
- **Importance:** 2 — real noise, but unrelated to the feature and pre-existing.
- **Action:** log_friction
- **Solutions:**
  - **F7.1** Remove the unused `offTimes`/`txLen`/`expLen` computation and the no-op `try/except`, in a separate cleanup commit, ideally together with F2.2 so only live logic remains.

### F8. Short, generic local names in the new partial-result path

- **Where:** acq4/devices/Camera/Camera.py:`CameraTask.partialResult` (`n`, `peek`, `arrived`)
- **Scope:** in-diff
- **Problem:** `n` is "number of settled frames", `arrived` is "frames received so far", and `peek` is a method-or-None used as a capability probe. The comment `# fixed-count acquisitions deliver their frames only at the end` sits above the `getattr` but never says that the fixed-count future type lacks `peekAtResult` (the reason for the probe), so a reader may delete the `getattr` as defensive clutter and break fixed-count tasks.
- **Importance:** 1 — minor wording.
- **Action:** ignore
- **Solutions:**
  - **F8.1** Rename `n` to `nSettled`, and reword the comment to "fixed-count futures have no peekAtResult(): their frames arrive only at the end".
