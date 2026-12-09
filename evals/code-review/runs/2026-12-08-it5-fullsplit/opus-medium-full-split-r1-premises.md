# Premises review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: premises. Scope: acq4/devices/Camera/Camera.py only.

### F1. Making the partial result the same object as the final result costs the camera a mutable, locked result, and its fallback breaks the PR's own "loud failure" contract

- **Where:** acq4/devices/Camera/Camera.py:764–791 (getResult), 793–816 (partialResult), 918–962 (`_clearCaches`, `_updatePartial`, `_isPrefixOf`, `_finish`), 1004–1015 (frameTimes split into a locked wrapper)
- **Scope:** in-diff
- **Problem:** The stated intent says "the partial result *is* the final result": device tasks publish the object `getResult()` will return, and if that cannot hold, `getResult()` "logs and raises instead of returning a different object". For the camera, keeping that one object across the run is what forces most of the new machinery. `CameraTaskResult` used to be immutable and now has to change in place. That takes a second lock (`_partialLock`, acquired non-blocking from the reader thread), a `tryLock` that silently skips an update while any consumer holds `result.lock`, cache clearing on every partial, a `_finish` path, and a `_isPrefixOf` identity check over every frame. When the prefix check fails, getResult (line 778) only logs a warning and **returns a new object**. That is exactly what the intent says never happens: the DAQ accumulator raises `RuntimeError` in the same situation (resultAccumulator.py:163–175), so the camera follows a different rule from the other devices. Nothing in scope relies on the object staying the same. The camera dock tracks frames by `(id(result), settled count)` (taskGUI.py:120) and reads `frames()` / `daqResult()` again on every call. `Manager._emitPartialResults` passes along whatever `partialResult()` returns. Only the tests check identity. Under a weaker rule ("a partial holds final values for its settled prefix"), `partialResult()` could return a new read-only `CameraTaskResult(arrived[:n], daqPartial, complete=False)` each time. getResult would go back to building its result once, as before. The tryLock skip, `_finish`, `_isPrefixOf` and the fallback would all disappear. A partial frame list is already a copy (`peekAtResult` returns `self._frames[:]`), so object identity saves no copying here.
- **Importance:** 4 — this premise drives most of the camera's new complexity. Its only safety net breaks the contract it exists to protect, and no consumer in scope needs it.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** For cameras, drop the identity requirement: `partialResult()` returns a new snapshot `CameraTaskResult` (frames settled so far plus the DAQ partial), and `getResult()` builds the final result as before. Delete `_updatePartial`/`_finish`/`_isPrefixOf`/`_partialLock`.
  - **F1.2** If identity stays a contract across devices, enforce it the same way: replace the warning plus new object at line 778 with a logged `RuntimeError`, as `resultAccumulator` does. Also document that a consumer holding `result.lock` makes partials skip updates.

### F2. "Frames settle only once their exposure pulse has settled" is built as a second, incremental edge detector that does not match frameTimes() and adds lag the SettleSpec does not report

- **Where:** acq4/devices/Camera/Camera.py:818–862 (settleSpecs, `_preciseTimingApplies`, `_settledFrameCount`), 865–903 (`_ExposureEdges`), 1036–1049 (frameTimes edge rule)
- **Scope:** in-diff
- **Problem:** The rule that a frame is settled only when its timing is final is the right one. The way it is built doubles the rule, though. `_ExposureEdges` re-implements frameTimes' edge detection incrementally: it keeps `_scanned`/`_last` state, special-cases the first chunk, and caches the row index assuming it never changes. Its docstring says it "uses CameraTaskResult.frameTimes()' edge rule", but the two differ. frameTimes counts off-edges as `exd < 0.5` (line 1048, which matches every non-rising sample), while `_ExposureEdges` uses `exd < -0.5`. Also, a frame's time in frameTimes depends only on its on-edge (`times[:len(onTimes)] = onTimes`). Waiting for the following off-edge (`completePulses`) adds about one exposure length of lag that the settled times do not need. `settleSpecs()['frames']` reports only the exposure channel's delay, so the TaskRunner's "expected lag" report understates it. Keeping the scan incremental buys little: rescanning the settled prefix every partial (for example 10 s at 10 kHz over 200 partials) is a few million vectorised numpy operations. The cost is a second copy of a timing rule that has already drifted from the first and will drift further.
- **Importance:** 3 — two copies of a correctness-critical timing rule. The docstring is already false about their being the same, and the lag report is understated.
- **Action:** fix
- **Solutions:**
  - **F2.1** Extract one helper, `_exposureOnEdges(exposeRow, startsHigh)`, used by both frameTimes and `_settledFrameCount`. Settle `min(nArrived, number of on-edges in the settled prefix)` and drop the incremental state and the off-edge requirement.
  - **F2.2** If the off-edge wait is intentional (for example, to confirm a pulse is real), say why in `_ExposureEdges`. Add the exposure duration to the `frames` SettleSpec delay, and correct the docstring's claim about frameTimes.

### F3. "partialResult() never waits" is enforced by silently dropping updates, and clearing the caches on every partial makes array-based consumers rebuild all frames each time

- **Where:** acq4/devices/Camera/Camera.py:801–802, 933–947 (`_updatePartial` tryLock; `_clearCaches` on every change), 979–984 (asArray)
- **Scope:** in-diff
- **Problem:** Never blocking the reader thread is a reasonable premise. Here it is met by skipping work whenever any lock is busy: `_partialLock.acquire(blocking=False)` returns the old object, and `_updatePartial` returns without doing anything if `result.lock` is held. A handler that calls `asArray()`/`frameTimes()` on the result, which take `result.lock`, can therefore make the next partial show stale frames, with no record of it. Every partial that adds a frame also clears `_arr`/`_marr`/`_frameTimes`. A consumer that calls `asArray()` on each partial then re-concatenates every frame each time, which is quadratic over the run. The dock in scope uses only `frames()[-1]`, so neither problem hurts today. Both exist only because the result is mutated in place (F1). With snapshots, each partial owns its caches and nothing needs a tryLock.
- **Importance:** 2 — a latent cost of the identity premise, with no current consumer affected.
- **Action:** ignore
- **Solutions:**
  - **F3.1** Resolved by F1.1. Otherwise, document on `CameraTaskResult` that partial updates are skipped while `lock` is held, and that `asArray()` on a partial is O(frames).
