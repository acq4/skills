# Duplication review: acq4/devices/Camera/Camera.py

Range: `mini-rig` 175c16bf..`claude/partial-task-results` 8fe76c61. Lens: duplication. Line numbers are at head.

### F1. `_ExposureEdges` is a second copy of `frameTimes()`' exposure-edge rule, and the two already disagree

- **Where:** acq4/devices/Camera/Camera.py:865–903 (`_ExposureEdges`), 1036–1049 (`_computeFrameTimes` edge extraction), 847 (`startsHigh` taken from `triggerProtocol`)
- **Scope:** in-diff
- **Problem:** The number of frames that count as settled comes from `_ExposureEdges`, a separate incremental version of the edge detection in `_computeFrameTimes`. Its docstring says it "Uses CameraTaskResult.frameTimes()' edge rule", but that rule now lives in two places that must agree with nothing to check them. They already differ. `_computeFrameTimes` finds off-edges with `exd < 0.5` (line 1048), which matches every sample that is not rising. `_ExposureEdges` uses `exd < -0.5` (line 895), and its docstring says that is the shared rule. Nothing breaks today, because `frameTimes()` uses `offTimes` only for `txLen`/`expLen`, which are never used. The on-edge rule (`> 0.5`, `+1` offset, sample 0 prepended under `triggerProtocol`) is copied by hand, though. Suppose someone fixes the off-edge typo in `frameTimes()`, changes its threshold, or changes how it handles the first pulse. Partial frames would then be marked settled under one rule while their times are computed under another. That breaks the PR's "settled means final" promise for cameras without any error. Camera partials have only been tested on a mock and in unit tests.
- **Importance:** 3: copied rule on the settlement path that has already drifted. For now the drift is harmless and covered by unit tests.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move on-edge/off-edge detection into one helper (e.g. a module-level `_exposureEdges(ex, startsHigh)` that returns on/off indices). Call it from both `_computeFrameTimes` and `_ExposureEdges.update`, so there is a single threshold and first-sample rule.
  - **F1.2** At least make the docstring true. Either say outright that the off-edge rule here is deliberately `< -0.5` while `frameTimes()` uses `< 0.5`, or fix the `frameTimes()` off-edge threshold in a separate commit. Then add a test that compares `_ExposureEdges.completePulses()` against `frameTimes()`' `onTimes` on the same trace.

