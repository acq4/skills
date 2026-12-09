# Duplication review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: duplication. Line numbers refer to the head commit.

### F1. `_ExposureEdges` copies the exposure edge rule from `frameTimes()`, and its docstring already describes it wrongly

- **Where:** acq4/devices/Camera/Camera.py:865–903 (`_ExposureEdges`), 1037–1049 (`CameraTaskResult._computeFrameTimes` edge extraction)
- **Scope:** in-diff
- **Problem:** The partial path decides which frames count as settled by running its own incremental edge detector. It repeats three rules from `_computeFrameTimes`: the int32 cast, the on-edge test `exd > 0.5` with its +1 offset, and the "missed first edge" rule (`triggerProtocol and ex[0] > 0.5`). The whole camera claim that "settled means final" depends on these two copies agreeing. If `frameTimes()` gets a new threshold, debounce or first-edge rule and `_ExposureEdges` does not, frames are published as settled while their times still change at `getResult()`, or they are held back for no reason. The copies have already drifted: the docstring says `_ExposureEdges` "uses CameraTaskResult.frameTimes()' edge rule", with an off-edge being a fall of more than 0.5. But `frameTimes()` uses `exd < 0.5` (line 1048), which matches every sample that is not a rising edge. The off-edge rule in `_ExposureEdges` is its own invention, and the comment that says the two are in step is not true.
- **Importance:** 4: the partial result's main promise (settled frame times are final) depends on two hand-synced copies of a numeric rule, and the comment that claims they match is already false.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the edge rule into one module-level helper, e.g. `_exposureOnEdges(ex, prev, startsHigh)`, which returns on-edge sample indices for a block given the previous sample. Call it from both `_computeFrameTimes` and `_ExposureEdges.update`, so the threshold and first-sample rule exist once.
  - **F1.2** At minimum, fix the `_ExposureEdges` docstring so it states which rules it shares with `frameTimes()` (on-edge, first sample) and which it defines itself (off-edge). Add a test that runs both over the same trace and checks that their on-edge indices are equal.

### F2. `_preciseTimingApplies()` restates when `frameTimes()` uses the exposure channel, using different checks

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 1028–1031 and 1057–1065 (`_computeFrameTimes`), 843 (`_settledFrameCount`)
- **Scope:** in-diff
- **Problem:** Its docstring says it is "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel", but it rebuilds that decision on its own terms. It checks `triggerMode != "Normal" or triggerProtocol`, and tests `"exposure" in self.bufferedChannels`. `frameTimes()` tests `daqResult.hasColumn("Channel", "exposure")`, takes the inverted trigger test (`== "Normal" and not triggerProtocol` → keep camera times), and also needs `len(onTimes) > 0`. `settleSpecs()` builds the `'frames'` SettleSpec and the TaskRunner `!` report from this predicate, and `_settledFrameCount` uses it to choose between "all arrived frames" and "frames with complete pulses". If the two disagree (say the exposure column exists but is not buffered, or someone changes the trigger condition in `frameTimes()` only), camera-timestamp frames get published as settled and are then retimed from exposure pulses at the end. Or the report claims frames wait on the exposure channel when they do not. Separately, `self.camCmd.get("triggerProtocol", False)` and `camCmd["params"].get("triggerMode", "Normal")` are now spelled out six times in the file, two of them added by this change.
- **Importance:** 3: a second copy of a rule that must match `frameTimes()` exactly, already written with different checks. A reviewer should notice it, though today's configs probably satisfy both.
- **Action:** fix
- **Solutions:**
  - **F2.1** Give `CameraTask` one `_triggered` property (trigger mode or trigger protocol). Have `_computeFrameTimes` call `self._task._preciseTimingApplies()` (or `_triggered` plus the same exposure-presence test) instead of re-deriving the condition, so both paths branch on the same expression.

### F3. Camera `getResult()` handles a partial/final mismatch by its own rule, which contradicts the shared "fail loudly" contract

