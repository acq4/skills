# Simplicity review: acq4/devices/Camera/Camera.py

Change: `mini-rig` 175c16bf4865 .. `claude/partial-task-results` 8fe76c61063b. Lens: simplicity. Line numbers are at head.

### F1. The exposure scanner tracks off-edges and pulse completeness, but a frame's final time depends only on its on-edge

- **Where:** acq4/devices/Camera/Camera.py:3, 839–849, 865–903 (`import bisect`, `_settledFrameCount`, `_ExposureEdges`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` keeps a list of on-edge indices plus `_lastOff`, scans for off-edges, and counts complete pulses with `bisect_left(onEdges, lastOff)`. As a result a frame settles only once its pulse's falling edge has settled. But `frameTimes()` sets `times[:len(onTimes)] = onTimes[:len(times)]`. When n frames have arrived and m ≥ n on-edges have settled, the n times are `onTimes[:n]`, and those values are already final. Unsettled samples are zero, so they cannot add a rising edge. `frameTimes()` uses off-edges only for `txLen`/`expLen` (1052, 1055), which it computes and never uses. So the off-edge state does nothing for exactness. It also costs something:
  - Every frame is held back by one exposure width.
  - The declared `SettleSpec` for frames (the exposure channel's delay) understates the real lag.
  - It needs a second copy of an edge rule that already disagrees with the original. The docstring at 868–870 says the scanner uses "frameTimes()' edge rule", with off-edges below −0.5. `frameTimes()` actually uses `exd < 0.5` (1048).

  Check: I patched head's `_settledFrameCount` with an on-edge-only count (min(arrived, settled on-edges)) and ran 60 random chunk schedules. They covered precise and triggerProtocol modes, 3-sample ramped rising edges, and frames that have no pulse. All 3523 partial `frameTimes()` snapshots matched the prefix of the final `frameTimes()`, and the precise flag matched in every one.
- **Importance:** 3: a new class carries state and a second edge rule that the result does not need, and they delay every frame.
- **Action:** fix
- **Solutions:**
  - **F1.1** Count settled on-edges only, incrementally. The class keeps `_row`, `_startsHigh`, `_scanned`, `_prev` and `count`. `update()` becomes: `if self._prev is None: self._prev = 0 if self._startsHigh else ex[0]`, then `self.count += np.count_nonzero(np.diff(ex, prepend=self._prev) > 0.5)`. `_settledFrameCount` returns `min(nArrived, edges.count)`. This removes `bisect`, the `_onEdges` list, `_lastOff`, the off-edge scan, `completePulses()` and the special case for the first chunk. I checked this counter against a from-scratch count, including `startsHigh` and negative samples, over 2000 random traces and chunkings, and they agreed. Tests to update: `test_pulse_straddling_chunk_boundary_settles_on_its_falling_edge` and the `completePulses` helper in tests/test_camera_partial_results.py.
  - **F1.2** Drop the incremental state as well, and recount on-edges over the settled prefix on each partial. Measured cost is 0.4 ms at 500k samples but 10 ms at 6M. Only worth it if long, high-rate exposure records are not a concern; F1.1 is the safer simplification.

### F2. `getResult()` checks and recovers from final frames that "do not extend the partial", a state the real frame future cannot produce

- **Where:** acq4/devices/Camera/Camera.py:774–785, 949–952 (`_isPrefixOf`); fallback branch in `getResult`
- **Scope:** in-diff
- **Problem:** `FrameAcquisitionFuture` only appends to `self._frames` (1328, 1351). `peekAtResult()` returns a copy of that list (1368–1369), and `resolve()`/`wait()` return the same list (1331, 1362, 1365). A fixed-count acquisition never puts frames in a partial. So every partial's frames are always a prefix of the final frames. The only test that reaches the branch (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`) does so by replacing `future._frames` on a fake. The branch costs an identity scan over all frames, a warning path, a second way to build the result, and that test. It also adds a failure policy of its own: it logs a warning and returns a different object. The stated intent says a mismatch "logs and raises instead of returning a different object", and that is what `ResultAccumulator._fail` does for DAQ data. If final frames are ever *fewer* than the settled count, `_finish()` → `_setSettled()` already raises `ValueError`.
- **Importance:** 3: defensive code for an unreachable state, with a policy that contradicts the PR's own rule for failures.
- **Action:** fix
- **Solutions:**
  - **F2.1** Delete `_isPrefixOf` and the fallback. Inside `_partialLock`: `if self.resultObj is None: self.resultObj = CameraTaskResult(self, frames, daqResult)` `else: self.resultObj._finish(frames, daqResult)`. Delete the test that fabricates the state.
  - **F2.2** If you want to keep a safety net, keep the check but log an error and raise, as `ResultAccumulator._fail` does. That keeps one failure policy and still removes the second construction branch.

### F3. `_resultComplete` stores what `resultObj.isComplete()` already says, and `partialResult()` checks it twice

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799–805
- **Scope:** in-diff
- **Problem:** Wherever `_resultComplete` is set to True, `resultObj` has just been completed with `_setComplete()`, either by the constructor or by `_finish()`. So the flag is always equal to `self.resultObj is not None and self.resultObj.isComplete()`, and it is one more field to keep in step. `partialResult()` reads it before and again after a non-blocking `acquire()`. The check after the acquire is enough on its own, because once `getResult()` has released the lock the acquire succeeds right away.
- **Importance:** 2: small duplicated state plus a redundant check; the fix is easy.
- **Action:** fix
- **Solutions:**
  - **F3.1** Remove `_resultComplete`. Test `self.resultObj is not None and self.resultObj.isComplete()`, or put that in a one-line helper. Keep only the check inside the lock in `partialResult()`.

### F4. `partialResult()` guesses the acquisition kind with `getattr(..., "peekAtResult")` and treats a missing future as a special case, though `fixedFrameCount` already says which kind it is

- **Where:** acq4/devices/Camera/Camera.py:801, 809–811
- **Scope:** in-diff
- **Problem:** The class already branches on `self.fixedFrameCount` everywhere, including `settleSpecs()` in this same diff. Here it duck-types the future with `getattr` instead. The extra `self._future is None` guard, which returns None, is needed only because a fixed-count future is created in `start()`. For continuous acquisition the future is created in `configure()`, before any DAQ chunk arrives. With an explicit fixed-count branch the code never touches `_future` in fixed-count mode, so the guard has nothing left to protect. Without the guard, a partial that arrives before `start()` would be a result with zero frames, the same as every fixed-count partial after `start()`.
- **Importance:** 2: indirection and a special case that the existing flag makes unnecessary.
- **Action:** fix
- **Solutions:**
  - **F4.1** Use `arrived = self._future.peekAtResult() if self.fixedFrameCount is None else []`. Drop `self._future is None` from the guard, the comment about it, and `test_no_partial_before_acquisition_exists`. That test builds a continuous task with no future, a state `configure()` never leaves it in.

### F5. `_clearCaches()` repeats the cache initialisation in `CameraTaskResult.__init__`

- **Where:** acq4/devices/Camera/Camera.py:918–921, 927–931
- **Scope:** in-diff
- **Problem:** `__init__` and `_clearCaches()` both assign the same four cache fields (`_marr`, `_arr`, `_frameTimes`, `_frameTimesPrecise`). If a cache is added to one and not the other, the partial path will serve stale data.
- **Importance:** 2: four duplicated lines, and the fix is obvious.
- **Action:** fix
- **Solutions:**
  - **F5.1** Have `__init__` call `self._clearCaches()` in place of the four assignments.
