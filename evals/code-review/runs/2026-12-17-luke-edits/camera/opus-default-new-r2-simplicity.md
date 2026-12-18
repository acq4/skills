# Simplicity review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: simplicity. Line numbers are from the head commit.

### F1. getResult() has a fallback for "final frames do not extend the partial" that cannot happen and goes against the stated loud-failure rule

- **Where:** acq4/devices/Camera/Camera.py:775–785 (getResult), 949–952 (`_isPrefixOf`); pinned by acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** Partial frames are always `peekAtResult()[:n]`, a copy of a prefix of `FrameAcquisitionFuture._frames`. That list only grows by `append` (in `_monitorAcquisition` and `_resolveOnStop`), and `wait()` returns that same list. In the fixed-count case partial frames are always `[]`. So the final frames always extend the partial frames, and the branch that logs a warning and builds a second `CameraTaskResult` runs only when a test overwrites `future._frames`. Because of it, a reader has to keep in mind that `getResult()` may return an object other than the one partials published. That is the opposite of the stated intent ("`getResult()` logs and raises instead of returning a different object"), and `ResultAccumulator` does raise in this situation (`_fail`). It also costs an O(n) identity walk over all frames (`_isPrefixOf`), and a test that pins this behaviour.
- **Importance:** 3: an unreachable recovery path that contradicts the PR's own contract and makes the "the partial is the final object" guarantee hard to follow.
- **Action:** fix
- **Solutions:**
  - **F1.1** Delete `_isPrefixOf` and the branch. Under `_partialLock`, build a new result only when `self.resultObj is None`, otherwise call `result._finish(frames, daqResult)`. Delete `test_final_frames_that_do_not_extend_the_partial_give_a_new_object`. The reader then has one invariant: the published object is the returned object.
  - **F1.2** If a check is wanted as a tripwire, raise (log the error, then raise `RuntimeError`, as `ResultAccumulator._fail` does) instead of returning a new object. This is worse than F1.1 because it keeps a check for a state the future's append-only list rules out. It does at least match the stated contract.

### F2. `_ExposureEdges` tracks more state than the settled-frame count needs, and claims to mirror a rule that `frameTimes()` doesn't follow

- **Where:** acq4/devices/Camera/Camera.py:865–903 (`_ExposureEdges`), 839–850 (`_settledFrameCount`), 1036–1055 (`frameTimes` edge rule)
- **Scope:** in-diff
- **Problem:** `frameTimes()` gives frame *i* a final time exactly when an on-edge *i* exists: `times[:len(onTimes)] = onTimes`. Off-edges only feed `txLen`/`expLen`, which are computed and never used. Counting the on-edges in the settled prefix is therefore enough to know how many frames have final times. `_ExposureEdges` does more than that. It keeps a growing list of every on-edge index, the index of the last off-edge, a `bisect` to count on-edges that come before it, a first-chunk branch with its own `base` offset, a `np.concatenate` to carry the previous sample, and the row index from construction. The class docstring says it "uses CameraTaskResult.frameTimes()' edge rule … an off-edge, less by more than 0.5". But `frameTimes` uses `exd < 0.5` for off-edges (line 1048), so the two copies already disagree, and a reader has to work out which one is authoritative. `_settledFrameCount` adds a lazily created helper object and a row lookup on top.
- **Importance:** 3: about 40 lines and five pieces of carried state where a counter and the previous sample would do. The duplicated edge rule has already drifted.
- **Action:** fix
- **Solutions:**
  - **F2.1** Count on-edges incrementally with three values: samples scanned, last sample, and on-edge count. Seeding the previous sample with `0` when `triggerProtocol` is set, or with `ex[0]` otherwise, makes the first-chunk case behave like every other chunk. Each update becomes `ex = row[scanned:nSettled].astype(np.int32); nOn += np.count_nonzero(np.diff(ex, prepend=last) > 0.5)`, and settled frames are `min(nArrived, nOn)`. This removes the list, the `bisect`, `_lastOff`, `base`, the concatenate, and the stored row index; pass `daqResult["Channel":"exposure"]` in, as `frameTimes` does. If the off-edge requirement is meant to cover something not visible here, state it in the docstring rather than claim the code mirrors `frameTimes`.
  - **F2.2** Keep pulse completion but drop the first-chunk branch with `np.diff(ex, prepend=seed)` and replace the on-edge list plus `bisect` with two counters (on-edges seen; on-edges before the last off-edge). Fix the docstring so it no longer claims to mirror `frameTimes`' off-edge rule. This is worse than F2.1 because it keeps state that `frameTimes` never uses.

