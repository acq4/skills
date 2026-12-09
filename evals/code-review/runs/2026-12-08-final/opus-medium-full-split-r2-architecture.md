# Architecture review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

### F1. Frame settlement re-implements frameTimes()' timing rules in a second, already-diverged copy

- **Where:** acq4/devices/Camera/Camera.py:831–851 (`_preciseTimingApplies`, `_settledFrameCount`), 865–903 (`_ExposureEdges`), 1012–1081 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** Whether a frame is "settled" (its time is final) depends on how `CameraTaskResult._computeFrameTimes` derives times. Instead of the result answering that from its own computation, `CameraTask` carries a parallel model of it. `_preciseTimingApplies` copies the trigger-mode branch condition from `_computeFrameTimes` (lines 1058–1060). `_ExposureEdges` copies its edge detection incrementally. The two copies already disagree. The `_ExposureEdges` docstring says it uses frameTimes()' rule, with an off-edge meaning "less by more than 0.5", and `update` uses `exd < -0.5`. `_computeFrameTimes` uses `exd < 0.5` (line 1048), which counts every flat sample as an off-edge. This is the opposite of the DAQ side, where "one incremental computation produces both the partial and the final result". For the camera, the claim that settled frames are final rests on an invariant between two pieces of code with nothing that ties them together. The task also keeps the edge state (`_exposureEdges`, with a row index cached from the first daqResult), but the result object owns the timing logic. Anyone who changes frame timing has to know about a second copy in a different class. If they miss it, the partial result can publish frame times that the final result rewrites, and no check catches it (see F2).
- **Importance:** 4 — the "settled means final" guarantee for cameras depends on two diverged copies of one rule, held in different classes
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the edge detection and the precise-timing decision into `CameraTaskResult`. One incremental edge scanner, owned by the result, feeds both `_computeFrameTimes` and the settled-frame count, the same way the DAQ result accumulator serves both. `CameraTask` then only asks the result how many frames are settled.
  - **F1.2** At minimum, have `_computeFrameTimes` and `_ExposureEdges` share one helper for the edge rule and the trigger-mode predicate. Fix the docstring, or the threshold, so they actually match.

### F2. On a mismatch, camera getResult() warns and returns a different object; DAQ devices raise

- **Where:** acq4/devices/Camera/Camera.py:775–785
- **Scope:** in-diff
- **Problem:** The stated contract says a mismatch between published settled data and the final data makes `getResult()` log and raise "instead of returning a different object". `DAQGenericTask` follows it: `ResultAccumulator` raises `RuntimeError` ("differs from its published settled values"). `CameraTask.getResult` logs a warning and builds a fresh `CameraTaskResult`. Docks and analysis modules still hold the partial object, which never reaches `isComplete()` and keeps whatever frames it last published. The check is also narrower than the DAQ one. `_isPrefixOf` compares only Frame identity, not the published frame times (which is where F1's drift would show up), and nothing reacts to a chunk listener holding `result.lock` too long. Code that consumes partial results now has to handle different failure behaviour depending on the device type. The fallback also hides the very bug the contract is designed to surface.
- **Importance:** 4 — inconsistent with the cross-device contract the PR states, and it hides divergence instead of reporting it
- **Action:** fix
- **Solutions:**
  - **F2.1** Raise, matching `ResultAccumulator`: log the mismatch and raise `RuntimeError`. Keep the warn-and-replace path out.
  - **F2.2** If replacing the object is deliberate for cameras, say so in the `DeviceTask.partialResult`/`getResult` contract and mark the abandoned partial so its holders can tell it was superseded.

### F3. Three layers of try-acquire locking let a consumer silently stall camera settlement

- **Where:** acq4/devices/Camera/Camera.py:631, 793–816, 933–946, 954–961
- **Scope:** in-diff
- **Problem:** `partialResult` try-acquires `_partialLock` and returns the stale object if it can't get it. `_updatePartial` then try-locks `result.lock` and skips the update if any consumer holds it, for example a dock calling `asMetaArray()` or `frameTimes()`, both of which take that lock. Producer and consumers share one lock, so how fresh a partial is depends on what consumers happen to be doing, and when an update is skipped nothing reports it. `getResult` then holds `_partialLock` while blocking on `result.lock` in `_finish`. So a consumer that holds the result lock delays task completion, and unlike the DAQ path ("a chunk listener holds the result too long" raises) nothing detects it. `SettlementMixin` also documents that producers call `_setSettled` "from any one thread". Here it is called from both the reader thread and the getResult thread, which is safe only because of `_partialLock`, a constraint the mixin's contract does not mention. Anyone changing the result's locking has to reason about all three locks at once.
- **Importance:** 3 — synchronisation machinery whose failure modes are silent and differ from the DAQ path
- **Action:** fix
- **Solutions:**
  - **F3.1** Give producer state its own lock, separate from the consumer-facing `result.lock`: swap in an immutable snapshot (frames tuple plus settled count) under a short internal lock, so consumers never block or skip the producer.
  - **F3.2** Update the `SettlementMixin` docstring to allow producers on several threads as long as they are serialized externally, or route all `_setSettled` calls through one thread.

### F4. partialResult probes the future for peekAtResult with getattr, when fixedFrameCount already says which kind it is

- **Where:** acq4/devices/Camera/Camera.py:809–811, 821–822
- **Scope:** in-diff
- **Problem:** `settleSpecs` decides fixed-count behaviour from `self.fixedFrameCount`. `partialResult` decides the same thing by duck-typing `self._future` (`FrameAcquisitionFuture` against the plain `asynch` future). That ties the camera task to which concrete future classes happen to have `peekAtResult`. If the fixed-count path ever gains a future with a `peekAtResult`, or the streaming future renames it, `partialResult` silently changes behaviour while `settleSpecs` still reports `inf`.
- **Importance:** 2 — easy to make consistent
- **Action:** fix
- **Solutions:**
  - **F4.1** Branch on `self.fixedFrameCount is not None` (return no frames), and call `self._future.peekAtResult()` directly otherwise.
