# Premises review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: premises (the requirements and contracts that push the most complexity into the change).

### F1. Holding frames back until the exposure data settles needs a second, incremental copy of frameTimes' edge rule, and no consumer in the tree uses what it buys

- **Where:** acq4/devices/Camera/Camera.py:818–851 (`settleSpecs`, `_preciseTimingApplies`, `_settledFrameCount`), 865–904 (`_ExposureEdges`), 1037–1047 (`frameTimes` edge detection)
- **Scope:** in-diff
- **Problem:** The premise is that a frame counts as settled only once its *time* is final. In triggered/exposure mode that forces `_ExposureEdges`, a stateful, incremental re-implementation of the on/off-edge detection in `_computeFrameTimes`. It has its own cached row index, its own handling of the chunk boundary (`_last`) and its own `startsHigh` special case. It also forces `_preciseTimingApplies` to mirror `frameTimes`' trigger-mode test, and it makes the `'frames'` SettleSpec inherit the exposure channel's delay (or `inf`). The two copies already disagree. `_ExposureEdges`' docstring says it "uses CameraTaskResult.frameTimes()' edge rule", with an off-edge meaning a fall of more than 0.5. In fact `frameTimes` takes off-edges with `exd < 0.5`, which matches every flat sample. Today that does no harm, because `offTimes` only feeds `txLen`/`expLen` and neither changes `times`. Still, it shows the two rules must be kept in sync by hand, and the docstring's claim is false. Meanwhile the only partial-result consumer of camera results in the tree is `CameraTaskGui.handlePartialResult`/`_showLiveImage` (taskGUI.py:118–133). It shows `frames[-1].data()` and never calls `frameTimes()`. Frame *pixels* are final as soon as a frame arrives. Only the times wait on the DAQ. So the dock's live image lags by the exposure channel's settle delay, and the reason is a property it does not read.
- **Importance:** 3. It adds a duplicated, already-divergent algorithm and a lag for the only current consumer. The guarantee may matter to future analysis modules, but nothing relies on it now.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Weaken the premise: settle frames on arrival (pixels are final), and report frame times as not yet precise until exposure settles (for example `frameTimes()` returns `precise=False` for a result that is not complete). Delete `_ExposureEdges` and `_preciseTimingApplies`. `'frames'` becomes `SettleSpec(0.0, ...)` except for fixed-count acquisitions.
  - **F1.2** If final times are a hard requirement, derive the settled count from the same edge code `frameTimes` uses (factor the on/off detection out of `_computeFrameTimes` and run it on the settled prefix) instead of keeping a parallel incremental copy. At minimum, correct the `_ExposureEdges` docstring.

### F2. "The partial result is the final result" (same object, filled in place) costs the camera a mutable, cross-thread result, and the camera's own fallback breaks the contract quietly

- **Where:** acq4/devices/Camera/Camera.py:764–791 (`getResult`), 793–816 (`partialResult`), 913–962 (`complete=` flag, `_clearCaches`, `_updatePartial`, `_isPrefixOf`, `_finish`), 1008–1010 (`frameTimes` now locks around `_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** Because the final result must be the same object as the partial, `CameraTaskResult` changes from a value built once into an object that is mutated across threads. That brings a `complete` constructor flag, an empty placeholder created on the reader thread, cache invalidation on every update (`_clearCaches`), a prefix-identity check (`_isPrefixOf`), a separate finish path (`_finish`), a task-level `_partialLock` plus `_resultComplete`, and locking moved into `frameTimes`/`asArray`. The stated intent makes this contract strict: "`getResult()` logs and raises instead of returning a different object". The camera does not honour it. When the final frames do not extend the partial, `getResult` logs a warning and returns a *new* `CameraTaskResult`. So the complexity is paid, yet consumers cannot rely on the identity guarantee. The only in-tree consumer (taskGUI.py:120) needs identity solely as part of a `(id(result), settled count)` dedup key, and `handleResult` resets its live state anyway.
- **Importance:** 3. The machinery is sizeable and spread through the class. The guarantee it exists for is relaxed at the one place it could fail, and the one consumer would work just as well without it.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Make the camera follow the stated contract: on a prefix mismatch, log and raise as the DAQ path does, so identity becomes a real guarantee worth its cost.
  - **F2.2** Or weaken the contract for the camera: `partialResult()` returns a fresh, immutable `CameraTaskResult(frames[:n], daqResult, complete=False)` snapshot, and `getResult()` builds the final object as before. That removes `_updatePartial`, `_isPrefixOf`, `_finish`, `_clearCaches` and the in-place cross-thread mutation. The dock keys on the settled count alone.

### F3. "Never block the DAQ reader" is enforced with two non-blocking lock attempts that drop a partial without telling anyone

- **Where:** acq4/devices/Camera/Camera.py:802 (`self._partialLock.acquire(blocking=False)`), 934–948 (`_updatePartial` `tryLock`)
- **Scope:** in-diff
- **Problem:** To keep the reader thread from ever waiting, `partialResult` gives up when `_partialLock` is busy, and `_updatePartial` gives up when `CameraTaskResult.lock` is held. Any consumer holding the result lock can make the camera's partials stall without any trace: `asArray()`/`asMetaArray()` concatenate every frame under that lock, and `frameTimes()` now runs under it. The dispatcher still delivers the unchanged object, and nothing reaches `Task.partialResultErrors` or the log. The intent says "a chunk listener holds the result too long" is a loud failure, but here it is silent. The DAQ side needs no such skip-on-contention path, because its buffers are written in place by the reader. That makes this a camera-only cost of combining the no-blocking premise with F2's shared mutable object.
- **Importance:** 2. Today it only means stale live frames during contention, and the final result is unaffected. It does make "every partial reaches every dock" unreliable for the camera, and the cause is not visible.
- **Action:** fix
- **Solutions:**
  - **F3.1** If F2.2 is adopted, the result lock is no longer shared with the reader, and the `tryLock` skip goes away.
  - **F3.2** Otherwise, count skipped updates and report them (for example in `Task.partialResultErrors` or the `!` report), so a stalled camera partial is visible.
