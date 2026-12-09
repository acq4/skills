# Premises review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: the requirements and contracts that force the most complexity into the camera part of this change, and whether each one is worth what it costs.

### F1. Making the camera's partial result the same object as its final result costs a lot and gets nothing back

- **Where:** acq4/devices/Camera/Camera.py:629–632, 764–816, 906–962
- **Scope:** in-diff
- **Problem:** The intent says "the partial result *is* the final result". For DAQ results that rule makes sense: the `TaskResultArray` buffer is filled in place, so keeping one object means no copy. A `CameraTaskResult` has no such buffer. It is a list of shared `Frame` references plus a pointer to the DAQ result, so a fresh `CameraTaskResult(self, arrived[:n], daqResult, complete=False)` on each partial costs one list slice. Keeping one object is what forces most of the new code:
  - the `_resultComplete` flag and its double checks;
  - `_partialLock`, taken non-blocking, plus the `tryLock` in `_updatePartial`. Because of these, a partial can silently skip its update and report stale settlement when a consumer holds `result.lock`, for example while running `asArray()`/`asMetaArray()` on the partial.
  - `_updatePartial`, `_finish`, `_clearCaches`, `_isPrefixOf` and the `complete=` constructor flag.

  It also changes `CameraTaskResult` from immutable after construction to mutable while consumers hold it. Each method takes the lock, but nothing ties two calls together: `frames()` followed by `frameTimes()` on the GUI thread can see different frame counts. The only consumer, `taskGUI.handlePartialResult`, uses the object for an `id()`-plus-count dedupe key and a `frames()[-1]` read, and neither needs identity. Its `_showLiveImage` reads the result on the GUI thread after the handler has returned, which `Manager.Task.addPartialResultHandler`'s "only until fn returns" forbids. It is safe today only because frames are append-only. Identity is mainly what the tests check (`final is res`).
- **Importance:** 4. The rule triples the state machine in the camera task and makes a value type mutable, yet buys no copy saving and no consumer depends on it.
- **Action:** ask_human. Identity is part of the stated API (`Manager.Task.addPartialResultHandler` docstring and the PR description), so dropping it for cameras means narrowing that contract.
- **Solutions:**
  - **F1.1** For cameras, change the contract to "each partial is a snapshot of settled frames; `getResult()` returns the completed result". `partialResult()` then builds a new `complete=False` `CameraTaskResult` each call, and `getResult()` goes back to building one at the end. `_partialLock`, `_resultComplete`, `_updatePartial`, `_finish`, `_isPrefixOf` and `tryLock` all go away. `_exposureEdges` needs no lock, because `emitPartialResults` already serializes calls.
  - **F1.2** If identity stays, at least make `_partialLock` a blocking acquire. `getResult()` holds it only briefly and never while waiting on the camera, so the non-blocking path saves nothing and lets a partial silently go stale.

### F2. The camera breaks the "fail loudly" rule: a mismatch logs a warning and returns a different object

- **Where:** acq4/devices/Camera/Camera.py:775–785
- **Scope:** in-diff
- **Problem:** The intent says that when final data disagrees with what partials published, `getResult()` "logs and raises instead of returning a different object". `ResultAccumulator.getResult` does raise (acq4/devices/DAQGeneric/resultAccumulator.py:164–175). When the final frames don't extend the published ones, `CameraTask.getResult()` logs a warning and returns a new object instead. So the camera pays the full cost of the identity rule (F1) and still doesn't keep it. A consumer that kept the partial and waits for `isComplete()` waits forever, because the old object is never completed. A consumer that trusted the published frames is never told they were wrong. The branch also looks unreachable: `peekAtResult()` copies the future's own `_frames` list, and `stopWhen` only appends to it. That makes it defensive code which contradicts the policy it defends.
- **Importance:** 3. The camera and DAQ devices follow different failure contracts for the same API, on a path that is probably dead.
- **Action:** fix
- **Solutions:**
  - **F2.1** Raise, as `ResultAccumulator` does, so the camera follows the same "loud failure" contract.
  - **F2.2** If F1.1 is taken, drop the check: with no identity promise there is nothing to break.

### F3. Settling frames by exposure timing copies `frameTimes()`'s edge rule, incrementally, and the copy is not exact

- **Where:** acq4/devices/Camera/Camera.py:831–849, 865–903, 1036–1050
- **Scope:** in-diff
- **Problem:** "A frame is settled only once the exposure data explaining its timing has settled" is a sound requirement. The way it is met costs more than it needs to:
  - `_preciseTimingApplies` repeats the branch condition of `_computeFrameTimes`.
  - `_ExposureEdges`, about 40 lines with a carried `_last` sample and two code paths for the first and later chunks, rebuilds the edge detection incrementally.
  - Nothing ties the two together. The docstring says `_ExposureEdges` "uses CameraTaskResult.frameTimes()' edge rule", but it does not. `frameTimes()` marks off-edges with `exd < 0.5` (line 1048), which is every non-rising sample. `_ExposureEdges` uses `exd < -0.5`. So the stated equivalence is already false, and a later fix to either copy will silently break the other.

  Two parts of the premise are stronger than they need to be:
  - **Waiting for the off-edge.** In the precise path, frame k's final time is just `onTimes[k]`. Off-edges feed only `txLen`/`expLen`, which are never used. An on-edge is final as soon as its sample and the one before it have settled. Requiring a later off-edge (`completePulses`) adds one exposure length of lag that `settleSpecs()` does not report: it gives `frames` the exposure channel's delay.
  - **Scanning incrementally.** No "compute once" rule applies to cameras. A stateless scan of the settled exposure prefix on each partial (about 100k int samples for 10 s at 10 kHz) is cheap at 20 Hz.
- **Importance:** 3. A second copy of the timing rule must be kept in step by hand and already differs in one rule. Its extra strictness adds lag that is never reported.
- **Action:** fix
- **Solutions:**
  - **F3.1** Pull the on-edge detection (int32 cast, `> 0.5` diff, `triggerProtocol` start-high rule) into one helper used by both `_computeFrameTimes` and settlement. Count settled frames as `min(nArrived, len(onEdges(settled prefix)))`, and delete `_ExposureEdges`.
  - **F3.2** If the off-edge wait is meant as a glitch guard, say so in a comment and add the exposure length to the `frames` `SettleSpec` delay/reason, so the TaskRunner's lag report is honest.

### F4. `validFrames` is stored in every camera result but is always `len(frames)`

- **Where:** acq4/devices/Camera/Camera.py:967–977
- **Scope:** in-diff
- **Problem:** "Every result records `validFrames`" copies the DAQ rule. There it is needed: the array is preallocated to `nPts` and only a prefix holds data. A `CameraTaskResult` holds only settled frames, so `validFrames == len(frames) == asArray().shape[0]` always holds, for partials and finals, and for any future early stop too. The key adds nothing, yet it is written into every stored camera `.ma` file's info from now on, and the legacy-oracle tests have to pop it.
- **Importance:** 2. The cost is small but permanent (stored file format), and the key carries no information.
- **Action:** ask_human. It is part of the stated cross-device metadata convention.
- **Solutions:**
  - **F4.1** Drop `validFrames` from `CameraTaskResult.info()`, and in the intent's metadata convention, note that camera frame counts come from the array shape.