### F2. "Is frame timing precise?" is decided in two places that must agree: `_preciseTimingApplies` and `_computeFrameTimes`

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 1056–1062 (`_computeFrameTimes` trigger-mode branch), 818–829 (`settleSpecs`), 839–850 (`_settledFrameCount`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` restates, positively (`triggerMode != "Normal" or triggerProtocol` and `"exposure" in bufferedChannels`), the condition that `_computeFrameTimes` tests the other way round (`triggerMode == "Normal" and not triggerProtocol` → `pass`; exposure taken from `daqResult.hasColumn("Channel", "exposure")`). The two copies even test for the exposure channel differently: the buffered-channel list in one, the result's column list in the other. They agree today only because result columns are built from `bufferedChannels`. The `pass` branch in `_computeFrameTimes` names a planned change ("Can we make a good guess about frame times even without having triggered the first frame?"). If that change, or any edit to the trigger condition, lands only in `_computeFrameTimes`, then `settleSpecs()` and `_settledFrameCount()` will report frames as settled at camera timestamps (delay 0). Those frames' times would later be rewritten from the exposure trace, which breaks the settled-means-final rule. The `"Normal"` default and the `"exposure"` literal are also repeated at each site.
- **Importance:** 3: two copies of the rule behind a correctness promise, linked only by a docstring.
- **Action:** fix
- **Solutions:**
  - **F2.1** Make `_computeFrameTimes` branch on the same predicate: give `CameraTaskResult` access to `self._task._preciseTimingApplies()`, or move the trigger half into one shared helper used by both. Then the decision about whether exposure timing applies is written once.

### F3. The camera's settled-vs-final mismatch policy contradicts the DAQ one: it warns and returns a new object instead of failing loudly

- **Where:** acq4/devices/Camera/Camera.py:774–785 (`getResult`, `_isPrefixOf` fallback), 949–952 (`_isPrefixOf`); compare acq4/devices/DAQGeneric/resultAccumulator.py:158–175 (`getResult` / `_fail`)
- **Scope:** in-diff
- **Problem:** The stated intent puts this rule in one place: "If settled values, layout or dtype disagree with the final data ... `getResult()` logs and raises instead of returning a different object." `ResultAccumulator` follows it through `_fail` (`logger.error` plus `RuntimeError`). The camera writes its own version of the rule and does the opposite: it logs a warning and returns a *new* `CameraTaskResult`. Any consumer that kept the partial object (a dock, an analysis module, a programmatic handler) then holds frames that differ from the final result, and is never told. So two device types follow different rules for the same contract. A reader who knows the DAQ behaviour, or who reads the PR description, will assume the camera does the same.
- **Importance:** 3: the same contract is implemented twice with opposite outcomes, and the camera copy hides the exact failure the contract exists to expose.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Bring the camera in line with the shared policy: log an error and raise, as `ResultAccumulator._fail` does. Ideally both should call one shared helper (e.g. on `SettlementMixin` or in `acq4.util.partial_results`).
  - **F3.2** If returning a fresh object is intended for cameras, say so in the PR description and in a comment at this site, so the two policies are documented as different on purpose.

### F4. Fixed-frame-count handling is keyed on `fixedFrameCount` in `settleSpecs()` but on duck-typing the future in `partialResult()`

- **Where:** acq4/devices/Camera/Camera.py:820–821 (`settleSpecs`, `fixedFrameCount is not None` → `math.inf`), 809–811 (`partialResult`, `getattr(self._future, "peekAtResult", None)`), 1368 (`FrameAcquisitionFuture.peekAtResult`)
- **Scope:** in-diff
- **Problem:** "Fixed-count acquisitions deliver no frames until the end" is encoded twice, in two different ways. `settleSpecs()` checks `self.fixedFrameCount`. `partialResult()` returns no frames only because the `asynch(...)` future created in `start()` happens to have no `peekAtResult` method. If that future type gains `peekAtResult` (e.g. the driver path returns a `FrameAcquisitionFuture`, or the generic future grows one), `partialResult()` starts publishing frames while `settleSpecs()` still tells the TaskRunner `!` report that frames won't update. The opposite drift is also possible.
- **Importance:** 2: low-probability drift with an easy, obvious fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** In `partialResult()`, use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`, so both methods branch on the same fact.

### F5. `_resultComplete` stores the same fact as `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804 (`_resultComplete`); 919–923, 954–961 (`CameraTaskResult._setComplete` via `SettlementMixin`)
- **Scope:** in-diff
- **Problem:** The task keeps a `_resultComplete` flag next to the result object's own `isComplete()`. Today both are set together in one place in `getResult()`, under `_partialLock`, so they agree. Still, any new path that completes or replaces `resultObj` (e.g. a reset for task re-use, or a F3.1-style change) has to update both by hand. If they drift, `partialResult()` either keeps writing into a completed result or returns a stale object.
- **Importance:** 2: redundant state, currently kept in step at a single site.
- **Action:** fix
- **Solutions:**
  - **F5.1** Drop `_resultComplete` and test `self.resultObj is not None and self.resultObj.isComplete()` (a small `_isComplete()` helper keeps the three call sites short).

### F6. `_clearCaches()` repeats the cache-field initialisation in `__init__`

- **Where:** acq4/devices/Camera/Camera.py:918–921 (`__init__`), 927–931 (`_clearCaches`)
- **Scope:** in-diff
- **Problem:** `__init__` and `_clearCaches()` reset the same four cache fields (`_marr`, `_arr`, `_frameTimes`, `_frameTimesPrecise`) as separate copies. If a cache is added later and only one list is updated, either the new attribute is missing at construction, or partial updates and `_finish` serve a stale cached value for the earlier frame set.
- **Importance:** 2: small copy, trivial fix.
- **Action:** fix
- **Solutions:**
  - **F6.1** Replace the four assignments in `__init__` with `self._clearCaches()`.
