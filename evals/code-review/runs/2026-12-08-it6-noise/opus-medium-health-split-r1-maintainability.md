# Maintainability review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

### F1. `_ExposureEdges` docstring says it uses `frameTimes()`'s edge rule, but the off-edge rule is different

- **Where:** acq4/devices/Camera/Camera.py:865–871, 895; compare 1048
- **Scope:** in-diff
- **Problem:** The class docstring says it "Uses CameraTaskResult.frameTimes()' edge rule", and describes an off-edge as a sample that is lower than the previous one by more than 0.5. That matches line 895 (`exd < -0.5`). But `frameTimes()` at line 1048 finds off-edges with `exd < 0.5`, which also matches every flat sample. So the two rules are not the same. Someone debugging frame settlement will believe what the docstring says: that partial settlement and the final frame times use one edge definition, and changing one means changing the other. They will either "fix" the wrong copy or miss that `frameTimes()`'s off-times (used only for the dead `txLen`/`expLen` values) disagree. The comment states an equivalence that nothing checks, and the code shows it is false.
- **Importance:** 3. The comment is plainly false about the exact detail it exists to pin down. Settlement only counts off-edges through `completePulses`, so the behaviour cost is small. The cost is the next reader trusting a wrong claim.
- **Action:** fix
- **Solutions:**
  - **F1.1** Change the docstring to say it matches `frameTimes()`'s on-edge rule only, and to give its own off-edge rule (a real falling edge).
  - **F1.2** Move the edge detection into one helper that both `_ExposureEdges` and `frameTimes()` call, so only one rule exists. Also drop `frameTimes()`'s unused `txLen`/`expLen`/`offTimes`.

### F2. `getResult()` silently breaks its own docstring when final frames diverge from the partial

- **Where:** acq4/devices/Camera/Camera.py:764–785 (docstring at 765, fallback at 776–781)
- **Scope:** in-diff
- **Problem:** The docstring promises "the object partialResult() returned, if any". The stated intent says that when settled data disagrees with the final data, getResult() logs and raises instead of returning a different object. On a prefix mismatch, the camera path only logs a warning and returns a new `CameraTaskResult`. Every consumer still holding the partial object (docks, analysis modules, `addPartialResultHandler` callers) keeps an object whose `isComplete()` stays False forever and whose frames are stale. Nothing on that object records why. Someone looking into a dock that "never finished" will trust the docstring and the PR's contract and look elsewhere. The only clue is one warning line in the device logger.
- **Importance:** 3. A documented contract is broken by a quiet fallback, and the failure surfaces far from its cause.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Raise as the DAQ path does, so the camera matches the stated "loud failures" contract.
  - **F2.2** If returning a new object is intended, say so in the `getResult()` docstring. Also mark the abandoned partial (for example, set a flag or complete it with an error) so its holders can tell.

### F3. The "does precise timing apply" rule now exists in two places that must stay in sync

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 1057–1072 (`frameTimes` branch), 821 vs 810
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies()` restates `frameTimes()`'s condition: a trigger mode other than "Normal", or `triggerProtocol`, plus an exposure channel. It uses different sources. It checks `self.bufferedChannels`, while `frameTimes()` checks `daqResult.hasColumn("Channel", "exposure")`, and `frameTimes()` also needs `len(onTimes) > 0`. The docstring ties the two together, but nothing enforces it. Someone editing `frameTimes()`'s branch, for example to handle "Normal" mode as the `pass` branch suggests, would have no reason to look at the settlement code, and partial frames would then be settled on the wrong basis. There is a similar split for fixed-count acquisitions: `settleSpecs()` keys on `self.fixedFrameCount`, but `partialResult()` keys on whether the future has a `peekAtResult` attribute. These are two signals for one fact.
- **Importance:** 3. Duplicated decision logic, with nothing that fails if the copies drift apart.
- **Action:** fix
- **Solutions:**
  - **F3.1** Have `frameTimes()` call `_preciseTimingApplies()` (or a shared predicate on the command) for its branch decision.
  - **F3.2** In `partialResult()`, decide from `self.fixedFrameCount is not None` as `settleSpecs()` does, instead of `getattr(self._future, "peekAtResult", None)`.

### F4. Partial updates are dropped silently when locks are contended

- **Where:** acq4/devices/Camera/Camera.py:802–803, 933–936
- **Scope:** in-diff
- **Problem:** `partialResult()` returns the old object without updating it when `_partialLock` is busy. `_updatePartial()` does nothing if anyone holds `result.lock`, and that includes a consumer calling `asMetaArray()` or `frameTimes()` on the published object. Both are by design, and `_updatePartial` mentions it in its docstring. But nothing records a skipped update, so a camera dock that lags while a consumer works on the result shows no trace. A reader would assume each DAQ chunk advances `settlement()['frames']`.
- **Importance:** 2. It is intentional and self-correcting on the next chunk, but a one-line note in `partialResult()`'s docstring (or a debug counter) would save a debugging session.
- **Action:** fix
- **Solutions:**
  - **F4.1** Say in `partialResult()`'s docstring that a call made while the result is locked returns it unchanged, and that the next chunk catches up.

### F5. `_clearCaches()` duplicates the cache initialisation in `__init__`

- **Where:** acq4/devices/Camera/Camera.py:913–931
- **Scope:** in-diff
- **Problem:** `__init__` sets `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` by hand, and `_clearCaches()` resets the same four. Someone adding a cached field may update one and miss the other, and stale caches would then survive `_updatePartial`/`_finish`.
- **Importance:** 2. Trivial to fix and prevents a drift bug.
- **Action:** fix
- **Solutions:**
  - **F5.1** Call `self._clearCaches()` from `__init__` instead of the four assignments.
