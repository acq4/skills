# Duplication review: acq4/devices/Camera/Camera.py (175c16bf..8fe76c61)

Lens: duplication. Line numbers refer to the head commit (8fe76c61).

### F1. CameraTask has its own copy of ResultAccumulator's partial→final lifecycle, and the copy already handles failures differently

- **Where:** acq4/devices/Camera/Camera.py:630–631, 764–790, 793–816, 949–961; compare acq4/devices/DAQGeneric/resultAccumulator.py `partialResult` / `getResult` / `_finish` / `_fail`
- **Scope:** in-diff
- **Problem:** The rule "the partial object is the final object; finish it exactly once, under a lock; fail loudly if it can't be finished" is written twice. ResultAccumulator does it with `_complete`/`_final`, `_lock`, `_finishLock`, a 2 s bounded wait (`_FINISH_LOCK_TIMEOUT`) and `_fail()` (logs an error, raises `RuntimeError`). CameraTask does it again with `_resultComplete`, `_partialLock`, the same double-checked early return in `partialResult()` (799, 804), `CameraTaskResult._isPrefixOf` and `_finish`. The two copies already disagree:
  - On a mismatch, the camera logs a **warning** and returns a **new** `CameraTaskResult` (777–781). The stated intent says the opposite: "If settled values, layout or dtype disagree with the final data … `getResult()` logs and raises instead of returning a different object." The DAQ copy follows the intent; the camera copy doesn't. When it happens, the dock or analysis module that kept the partial object holds one whose `isComplete()` never becomes True and whose frames are not the stored ones, and the only sign is a warning in the log. AGENTS.md also says not to turn a failure into a plausible-looking result.
  - Wait limits differ too. ResultAccumulator gives up after 2 s ("a chunk listener holds the result too long"). `CameraTaskResult._finish` uses `with self.lock` (956) with no limit, and consumers on the GUI thread hold that same recursive lock in `asMetaArray()`/`frameTimes()`.
  
  Any later change to the finish rule (a new consistency check, a different timeout, new metadata) has to be made in both places, and nothing makes sure it is.
- **Importance:** 4 — the copies have already drifted, and the camera copy breaks the "loud failures, same object" contract in the stated intent.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the lifecycle into one shared helper that ResultAccumulator and CameraTask both use: complete-once, a finish lock with a bounded wait, and `_fail()`. Each side supplies only "build or extend", "check it is consistent with the final data" and "finish". This removes the second copy, so the rules can't drift again.
  - **F1.2** At minimum, make the camera's mismatch path follow the DAQ rule: log an error and raise `RuntimeError` instead of building a new object, and put a time limit on the wait in `_finish`. This fixes today's drift but leaves two copies to keep in step.
  - **F1.3** Change the stated contract to say cameras may return a different object on mismatch. This is worse than F1.1 or F1.2: consumers that hold the partial object would silently end up with a result that never completes, which is the failure the contract exists to prevent.

### F2. Frame-timing rules from `frameTimes()` are copied into CameraTask (`_preciseTimingApplies`, `_ExposureEdges`), and the copies are kept in step only by docstrings

- **Where:** acq4/devices/Camera/Camera.py:831–837, 839–850, 865–903 (copies); 1035–1077 (`_computeFrameTimes`, original)
- **Scope:** in-diff
- **Problem:** Two facts about frame timing now each live in two places:
  1. *When frame times come from the exposure channel.* `_preciseTimingApplies` (834–836: `triggerMode != "Normal" or triggerProtocol`, plus an exposure channel) restates, as its negation, the branch at 1057–1066 (`triggerMode == "Normal" and not triggerProtocol` → `pass`, otherwise exposure times). Its docstring says it must match `frameTimes()`.
  2. *What counts as an exposure on-edge.* `_ExposureEdges.update` reimplements the int32 cast, the `> 0.5` rising-difference test, the `+1` index offset and the "with `triggerProtocol`, sample 0 above 0.5 counts as an edge" rule from 1037–1046. The docstring says it "uses `CameraTaskResult.frameTimes()`' edge rule", but that is already untrue for off-edges: `frameTimes` uses `exd < 0.5` (1048), and `_ExposureEdges` uses `exd < -0.5` (895). It is harmless today only because `frameTimes`' `offTimes` feed only `txLen`/`expLen`, which nothing uses.
  
  `_settledFrameCount` uses these copies to decide which frames are published as settled. `frameTimes()` then gives those frames their times. If someone edits `frameTimes()` (for example, fills in the Normal-mode guess its comment at 1060–1063 describes, or changes the edge threshold), frames published as settled would get different times in the final result. That breaks "settled means final", and nothing catches it: the camera's only check (`_isPrefixOf`) compares frame identity, not times. The `triggerProtocol`/`triggerMode` defaults are also read again at 834–835 and 847, on top of the existing reads at 652, 670, 690, 1045 and 1058–1059.