### F3. Fixed-count acquisitions are detected by probing the future for `peekAtResult`

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` stands in for "this is a fixed-count acquisition". To check that, a reader has to know that `start()` replaces `_future` with an `asynch(driverSupportedFixedFrameAcquisition)` task that lacks the method. `settleSpecs()` and `configure()`/`start()` already branch on `self.fixedFrameCount is not None`, so the same distinction is written two ways.
- **Importance:** 2: easy, obvious fix that removes the duck-typing.
- **Action:** fix
- **Solutions:**
  - **F3.1** Write `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`. Then drop `FakeFixedFuture`'s reliance on lacking the attribute, or keep it; it still works.

### F4. `_resultComplete` stores what `resultObj.isComplete()` already says, and is checked twice

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799–805
- **Scope:** in-diff
- **Problem:** `CameraTaskResult` already carries completion through `SettlementMixin` (`_setComplete` / `isComplete`), and `_resultComplete` is set in the same block that completes `resultObj`. The task-level flag is a second copy for the reader to keep in step. `partialResult()` also checks it before and after a *non-blocking* `acquire`. The early check saves nothing, because a failed `acquire(blocking=False)` already returns at once.
- **Importance:** 2: small, but it is one more piece of state that must agree with another.
- **Action:** fix
- **Solutions:**
  - **F4.1** Replace the flag with a derived check, for example `r = self.resultObj; if r is not None and r.isComplete(): return r`. Do the check once, inside the lock, in `partialResult()`.

### F5. `_preciseTimingApplies()` restates the trigger condition that `frameTimes()` hard-codes separately

- **Where:** acq4/devices/Camera/Camera.py:831–837; 1030–1031, 1057–1065
- **Scope:** in-diff
- **Problem:** The docstring promises "True if `CameraTaskResult.frameTimes()` will take frame times from the exposure channel". But `frameTimes()` keeps its own copy of the `triggerMode != "Normal" or triggerProtocol` test and its own "has an exposure column" test. Frame settlement (in `_settledFrameCount` and `settleSpecs`) and frame timing can therefore drift apart without either place showing it.
- **Importance:** 2: one predicate written twice, with a docstring that asserts they agree.
- **Action:** fix
- **Solutions:**
  - **F5.1** Have `frameTimes()` branch on `self._task._preciseTimingApplies()` (the result already reaches `self._task.camCmd`), so one predicate decides both timing and settlement.

### F6. `_updatePartial` compares the DAQ result by identity although the DAQ task always returns the same object

- **Where:** acq4/devices/Camera/Camera.py:938–945
- **Scope:** in-diff
- **Problem:** `changed = daqResult is not self._daqResult` reads as though each partial may bring a new DAQ result. In fact `ResultAccumulator.partialResult()` returns `None` or the one `TaskResultArray` it fills in place, and `partialResult()` builds the camera result with that same object right before calling `_updatePartial`. The check is true at most once, on a `None` → array transition, and the cached arrays and times don't depend on that transition for frames that have already settled. A reader has to work all this out to see that DAQ-only progress intentionally leaves the caches alone.
- **Importance:** 2: misleading condition; the simpler version is obvious.
- **Action:** fix
- **Solutions:**
  - **F6.1** Assign `self._daqResult = daqResult` unconditionally, and only when `len(frames) > len(self._frames)` replace the frames, clear the caches and update the settled count.

### F7. `CameraTaskResult.__init__` repeats `_clearCaches()` inline

- **Where:** acq4/devices/Camera/Camera.py:918–921, 927–931
- **Scope:** in-diff
- **Problem:** The four cache fields are reset in two places, so a cache added later has to be added to both.
- **Importance:** 2: trivial, obvious fix.
- **Action:** fix
- **Solutions:**
  - **F7.1** Call `self._clearCaches()` from `__init__` in place of the four assignments.
