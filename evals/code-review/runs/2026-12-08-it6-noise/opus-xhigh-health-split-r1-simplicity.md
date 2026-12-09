# Simplicity review: acq4/devices/Camera/Camera.py

Change: `mini-rig` (175c16bf) .. `claude/partial-task-results` (8fe76c61), limited to `acq4/devices/Camera/Camera.py`.

### F1. getResult() guards against final frames that cannot fail to extend the partial frames

- **Where:** acq4/devices/Camera/Camera.py:775–785, 949–951
- **Scope:** in-diff
- **Problem:** `getResult()` checks `result._isPrefixOf(frames)`. If the check fails, it logs a warning and builds a second `CameraTaskResult`, so the object consumers held during the run is not the one they get at the end. The check can never fail. `FrameAcquisitionFuture` only appends to `self._frames`; `peekAtResult()` returns a copy of that list; `wait()` returns the list it resolved with (`resolve(self._frames)`). The partial frames are always `arrived[:n]` of a copy, so they are always a prefix of the final list. Fixed-count acquisitions never publish frames, and `[]` is a prefix of anything. The guard costs `_isPrefixOf`, a warning branch, a second way to build the final object inside the lock, and a test (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`) that only reaches the branch by swapping `future._frames` behind the task's back. It also breaks the PR's own rule for the DAQ side, where a mismatch raises rather than returning a different object (`ResultAccumulator._fail`). So the camera is the one device where "the partial result is the final result" can quietly stop being true.
- **Importance:** 3 — defensive code for a case that can't happen, and it weakens the same-object guarantee the feature is built on.
- **Action:** fix
- **Solutions:**
  - **F1.1** Remove the check: under `_partialLock`, create `self.resultObj` if it is `None` (incomplete, empty), then always call `self.resultObj._finish(frames, daqResult)`. This removes `_isPrefixOf`, the warning, the second construction path and its test.
  - **F1.2** If a guard is still wanted, raise the way `ResultAccumulator._fail` does instead of returning a new object, so there is only one outcome to reason about.

### F2. `CameraTask._resultComplete` stores what `resultObj.isComplete()` already says

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799–805
- **Scope:** in-diff
- **Problem:** `CameraTaskResult` now carries `SettlementMixin._complete`, and `getResult()` sets it (through `_finish()` or `complete=True`) under `_partialLock`, right before it sets `self._resultComplete = True`. The two flags are always equal for the object in `self.resultObj`. So there are two sources of truth for "finished", kept in step by hand, and every reader has to know which one to trust.
- **Importance:** 2 — small, but it is stored state that can be derived, and the fix is mechanical.
- **Action:** fix
- **Solutions:**
  - **F2.1** Drop `_resultComplete` and test `self.resultObj is not None and self.resultObj.isComplete()`, through a small helper if the expression feels long at the four call sites.

### F3. partialResult() probes the future for `peekAtResult` to learn what `fixedFrameCount` already says

- **Where:** acq4/devices/Camera/Camera.py:809–811 (compare 821; acq4/devices/MockCamera/mock_camera.py:602)
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)`, plus a comment, decides whether frames can arrive mid-run by duck-typing the future's class. The task already knows this from the command. `settleSpecs()`, a few lines below, branches on `self.fixedFrameCount is not None` for the same fact, and `MockCameraTask.makeExpWave` uses `fixedFrameCount` before it calls `peekAtResult()`. With two tests for one fact, a reader has to check that they agree, and a future that gains a `peekAtResult` would quietly change the behaviour.
- **Importance:** 2 — easy, obvious fix that removes indirection and the comment.
- **Action:** fix
- **Solutions:**
  - **F3.1** `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`, and drop the comment.

### F4. `_ExposureEdges` keeps `_last` although the previous sample is settled and can be re-read

- **Where:** acq4/devices/Camera/Camera.py:874–899
- **Scope:** in-diff
- **Problem:** `update()` caches the int32 value of sample `_scanned - 1` in `_last`, so it needs two code paths: a first-chunk path with `base = _scanned + 1`, and a later-chunk path that concatenates `_last` and uses `base = _scanned`. The cached value is redundant. Settled samples are never rewritten (`ResultAccumulator._fillRow` writes only `[prev:s]`; that is the PR's central guarantee), so `data[row, _scanned - 1]` still holds it. The only thing the cache protects against is `test_edge_detection_never_rescans_settled_samples` writing garbage into settled samples, which is a case the contract rules out.
- **Importance:** 2 — removes a state field and a branch with easy-to-misread index offsets.
- **Action:** fix
- **Solutions:**
  - **F4.1** Slice from `start = max(self._scanned - 1, 0)`, take one `np.diff`, and add `start + 1` to the edge indices. Keep the `startsHigh` sample-0 check under `self._scanned == 0`. Drop `_last`, and change the test so that it checks results are unchanged when the samples it scanned earlier are left as they are.

### F5. Frames wait for an off-edge that their final times do not depend on

- **Where:** acq4/devices/Camera/Camera.py:865–903 (compare frameTimes() at 1040–1072)
- **Scope:** in-diff
- **Problem:** `_settledFrameCount()` settles a frame only once an off-edge follows its on-edge (`bisect_left(_onEdges, _lastOff)`). `frameTimes()` takes precise times from on-edges only (`times[:len(onTimes)] = onTimes[:len(times)]`), and settled frames never go past the settled on-edges, so no extrapolation is involved. Its off-edges feed only `txLen` and `expLen`, which are computed and never used. They also use a different rule (`exd < 0.5`) from the one the `_ExposureEdges` docstring says it shares with `frameTimes()` (`< -0.5`). So the off-edge requirement does not come from `frameTimes()`. It adds `_lastOff`, the growing `_onEdges` index list and the `bisect` import, and it holds every frame back by about one exposure, without changing any value that gets published. If on-edges are enough, `_ExposureEdges` shrinks to a running count of on-edges.
- **Importance:** 2 — extra state and latency for no difference in output, but the author may have a reason the code does not show.
- **Action:** ask_human
- **Solutions:**
  - **F5.1** Settle on on-edges alone: keep a count of on-edges in the settled prefix and return `min(nArrived, count)`; drop `_lastOff`, `_onEdges`, `bisect` and `completePulses()`.
  - **F5.2** If the full pulse really is required, write down why in the `_ExposureEdges` docstring, and correct its claim that this is `frameTimes()`' edge rule.

### F6. `_clearCaches()` repeats the cache initialisation in `__init__`

- **Where:** acq4/devices/Camera/Camera.py:918–921, 927–931
- **Scope:** in-diff
- **Problem:** `__init__` sets `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` one by one, and `_clearCaches()` resets the same four. Anyone adding a cache has to update both lists. If they update only `__init__`, the new cache keeps a stale value after `_updatePartial()` or `_finish()`.
- **Importance:** 2 — trivial fix, and it removes a list kept in step by hand.
- **Action:** fix
- **Solutions:**
  - **F6.1** Call `self._clearCaches()` from `__init__` in place of the four assignments.