- **Where:** acq4/devices/Camera/Camera.py:775–785; acq4/devices/DAQGeneric/resultAccumulator.py:158–207 (`getResult`/`_finish`/`_fail`)
- **Scope:** in-diff
- **Problem:** "The partial result is the final result, or getResult() logs and raises" is written twice: once in `ResultAccumulator._finish` for DAQ channels, once in `CameraTask.getResult` for frames. The two copies already disagree. When the final frames do not extend the published ones, the camera logs a *warning* and returns a *new* `CameraTaskResult`. Consumers holding the partial object are left with a stale, never-completed result. This is exactly the case the stated intent says raises ("logs and raises instead of returning a different object"). Because each device task writes its own copy of the rule, every future device task that publishes partials will have to re-derive it, and they will keep drifting.
- **Importance:** 3: two hand-written copies of one cross-device contract that already differ. Which behaviour is correct is a design decision for the author.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Make the camera follow the accumulator: on `not result._isPrefixOf(frames)`, log an error and raise, as `ResultAccumulator._fail` does.
  - **F3.2** If returning a new object is intended for cameras, say so in the PR's "Loud failures" contract and in the `getResult` docstring, so the two rules are knowingly different rather than accidentally so.

### F4. Three hand-synced updates keep `settlement()['frames']` in step with `len(self._frames)`, and `_updatePartial`/`_finish` repeat the same update

- **Where:** acq4/devices/Camera/Camera.py:922–925 (`__init__`), 933–947 (`_updatePartial`), 954–961 (`_finish`)
- **Scope:** in-diff
- **Problem:** The settled frame count is always `len(self._frames)`, but it is stored a second time in the mixin's `_settled` dict. Every write to `_frames` must be followed by `_clearCaches()` and `_setSettled("frames", len(...))`, and that three-step sequence is written separately in `__init__`, `_updatePartial` and `_finish`. A later path that assigns `_frames` (or `_daqResult`) without repeating all three steps leaves stale `_arr`/`_frameTimes` caches or a `settlement()` that disagrees with `frames()` and `info()['validFrames']`.
- **Importance:** 2: small, local, and easy to consolidate.
- **Action:** fix
- **Solutions:**
  - **F4.1** Add one `_setFrames(frames, daqResult)` helper that assigns both, clears the caches and sets the settled count. Call it from `__init__` (when complete), `_updatePartial` and `_finish`.

### F5. `_clearCaches()` duplicates the cache-field initialisation in `__init__`

- **Where:** acq4/devices/Camera/Camera.py:918–921, 927–931
- **Scope:** in-diff
- **Problem:** `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` are reset in both `__init__` and `_clearCaches()`. A cache added to one list and not the other would either fail with AttributeError on first access or survive a partial update with stale data.
- **Importance:** 2: an easy, obvious fix.
- **Action:** fix
- **Solutions:**
  - **F5.1** Replace the four assignments in `__init__` with `self._clearCaches()`.

### F6. Whether fixed-count acquisitions produce partial frames is decided by two different tests

- **Where:** acq4/devices/Camera/Camera.py:809–811 (`partialResult`), 821–822 (`settleSpecs`)
- **Scope:** in-diff
- **Problem:** `settleSpecs()` reports frames as never settling when `self.fixedFrameCount is not None`. `partialResult()` decides the same thing by duck typing, `getattr(self._future, "peekAtResult", None)`, so it relies on the fixed-count path happening to use an `asynch(...)` future with no `peekAtResult`. `acquireFrames(n=...)` returns a `FrameAcquisitionFuture`, which does have `peekAtResult`. If the fixed-count path ever switches to it, `partialResult()` starts publishing frames that `settleSpecs()` (and the TaskRunner `!` report) still says arrive only at the end.
- **Importance:** 2: latent drift, with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F6.1** Branch on `self.fixedFrameCount is not None` in `partialResult()`, as `settleSpecs()` and the rest of `CameraTask` do, and call `self._future.peekAtResult()` directly otherwise.

### F7. `CameraTask._resultComplete` duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** The task keeps its own completion flag next to the result object's `SettlementMixin` completion flag. Today `getResult()` sets both together under `_partialLock`, but they are two facts that must be kept in step by hand. If a result is ever completed without setting the task flag, or the flag is set while `resultObj` is replaced, `partialResult()` and `getResult()` disagree about whether the task is finished.
- **Importance:** 2: no drift today, but a single source of truth costs nothing.
- **Action:** fix
- **Solutions:**
  - **F7.1** Replace `_resultComplete` with a small property: `self.resultObj is not None and self.resultObj.isComplete()`.
