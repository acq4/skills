# Code-health review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

Sketch of the simplest change (done before reading the diff closely): the camera's frames are already collected by a future that can be peeked at. A partial result needs (a) a result object that can grow in place, (b) a rule for which arrived frames have final times, (c) a way to hand the same object to getResult(). The frame-time rule is already written in `CameraTaskResult.frameTimes()`; the simple version would reuse that code (or the part of it that finds exposure edges) rather than re-derive it, would keep one "is it finished" flag, and would treat both kinds of acquisition future the same.

Nothing the codebase doesn't offer was needed except the settlement vocabulary (`SettlementMixin`, `SettleSpec`), which the change adds in `acq4/util/partial_results.py`, outside this lens's path scope.

### F1. `_ExposureEdges` re-implements the exposure edge detection in `frameTimes()`, and its docstring claims the two use the same rule when they do not

- **Where:** acq4/devices/Camera/Camera.py:865–905 (`_ExposureEdges`), 1036–1050 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** The settlement decision (how many frames have final times) is made by one edge detector, and the final times are computed by a second, hand-copied one. The docstring says `_ExposureEdges` "Uses CameraTaskResult.frameTimes()' edge rule: ... (an off-edge, less by more than 0.5)". `frameTimes()` actually selects off samples with `exd < 0.5` (every sample that is not a rising edge), not `< -0.5`. The two agree today only because the `offTimes`/`txLen`/`expLen` values in `frameTimes()` are computed and never used, so the difference has no effect. The on-edge rule and the `startsHigh`/`triggerProtocol` rule are also duplicated. If someone later uses `offTimes` or changes the on-edge rule in one place, frames could be published as settled whose times then change, which the design forbids. The comment is an unverified safety claim and it is false as written.
- **Importance:** 4 — a duplicated rule whose correctness argument ("same rule") is stated in a comment and is wrong; failure mode is silent and breaks the settled-means-final contract.
- **Action:** fix
- **Solutions:**
  - **F1.1** Extract one on-edge helper (indices where the int32 diff exceeds 0.5, with the startsHigh rule) and call it from both `_ExposureEdges.update` and `_computeFrameTimes`, so the rule exists once.
  - **F1.2** If keeping two implementations, correct the docstring to say only the on-edge rule is shared, and add a test that feeds the same trace through both and compares on-edge indices.
  - **F1.3** (outside-diff, optional) Delete the dead `offTimes`/`txLen`/`expLen` computation in `_computeFrameTimes` so the only off-edge rule left is the new one.

### F2. The "does exposure timing apply" condition now exists in three places

