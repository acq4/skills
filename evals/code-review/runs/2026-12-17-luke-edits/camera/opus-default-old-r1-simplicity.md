# Simplicity review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: simplicity. The review assumes the change works and asks whether the same result could come from less machinery. Line numbers refer to the head revision.

### F1. A fallback for "final frames do not extend the partial" handles a case the frame future cannot produce, and it goes against the stated intent

- **Where:** acq4/devices/Camera/Camera.py:775–785 (`getResult`), 949–952 (`CameraTaskResult._isPrefixOf`)
- **Scope:** in-diff
- **Problem:** `getResult()` checks `result._isPrefixOf(frames)`. If the check fails, it logs a warning and builds a second `CameraTaskResult`. This cannot happen in practice. `FrameAcquisitionFuture` only ever appends to `_frames` (1333–1366). `peekAtResult()` returns a copy of that list (1368–1369), and the final result is that same list once resolved (`_resolveOnStop`, `resolve(self._frames)`). Every list the reader published as settled is therefore a prefix of the final frames, so the identity check walks the whole list on every task for nothing. The branch also adds a second way to build the result. It goes against the stated intent ("getResult() logs and raises instead of returning a different object"), and against the sibling `ResultAccumulator._finish`, which `_fail`s (logs and raises) on a mismatch. Only a test reaches the branch, and that test has to overwrite `FakeFuture._frames` with fresh objects to do it (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`).
- **Importance:** 3 — dead defensive path plus a policy that differs from the DAQ side, for a state the producer cannot reach.
- **Action:** fix
- **Solutions:**
  - **F1.1** Delete `_isPrefixOf`, the warning and the new-object branch. Always call `_finish(frames, daqResult)` on `self.resultObj`, creating the object first if no partial ran. Delete the test that forces the impossible state.
  - **F1.2** If a guard is still wanted against a future `FrameAcquisitionFuture` change, use a cheap `len(frames) >= len(result._frames)` check that raises, as `ResultAccumulator._fail` does, rather than returning a different object.

### F2. Exposure-edge detection is written twice: an incremental class beside `frameTimes()`, and the two already disagree

- **Where:** acq4/devices/Camera/Camera.py:865–903 (`_ExposureEdges`), 839–850 (`_settledFrameCount`), 632 (`self._exposureEdges`), 1036–1049 (edge rule in `_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` adds a class, a `bisect` import and per-task state (`_exposureEdges`, `_row`, `_scanned`, `_last`, `_onEdges`, `_lastOff`). It also has a first-chunk/later-chunk split (`self._last is None`, `base` offsets, prepend-and-`np.diff`). All of that only answers one question: how many on-edges in the settled prefix are followed by an off-edge? Its docstring says it "uses CameraTaskResult.frameTimes()' edge rule", but `frameTimes()` defines off-edges as `exd < 0.5` (1048) while the class uses `exd < -0.5` (895). So the "same rule" lives in two hand-maintained copies that already differ. A reader has to check both to trust the claim that "frames count as settled only once the DAQ exposure data explaining their timing has settled".
- **Importance:** 3 — this is the most complex new code in the file, and the duplicated rule has already drifted.
- **Action:** fix
- **Solutions:**
  - **F2.1** Add one module-level helper, `_exposureEdges(ex, startsHigh) -> (onInds, offInds)`. Call it from `frameTimes()`, and from `_settledFrameCount` on the settled prefix `data[row, :nSettled]`. The settled count becomes `min(nArrived, np.count_nonzero(on < off[-1]))` when there are off-edges, else 0. That removes the class, the stored state and `bisect`. Cost: each partial re-scans the settled prefix, which is O(n) per partial instead of O(new samples). At 10 kHz × 10 s that is negligible. Near 1 MS/s × 10 s it is a few ms per partial on the reader thread. `[INFERENCE]` These costs are estimates, not measured.
  - **F2.2** If the incremental scan is kept for cost, still move the edge test (the `> 0.5` / `< -0.5` thresholds and the `startsHigh` rule) into a shared helper that both `_ExposureEdges.update` and `frameTimes()` call. There is then one rule, and the docstring claim becomes true by construction.

### F3. `CameraTask._resultComplete` stores state the result object already carries

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799–805
- **Scope:** in-diff
- **Problem:** `CameraTaskResult` mixes in `SettlementMixin`, so `self.resultObj.isComplete()` already says whether the final result exists. Both places that set `_resultComplete = True` also mark `resultObj` complete in the same critical section, through `_finish` or a complete construction. The extra flag has to be kept in sync and is read in three places. `partialResult()` also checks it twice, before and after a non-blocking lock acquire. The first check saves only one uncontended `acquire`, and if the acquire fails the method returns `self.resultObj` anyway.
- **Importance:** 2 — small, but it is stored state that can be derived from the result.
- **Action:** fix
- **Solutions:**
  - **F3.1** Drop `_resultComplete`. Test `self.resultObj is not None and self.resultObj.isComplete()` (a small `_done()` helper if wanted), and keep only the check inside the lock in `partialResult()`.

### F4. Fixed-frame-count tasks are detected by duck-typing the future instead of the existing flag

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` infers "this is a fixed-count acquisition" from which methods the future happens to have. The task already has `self.fixedFrameCount`, and `settleSpecs()` (821) branches on it for the same reason. The `getattr` hides the real condition and would quietly change behaviour if the `asynch` future ever gained a `peekAtResult`. In the fixed-count case it also still runs `_settledFrameCount`, edge scan included, only to take `min(0, …)`.
- **Importance:** 2 — easy fix that names the real condition.
- **Action:** fix
- **Solutions:**
  - **F4.1** `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`. Better still, when `fixedFrameCount` is set, return before computing a settled count. The test fake `FakeFixedFuture` then no longer has to model a missing method.

### F5. `CameraTaskResult` has a `complete=` constructor flag and repeats its cache initialisation

- **Where:** acq4/devices/Camera/Camera.py:913–931, 954–961
- **Scope:** in-diff
- **Problem:** A result can become complete in two ways: construct it with `complete=True` (the default), or construct it with `complete=False` and later call `_finish()`. After F1.1, production uses only the second. The default exists so that direct constructions in tests and GUI code are complete. Separately, `__init__` sets `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` by hand, and `_clearCaches()` repeats the same four assignments. The two lists have to be kept in step.
- **Importance:** 2 — minor duplication and an extra mode.
- **Action:** fix
- **Solutions:**
  - **F5.1** Call `self._clearCaches()` from `__init__` instead of repeating the four assignments.
  - **F5.2** After F1.1, have `__init__` call `self._finish(frames, daqResult)` when `complete` is set, so completion happens in one place.

### F6. Whether frame times come from the exposure channel is decided twice

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 1028–1031 and 1057–1065 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies()` is documented as "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". It re-derives that from `camCmd` and `bufferedChannels`. `frameTimes()` keeps its own copy of the same trigger condition, tested against `daqResult.hasColumn("exposure")`. Settlement is only correct while the two agree, and nothing ties them together.
- **Importance:** 2 — a single source of truth would make the settlement rule obviously match the timing rule.
- **Action:** fix
- **Solutions:**
  - **F6.1** Have `_computeFrameTimes` branch on `self._task._preciseTimingApplies()`, or on a shared module function of `camCmd`, instead of its inline `triggerMode`/`triggerProtocol` test. Keep the `task is None` direct-construction case working.

### F7. `frameTimes()` was split into a wrapper and `_computeFrameTimes()` that has a single caller

- **Where:** acq4/devices/Camera/Camera.py:1008–1012
- **Scope:** in-diff
- **Problem:** The split only moves `with self.lock:` outside the computation. `_computeFrameTimes` has no other caller, so the code now has an extra method and name in place of one indentation level.
- **Importance:** 1 — fine to notice.
- **Action:** ignore
- **Solutions:**
  - **F7.1** Put the body back inside `frameTimes()` under `with self.lock:`.
