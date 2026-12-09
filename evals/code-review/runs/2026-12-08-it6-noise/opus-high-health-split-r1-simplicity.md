# Simplicity review: acq4/devices/Camera/Camera.py

Range: `mini-rig` 175c16bf4865ef90eb7ad8f97aedd5739e20091d .. `claude/partial-task-results` 8fe76c61063b6a874f7cd31ecf585bdf91723002. Line numbers refer to the head commit.

Context checked: `Manager.Task.emitPartialResults` (acq4/Manager.py:1382) serializes every `partialResult()` call across reader threads. `FrameAcquisitionFuture` (Camera.py:1278) only ever appends to `_frames`; `peekAtResult()` returns a copy of that list, and `wait()` resolves with the same list. `DAQGenericTask.partialResult()` returns one result object that is filled in place.

### F1. `_ExposureEdges` is a stateful class, with off-edge tracking that settlement does not need

- **Where:** acq4/devices/Camera/Camera.py:3, 632, 839–850, 865–903
- **Scope:** in-diff
- **Problem:** Deciding how many frames have final times takes a 40-line class with four pieces of mutable state (`_scanned`, `_last`, `_onEdges`, `_lastOff`), a separate code path for the first chunk, a `bisect` import, and a lazily created `_exposureEdges` attribute on the task that caches the row index. It restates the edge rule in `_computeFrameTimes` (lines 1037–1048), so there are now two copies of the rule that must stay in step. They already differ: the class docstring says it "uses CameraTaskResult.frameTimes()' edge rule", and it defines an off-edge as a drop of more than 0.5 (`exd < -0.5`), but `frameTimes()` uses `exd < 0.5`. The off-edge half is also not needed. In the precise path, frame *i*'s final time is `onTimes[i]` (line 1071). That value is fixed as soon as the samples on both sides of the on-edge have settled. Unsettled samples read 0, so they cannot create a false on-edge. Off-edges only feed `txLen`/`expLen`, and nothing uses those. Counting "on-edges followed by an off-edge" holds a frame back for a whole exposure, and it brings in the `_onEdges` list, `_lastOff` and the bisect.
- **Importance:** 3. This is the largest new mechanism in the file. It duplicates a rule that has already drifted, so a reader has to work out which copy is authoritative.
- **Action:** fix
- **Solutions:**
  - **F1.1** Replace the class with a stateless helper that counts on-edges in the settled prefix: `ex = row[:nSettled].astype(np.int32); n = np.count_nonzero(np.diff(ex) > 0.5) + (startsHigh and nSettled > 0 and ex[0] > 0.5)`, then `return min(nArrived, n)`. This removes `_ExposureEdges`, `_exposureEdges`, `bisect` and the first-chunk branch. The cost is one O(settled samples) numpy pass per partial. At 50 ms updates and typical exposure-channel rates that is small, but measure it at the highest sample rate in use.
  - **F1.2** If incremental scanning is worth keeping, keep only `_scanned`, `_last` and an on-edge count. Drop `_onEdges`, `_lastOff` and `bisect`, and always prepend `_last` (seeded from sample 0) so the code has a single path.

### F2. `_resultComplete` and `_partialLock` exist only because the result object is created lazily

- **Where:** acq4/devices/Camera/Camera.py:629–632, 764–786, 793–816
- **Scope:** in-diff
- **Problem:** `_resultComplete` stores state that `self.resultObj.isComplete()` already provides through `SettlementMixin`. `partialResult()` uses double-checked locking: it checks `_resultComplete`, then makes a non-blocking `_partialLock.acquire`, checks `_resultComplete` again, and creates `resultObj` if it is still `None`. `getResult()` takes `_partialLock` to choose between "create" and "finish". All of this guards one thing: whichever caller arrives first creates the object. Concurrent `partialResult()` calls are already serialized by the Manager. `CameraTaskResult` has its own lock, and `_updatePartial` (tryLock) and `_finish` (lock) already use it. If `__init__` created the object up front as `CameraTaskResult(self, [], None, complete=False)`, the creation race would go away, and with it `_partialLock`, `_resultComplete`, both `resultObj is None` branches and the second check.
- **Importance:** 3. There are three layers of locking and flags, which a reader has to reason through for thread safety, where one would do.
- **Action:** fix
- **Solutions:**
  - **F2.1** Create `resultObj` in `__init__` with `complete=False`. Have `getResult()` test `self.resultObj.isComplete()` and call `self.resultObj._finish(frames, daqResult)`. Have `_updatePartial` return early when `self.isComplete()` once it holds its lock. Delete `_resultComplete` and `_partialLock`.

### F3. The "final frames do not extend the partial" fallback cannot happen and contradicts the PR's failure contract

- **Where:** acq4/devices/Camera/Camera.py:775–783, 949–952
- **Scope:** in-diff
- **Problem:** Partial frames are `peekAtResult()[:n]` taken from the same `FrameAcquisitionFuture`. That future only appends to its list and resolves with the same list, so the partial frames are always a prefix of `wait()`'s result. For fixed-count futures the partial frame list is empty, which is trivially a prefix. `_isPrefixOf`, the warning, the branch that builds a different object, and the test that triggers it by assigning to `future._frames` (test_camera_partial_results.py:310) all defend against a case the real future cannot produce. The fallback also breaks the PR's stated rule: settled data that disagrees with the final data makes `getResult()` "log and raise instead of returning a different object", yet this path returns a different object.
- **Importance:** 3. It adds a method, a branch and a test for an impossible case, and gives the camera a second, conflicting meaning of "loud failure".
- **Action:** fix
- **Solutions:**
  - **F3.1** Delete `_isPrefixOf` and the fallback. `getResult()` then always finishes the existing object (with F2, that is a single call).
  - **F3.2** If a guard is still wanted, make it raise, matching the DAQ `ResultAccumulator` contract, rather than build a new object.

### F4. `peekAtResult` is found by duck typing instead of by the existing fixed-count switch

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` works out the acquisition mode from the shape of the future object. The task already knows the mode: `settleSpecs()` (line 821) branches on `self.fixedFrameCount is not None` for exactly this case. Someone reading `partialResult` has to know that the `asynch` future lacks `peekAtResult`, which is why the comment is needed.
- **Importance:** 2. It is minor, and the fix is an obvious one-line change.
- **Action:** fix
- **Solutions:**
  - **F4.1** `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`, then drop the comment.

### F5. `_updatePartial` tracks a `changed` flag and a growth guard that the callers already guarantee

- **Where:** acq4/devices/Camera/Camera.py:933–947
- **Scope:** in-diff
- **Problem:** The method computes `changed` from the identity of the DAQ result and from frame growth, and only replaces frames when the new list is longer. The settled count it receives is `min(nArrived, settled on-edges)`. Both terms only grow, and `_setSettled` already raises if a count decreases. The DAQ result is the same object every time after the first allocation. The conditional logic therefore only skips a cache clear that is cheap and lazy.
- **Importance:** 2. It is minor, and the simplification is easy.
- **Action:** fix
- **Solutions:**
  - **F5.1** Inside the tryLock, assign `_frames` and `_daqResult` directly, call `_clearCaches()`, and call `_setSettled("frames", len(frames))`. Drop `changed` and the length comparison.