- **Where:** acq4/devices/Camera/Camera.py:831–838 (`_preciseTimingApplies`), 1057–1062 (`_computeFrameTimes` branch on triggerMode/triggerProtocol), 821–827 (`settleSpecs`) and 841–843 (`_settledFrameCount`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` restates the `frameTimes()` condition ("triggerMode is not Normal or triggerProtocol is set") in a new method, but `_computeFrameTimes` still has its own inline copy of the negation and does not call it. The docstring says it is true "if CameraTaskResult.frameTimes() will take frame times from the exposure channel", which is only maintained by hand. It also swaps the result-side test (`daqResult.hasColumn("Channel","exposure")`) for `"exposure" in self.bufferedChannels`, so the two conditions differ in what they check. A change to one site (for example a new trigger mode) makes frames settle by the wrong rule with no failure until a later `getResult()` consistency check.
- **Importance:** 3 — drift risk between two copies of one rule; moderate, easily fixed.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` call `self._task._preciseTimingApplies()` instead of its inline `triggerMode == "Normal" and not triggerProtocol` check, so one predicate decides both settlement and the times.

### F3. Two completion flags for one fact, and a "return a different object" fallback that contradicts the change's own contract

- **Where:** acq4/devices/Camera/Camera.py:629–630, 765–791 (`getResult`), 799–805 (`partialResult`)
- **Scope:** in-diff
- **Problem:** `CameraTask._resultComplete` mirrors `CameraTaskResult.isComplete()` and has to be set under `_partialLock` in lockstep with `_finish()`; every reader has to check it twice (before and after taking the lock in `partialResult`). Separately, when the final frames do not extend the partial frames, `getResult()` logs a warning and returns a brand-new object. The stated intent is that the partial result is the final result and that a mismatch raises ("loud failures"); the DAQ side raises, the camera side degrades quietly, so a consumer holding the partial object ends up with a stale object that is never completed. The `_isPrefixOf` check (identity comparison across all frames on every `getResult()`) exists only to support this fallback.
- **Importance:** 3 — inconsistent failure policy within one feature; the flag duplication is minor.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Drop `_resultComplete` and test `self.resultObj is not None and self.resultObj.isComplete()`.
  - **F3.2** Make the non-prefix case raise like the DAQ path (the peeked frames are the same objects as the final list, so it should be unreachable), and delete the fallback branch.
  - **F3.3** Keep the fallback but record it in `info()` or the task's `partialResultErrors` so it is not only a log line.

### F4. Fixed-count acquisitions are special-cased by `getattr` on the future instead of a shared interface

- **Where:** acq4/devices/Camera/Camera.py:808–811 (`partialResult`), 821–822 (`settleSpecs`), 730–731 (existing split between `asynch(driverSupportedFixedFrameAcquisition)` and `acquireFrames`)
- **Scope:** in-diff, works around outside-diff structure
- **Problem:** The existing code has two future types for the two acquisition modes, only one of which has `peekAtResult()`. The change handles that with `getattr(self._future, "peekAtResult", None)` plus a comment, and separately sets `'frames'` to `SettleSpec(math.inf, ...)` when `fixedFrameCount is not None`. The same fact ("fixed count means no frames until the end") is encoded twice by different mechanisms (attribute probing and a config check) and the test fake `FakeFixedFuture` has to imitate the absence of a method.
- **Importance:** 2 — works and is commented; mild duplication and duck-typing around a structural gap.
- **Action:** log_friction
- **Solutions:**
  - **F4.1** Give the fixed-count future a `peekAtResult()` returning `[]` and drop the `getattr`, leaving `settleSpecs` as the one place that names the fixed-count case.

### F5. Settled frames are re-copied and re-verified on every partial

- **Where:** acq4/devices/Camera/Camera.py:810–813 (`arrived = peek()`, `arrived[:n]`), 945–954 (`_updatePartial`), 957–960 (`_isPrefixOf`)
- **Scope:** in-diff
- **Problem:** Each partial copies the whole arrived list (`peekAtResult` returns `self._frames[:]`), slices it again, and replaces `_frames` with the new list; `_updatePartial` then clears all caches, so a consumer calling `asArray()`/`asMetaArray()` mid-run re-concatenates every settled frame. At the stated 50 ms interval over a long acquisition this is quadratic in frame count, and the design here does not append in place the way the DAQ result is "filled in place". The simpler shape is to extend `_frames` with only the newly settled frames.
- **Importance:** 2 — a cost that only matters with long, high-rate acquisitions; the object identity and settled-count contract are fine.
- **Action:** log_friction
- **Solutions:**
  - **F5.1** Append `arrived[len(self._frames):n]` to the existing list in `_updatePartial` instead of replacing it, and keep the cache clearing only when frames were added.

### F6. Minor duplication in `CameraTaskResult` construction

- **Where:** acq4/devices/Camera/Camera.py:915–929, 931–935
- **Scope:** in-diff
- **Problem:** `__init__` sets `_marr`, `_arr`, `_frameTimes`, `_frameTimesPrecise` and the new `_clearCaches()` resets the same four attributes; the two lists must be kept in sync by hand.
- **Importance:** 1 — trivial.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Call `self._clearCaches()` from `__init__`.
