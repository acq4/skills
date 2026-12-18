# Simplicity review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: simplicity. Line numbers refer to the head revision.

### F1. A fallback for "final frames don't extend the partial" handles a case that can't happen, and it behaves the opposite way to the stated contract

- **Where:** acq4/devices/Camera/Camera.py:775–785, 949–952
- **Scope:** in-diff
- **Problem:** `getResult()` checks `result._isPrefixOf(frames)`. If the check fails, it logs a warning, drops the published partial object and builds a new `CameraTaskResult`. With the real futures this can't happen. `AcquireFramesFuture.peekAtResult()` returns `self._frames[:]`, and `_frames` is only ever appended to. The final `wait()` returns that same `_frames` list, so the partial frames are always a prefix of it, compared by identity. A fixed-count future has no `peekAtResult` and publishes `[]`, which is trivially a prefix. The only thing that reaches the branch is a test (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`), and that test replaces `FakeFuture._frames` with a new list, which the real future never does. So the reader has to follow a second outcome of `getResult()`, a helper `_isPrefixOf` and an O(n) identity scan, all for nothing. The branch also contradicts the PR's own rule ("If settled values … disagree with the final data … `getResult()` logs and raises instead of returning a different object"), which `ResultAccumulator._fail` follows. That leaves consumers holding a partial object that will never complete.
- **Importance:** 3: an unreachable recovery path that adds a second meaning to "the partial result *is* the final result" and breaks the PR's stated rule for loud failures.
- **Action:** fix
- **Solutions:**
  - **F1.1** Delete the check, `_isPrefixOf` and the test that pins it. `getResult()` becomes "create the result if no partial did, then `_finish(frames, daqResult)`". The reader no longer has to consider two possible result objects.
  - **F1.2** If a guard is wanted against future frame sources, make it fail loudly the way the DAQ path does: log an error and raise. It should never return a different object. This is worse than F1.1 because it still keeps code for a state the frame source cannot produce.

### F2. `_partialLock`, its non-blocking acquire and the double-checked `_resultComplete` guard a race that the task order already rules out

- **Where:** acq4/devices/Camera/Camera.py:630–631, 766, 775–785, 799–816
- **Scope:** in-diff
- **Problem:** `partialResult()` is only called from `Manager.Task.emitPartialResults()`, which DAQ reader threads trigger (nidaq.py:292). It is already serialized there by `_partialEmitLock`. `Manager.Task.stop()` stops every started device before it calls any `getResult()` (Manager.py:1288–1306), and the PR states that the DAQ `stop()` joins the reader. So `getResult()` and `partialResult()` never overlap. Still, the camera adds a third lock and a separate completion flag. On top of that, `partialResult()` has three early returns: the outer check of `_resultComplete`, the failed non-blocking acquire, and the inner re-check. A reader has to work out why each one exists and what the caller gets in each case (a stale `resultObj`, or `None`).
- **Importance:** 2: extra concurrency structure on a path that is already serialized; harmless, but it makes the method much harder to read.
- **Action:** ask_human. Whether `partialResult()` and `getResult()` may overlap when callers bypass `Manager.Task` is a contract decision.
- **Solutions:**
  - **F2.1** Write down the invariant ("not called concurrently with `getResult()`; `Manager.Task` stops all devices, joining the DAQ readers, before collecting results"). Then drop `_partialLock` and the double check. `partialResult()` becomes: return early when `self._future is None` or the result is complete, ensure `resultObj`, update it, return it.
  - **F2.2** If overlap must stay supported, keep the lock but take it blocking (`with self._partialLock:`), and keep a single completion check inside it. This removes the "lock busy → return whatever we had" path. Since the two methods can't contend in practice, blocking costs nothing.

### F3. `_resultComplete` stores a copy of `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** `CameraTaskResult` already tracks completeness through `SettlementMixin._setComplete()`/`isComplete()`. The task sets `_resultComplete = True` in the same block that calls `_finish()` (which calls `_setComplete()`) or builds a complete result. A reader has to confirm the two flags can't diverge.
- **Importance:** 2: two sources of truth for one fact, with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F3.1** Replace the flag with `self.resultObj is not None and self.resultObj.isComplete()`. A small `_isFinished()` helper would read well if this appears in more than one place after F2.

### F4. `_ExposureEdges` handles the first chunk and later chunks with two code paths and an extra carried sample

