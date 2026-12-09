# Architecture review: acq4/devices/Camera/Camera.py

Change: `mini-rig` 175c16bf..`claude/partial-task-results` 8fe76c61. Paths in scope: acq4/devices/Camera/Camera.py. I read the callers and callees (Manager.Task.emitPartialResults, DeviceTask.partialResult, DAQGenericTask / ResultAccumulator, NiDAQ chunk emission, FrameAcquisitionFuture, Camera taskGUI) for context only.

### F1. The rules for which camera frame times are final sit away from the code that computes those times, as a hand-kept copy

- **Where:** acq4/devices/Camera/Camera.py:831–863 (`_preciseTimingApplies`, `_settledFrameCount`), 865–903 (`_ExposureEdges`, esp. 895), 1012–1093 (`_computeFrameTimes`, esp. 1041, 1048, 1058–1063)
- **Scope:** in-diff
- **Problem:** `CameraTaskResult._computeFrameTimes` decides how frame times are derived: which trigger modes take times from the exposure channel, what counts as an edge, and that frame i matches on-edge i. The new code that promises those times are final lives in `CameraTask` and restates each rule on its own. `_preciseTimingApplies` repeats the trigger-mode branch, and `_ExposureEdges` reimplements edge detection incrementally. The copies already disagree. `_ExposureEdges`'s docstring says it "Uses CameraTaskResult.frameTimes()' edge rule", with off-edges "less by more than 0.5" (`exd < -0.5`, line 895). frameTimes actually uses `exd < 0.5` (line 1048). This only does no harm today because frameTimes' off times feed values (`txLen`, `expLen`) that it never uses. DAQ rows are protected: ResultAccumulator raises if a settled value differs from the final one. Camera results have no such runtime check on frame times; `_isPrefixOf` only checks that the same frames are there. The cost falls on whoever next changes frameTimes, for example by filling in the Normal-mode `pass` branch (1058–1063), which the code invites. They must know to change a second class as well. If they don't, Normal-mode frames already published as settled (delay 0, camera timestamps) get different times in the stored record, and "settled means final" breaks for cameras without anything failing at runtime.
- **Importance:** 3. For cameras, the PR's main guarantee holds only while two implementations are kept in step by hand, and they have already drifted.
- **Action:** fix
- **Solutions:**
  - **F1.1** Pull the edge rule into one function (on/off edge indices of an exposure trace, plus the starts-high rule) that both `_computeFrameTimes` and `_ExposureEdges` call. Move the "frame times come from the exposure channel" check onto `CameraTaskResult`, beside the code whose behaviour it predicts.
  - **F1.2** In getResult, check that the times of frames already published as settled equal the start of the final `frameTimes()`, and log and raise on a mismatch as ResultAccumulator does for samples. Drift then fails loudly.

### F2. CameraTask writes its own partial→final lifecycle, with a different failure policy from the DAQ result it wraps

- **Where:** acq4/devices/Camera/Camera.py:629–632, 764–791 (`getResult`), 793–816 (`partialResult`), 933–961 (`_updatePartial`, `_isPrefixOf`, `_finish`); compare acq4/devices/DAQGeneric/resultAccumulator.py:173–214 and acq4/devices/Device.py:323–329
- **Scope:** in-diff
- **Problem:** For DAQ tasks, ResultAccumulator owns the protocol: one object, filled while the task runs, completed in place, and an error if the final data diverges. CameraTask wraps a DAQGenericTask result but builds the protocol a second time. It has its own result slot (`resultObj` / `_resultComplete`), its own pair of locks (`_partialLock.acquire(blocking=False)`, `lock.tryLock()`) and its own policy:
  - When the final frames do not extend the partial, it logs a warning and returns a new object (777–779). The partial it already published then reports `isComplete() == False` forever.
  - `_finish` waits on `result.lock` with no time limit.

  ResultAccumulator does the opposite in both cases: it raises (`_fail`) and bounds its wait at `_FINISH_LOCK_TIMEOUT`. So do the PR's stated "loud failures" and the `DeviceTask.partialResult` contract ("Return the object getResult() will return"). In practice only the test reaches the fallback, by swapping the future's frame list; real frames are only ever appended. The costs:
  - Consumers cannot rely on one contract across devices. A programmatic consumer holding the camera's partial can wait for a completion that never comes.
  - Every change to the protocol (failure policy, the deferred early stop) has to be made twice, in two different shapes.
  - The next device to publish partials (LaserTask is noted as not doing so because its final result is a new object) has two diverging models to copy.
- **Importance:** 3. One protocol now has two owners, and they already disagree about what happens when it is broken.
- **Action:** fix
- **Solutions:**
  - **F2.1** Make the camera's mismatch path log and raise like `ResultAccumulator._fail`, or drop the fallback because frames are append-only. Bound `_finish`'s lock wait the same way.
  - **F2.2** If the fallback is wanted, state the exception in `DeviceTask.partialResult`'s docstring and mark the abandoned partial complete (or failed) so whoever holds it is not left waiting.
  - **F2.3** Pull out a small shared lifecycle helper (result slot, complete flag, finish with check, bounded wait) for DAQ, camera and later devices to use; log it as friction if that is too big for this PR.

### F3. partialResult decides whether frames update by checking the future's type, while settleSpecs uses `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:809–811, 818–822
- **Scope:** in-diff
- **Problem:** partialResult publishes no frames in fixed-count mode only because that mode's future (an `asynch` task) happens to lack `peekAtResult`, found via `getattr(self._future, "peekAtResult", None)`. settleSpecs, and the comment on line 809, describe the same mode through `self.fixedFrameCount`. One mode now has two signals. Suppose the fixed path switches to `dev.acquireFrames(n=...)`, which returns a `FrameAcquisitionFuture` that does have `peekAtResult`. Partials would then publish frames while settleSpecs still tells the TaskRunner `!` report "no updates until the task ends". The reverse also holds: any future type without the method quietly turns off camera partials, and nothing reports it.
- **Importance:** 2. Minor, and the fix is a one-line condition.
- **Action:** fix
- **Solutions:**
  - **F3.1** In partialResult, branch on `self.fixedFrameCount is not None` (the test settleSpecs uses) and call `self._future.peekAtResult()` directly otherwise.

### F4. The lock consumers hold on the result is also the producer's gate

- **Where:** acq4/devices/Camera/Camera.py:927–947 (`_clearCaches`, `_updatePartial`), 979–1010 (`asArray`, `asMetaArray`, `frameTimes`)
- **Scope:** in-diff
- **Problem:** `CameraTaskResult.lock` serialises consumers while they build caches (`asArray`, `asMetaArray`, `frameTimes`). The DAQ reader thread now calls `tryLock()` on the same lock and quietly skips its update if a consumer holds it, and every update it does make clears all the caches. TaskResultArray works differently: its settled data is append-only, so readers never contend with the writer. The camera result is instead rebuilt underneath its readers. Take a consumer that calls `asMetaArray` on every partial, which concatenates every frame while holding the lock. It pays an O(frames) cost per partial and also blocks the producer's next updates, and nothing reports the skips. Anyone adding a locked accessor, or the first analysis module that reads camera partials through `newPartialFrame`, has to reason about the DAQ reader thread.
- **Importance:** 2. No current consumer triggers this; it is a trap waiting for the first one.
- **Action:** log_friction
- **Solutions:**
  - **F4.1** Give the producer its own short internal lock for swapping frames and settlement, and make the settled-frame caches extend instead of resetting.
  - **F4.2** At the least, say in `CameraTaskResult`'s docstring that holding `lock` stalls partial updates.