- **Importance:** 3 — a hand-synchronised copy of the rule behind settled-frame correctness, already wrong in its stated off-edge rule; it doesn't cause wrong output today.
- **Action:** fix
- **Solutions:**
  - **F2.1** Keep each rule in one place. `_computeFrameTimes` gets its on-edges from `_ExposureEdges` (or from a shared `_exposureOnEdges(ex, startsHigh)` that both call), and the precise-timing condition becomes one predicate on the task that both `_settledFrameCount`/`settleSpecs` and `_computeFrameTimes` call. With this, the docstrings no longer need to promise agreement.
  - **F2.2** If the copies stay, fix the `_ExposureEdges` docstring (off-edges don't follow `frameTimes`' rule) and add a test that compares the times of frames published as settled with the final times across trigger modes. This is weaker than F2.1: it catches drift after it happens, and only for the cases the test covers.

### F3. The task's `_resultComplete` flag duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804; `CameraTaskResult._setComplete` at 925, 961
- **Scope:** in-diff
- **Problem:** "Is the result final?" is stored twice: as `CameraTask._resultComplete`, and as the result's `SettlementMixin._complete` (set by `_finish` or by the `complete=True` constructor). `getResult()` sets them on two separate lines, and `partialResult()` reads only the task's flag. If a later edit completes the result on another path, or resets one flag but not the other (for example, when a task is reconfigured), `partialResult()` will either keep writing into a completed result or never return the completed one.
- **Importance:** 2 — a duplicated status flag; it is consistent today and easy to remove.
- **Action:** fix
- **Solutions:**
  - **F3.1** Drop `_resultComplete` and test `self.resultObj is not None and self.resultObj.isComplete()`. With F1.1, the shared lifecycle helper owns this state instead.

### F4. CameraTaskResult's "set frames" steps are written out three times, keeping the settled count beside `len(self._frames)` by hand

- **Where:** acq4/devices/Camera/Camera.py:913–925 (`__init__`), 927–931 (`_clearCaches`), 933–947 (`_updatePartial`), 954–961 (`_finish`)
- **Scope:** in-diff
- **Problem:** `__init__` sets the four cache fields (918–921) that `_clearCaches` resets (928–931); a cache added to one and not the other would be stale after a partial update. `settlement()['frames']` is a second copy of `len(self._frames)`, and each mutation site has to remember to call `_setSettled("frames", len(...))` (924, 945, 960). `info()['validFrames']` derives the same number a third way (976). Every one of these must change together whenever frames are replaced.
- **Importance:** 2 — small, local repetition with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Have `__init__` call `_clearCaches()`, and route all three sites through one `_setFrames(frames, daqResult)` that assigns, clears the caches and sets the settled count.

### F5. "Fixed-count acquisitions have no frames until the end" is encoded twice, once as a duck-typed `getattr`

- **Where:** acq4/devices/Camera/Camera.py:809–811 (`partialResult`), 821–822 (`settleSpecs`)
- **Scope:** in-diff
- **Problem:** `settleSpecs()` reports infinite delay for frames by checking `self.fixedFrameCount`. `partialResult()` reaches the same behaviour by checking whether `self._future` has a `peekAtResult` method, and explains in a comment that this is the fixed-count case. If the fixed-count future gains `peekAtResult`, or the free-running future changes type, the "won't update" report and the actual partials will disagree.
- **Importance:** 2 — two encodings of one rule; easy to collapse.
- **Action:** fix
- **Solutions:**
  - **F5.1** In `partialResult()`, branch on `self.fixedFrameCount is not None` (the same test `settleSpecs` and `start()` use) and call `self._future.peekAtResult()` directly otherwise.