- **Where:** acq4/devices/Camera/Camera.py:865–903
- **Scope:** in-diff
- **Problem:** `update()` branches on `self._last is None`. The first chunk diffs `ex[1:] - ex[:-1]` with `base = scanned + 1`. Later chunks rebuild a one-element int32 array from `_last`, `concatenate` it onto the chunk, `np.diff` the result and use `base = scanned`. The reader has to check that both index bases agree and that `_last` is always the previous sample. Re-reading one already-scanned sample gives the same result with one path. In the second form below, `start == 0` only on the first call, so the `startsHigh` check sits exactly where it does now:

  ```python
  start = max(self._scanned - 1, 0)
  ex = data[self._row, start:nSettled].astype(np.int32)
  if self._scanned == 0 and self._startsHigh and ex[0] > 0.5:
      self._onEdges.append(0)
  exd = np.diff(ex)
  # edges at np.flatnonzero(...) + start + 1
  ```

  This drops `_last`, the concatenate and the branch. (Re-reading one already-scanned sample doesn't break the "never rescans" property in any way that matters. Note that `test_edge_detection_never_rescans_settled_samples` overwrites `data[:n]` with garbage and would need the overwrite to start at `n-1`. Better still, that test should check settled counts and not pin how the scan works.)

  Separately, the class docstring says it uses `frameTimes()`'s edge rule. But `frameTimes()` finds off-times with `exd < 0.5` (line 1048) and this class uses `exd < -0.5` (line 895). Two copies of one rule have already drifted, and the reader can't trust the docstring. The correctness side of that belongs to the bugs lens. For simplicity, one shared edge function (on/off indices from a trace slice) used by both `frameTimes()` and `_ExposureEdges` would leave only one rule to keep in mind.
- **Importance:** 2: the scanner is correct-looking but carries state and a branch it doesn't need, and its documented link to `frameTimes()` is wrong.
- **Action:** fix
- **Solutions:**
  - **F4.1** Overlap one sample per scan as shown, and remove `_last` and the first-chunk branch.
  - **F4.2** Move the on/off edge rule into one module-level function used by `frameTimes()` and `_ExposureEdges`, so the docstring's claim is true by construction.

### F5. The `complete` constructor flag duplicates `_finish()`

- **Where:** acq4/devices/Camera/Camera.py:913–925, 954–961, 778–783, 808
- **Scope:** in-diff
- **Problem:** `CameraTaskResult` has two ways to become complete. One is `__init__(..., complete=True)`, which calls `_setSettled` and `_setComplete`. The other is `_finish()`, which sets frames and daqResult, clears caches and does the same two settlement calls. `getResult()` picks between them with `if result is None: … else: result._finish(...)`. The only in-tree incomplete construction passes `frames=[]`. The reader has to check that both completion paths leave the object in the same state.
- **Importance:** 2: two code paths for one transition; the fix is easy and makes `getResult()` linear.
- **Action:** fix
- **Solutions:**
  - **F5.1** Have `getResult()` always do `if self.resultObj is None: self.resultObj = CameraTaskResult(self, [], daqResult, complete=False)`, then `self.resultObj._finish(frames, daqResult)`. Keep the `complete=True` default only if direct construction by tests or external callers (test_camera_task_gui.py:119, test_camera_partial_results.py:332) needs it. Either way, the task itself then completes results only through `_finish()`.

### F6. `getattr(self._future, "peekAtResult", None)` stands in for the task's own `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** The comment says "fixed-count acquisitions deliver their frames only at the end". The code finds this out by probing the future's type for a method, when the task already knows the mode (`self.fixedFrameCount`). That same property is used two dozen lines later in `settleSpecs()` (line 821) to describe the very same behaviour. To understand the probe, the reader has to know which future classes have `peekAtResult` (`AcquireFramesFuture`, but not the `asynch(...)` future of a fixed-count acquisition).
- **Importance:** 2: indirection where the deciding fact is already at hand.
- **Action:** fix
- **Solutions:**
  - **F6.1** `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`. Then `settleSpecs()` and `partialResult()` express "fixed count ⇒ no frames until the end" with the same test.

### F7. The trigger condition for precise timing is written out again beside the one in `frameTimes()`

- **Where:** acq4/devices/Camera/Camera.py:831–837, 1057–1059
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies()` restates `triggerMode != "Normal" or triggerProtocol`. `frameTimes()` keeps its own negated copy of the same test (`== "Normal" and not triggerProtocol`) to decide whether exposure pulses set frame times. The docstring promises the two agree ("True if `CameraTaskResult.frameTimes()` will take frame times from the exposure channel"), but nothing ties them together.
- **Importance:** 2: two copies of one decision that must match for frames to settle correctly.
- **Action:** fix
- **Solutions:**
  - **F7.1** Pull the trigger test out as `CameraTask._isTriggered()`, and call it from both `_preciseTimingApplies()` and `frameTimes()` (via `self._task`).

### F8. `_updatePartial` tracks a `changed` flag by object identity, where clearing the caches unconditionally would do

- **Where:** acq4/devices/Camera/Camera.py:938–945
- **Scope:** in-diff
- **Problem:** `changed = daqResult is not self._daqResult` matters only for the `None` → array transition, because DAQ device tasks return the same `TaskResultArray` on every call. To see when caches get cleared, the reader has to know that identity rule. The caches (`_arr`, `_marr`, `_frameTimes`) are built lazily on demand, so clearing them on every partial costs nothing unless a consumer asks. And because the DAQ result is filled in place, clearing only "on change" means `_frameTimes` is not recomputed when only the exposure data advanced.
- **Importance:** 2: bookkeeping that reads as an optimization but saves nothing.
- **Action:** fix
- **Solutions:**
  - **F8.1** Assign `_daqResult` and, if the frames grew, `_frames`. Then always `_clearCaches()` and `_setSettled("frames", len(self._frames))`, and drop `changed`.
