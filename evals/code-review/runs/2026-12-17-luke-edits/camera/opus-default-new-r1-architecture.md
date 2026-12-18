# Architecture review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: architecture. Scope: `acq4/devices/Camera/Camera.py`. I read callers and callees for context: `DAQGeneric.py`, `resultAccumulator.py`, `partial_results.py`, `Manager.Task.emitPartialResults`, `NiDAQ._onChunk`, the camera `taskGUI.py`, and `TaskRunner.handlePartialFrame`.

### F1. The camera builds its partial/final result with its own lifecycle, and its failure policy contradicts the DAQ one and the stated intent

- **Where:** acq4/devices/Camera/Camera.py:629–632, 764–791, 793–816, 913–962
- **Scope:** in-diff
- **Problem:** For DAQ devices, building a result that is "the same object during and after the run" has one owner, `ResultAccumulator`. It has a reset per run (`configure()`), a lock that serializes `getResult()` (`_finishLock`), a bounded wait on chunk listeners (`_FINISH_LOCK_TIMEOUT`), and a loud policy: if the result cannot be completed as the published object, it logs an error and raises `RuntimeError`. `CameraTask`, which subclasses `DAQGenericTask`, builds a second copy of that machinery by hand, spread over two classes:
  - In the task: `resultObj`, `_resultComplete`, `_partialLock` (a non-blocking try that drops the update), and `_exposureEdges`.
  - In the result: `complete=False`, `_updatePartial` (`tryLock`, which drops the update), `_isPrefixOf` and `_finish`.

  The two copies follow different rules:
  - **Mismatch:** when the final frames do not extend the published ones, the camera logs a *warning* and returns a *new* object (lines 776–781). The DAQ accumulator raises instead. The PR description says "`getResult()` logs and raises instead of returning a different object". AGENTS.md says not to turn a failure into a plausible-looking result. Any dock or analysis module that kept the partial object silently holds a different result from the stored one. The branch is also unreachable when the code works: `FrameAcquisitionFuture` resolves with the same `_frames` list that `peekAtResult()` copies. So it is a fallback for a state that only a bug can create, and it hides that bug.
  - **Waiting:** `_finish` waits on `result.lock` with no timeout. The DAQ side gives up after 2 s and reports it.
  - **Serializing `getResult()`:** the camera has no finish lock, so two `getResult()` calls can both run the stop/restart sequence.
  - **Reset:** the camera's partial state is set only in `__init__`, not in `configure()`. `DAQGenericTask.configure()` resets the parent's accumulator "for a new run", but on a reused task the camera keeps returning the first run's completed result and keeps a stale `_exposureEdges` scan position. TestPulse notes "Can't reuse tasks yet", so this matters only once tasks are reused.

  Cost: anyone who changes the partial-result contract (a new failure policy, a reset rule, timeouts) has to find and change two different implementations. Camera users get weaker guarantees than the PR promises.
- **Importance:** 4 — a second mechanism for the same job that drops the "loud failure" guarantee the intent promises and breaks the AGENTS.md rule against plausible-looking fallbacks.
- **Action:** fix
- **Solutions:**
  - **F1.1** Remove the fallback. If the final frames are not an extension of the published ones, log an error and raise, as `ResultAccumulator._fail` does. Move the camera's partial state into one small owner (or reuse the accumulator's pattern) that has `reset()` called from `configure()`, a finish lock, and a bounded wait. Then `CameraTask` only supplies "frames arrived" and "frames settled".
  - **F1.2** At minimum, replace the warn-and-replace branch with a raise, and reset `resultObj`/`_resultComplete`/`_exposureEdges` in `configure()`. This keeps the duplication but restores the policy. It is worse than F1.1 because the two lifecycles can still drift apart.

### F2. A live, in-place-mutated result shared across three threads needs two drop-on-contention locks and ties consumers' reads to producer updates

- **Where:** acq4/devices/Camera/Camera.py:631, 793–816, 933–962, 967–1012; consumers: acq4/devices/Camera/taskGUI.py:117–134, acq4/modules/TaskRunner/TaskRunner.py:908–924
- **Scope:** in-diff
- **Problem:** The same `CameraTaskResult` is used by three threads:
  - DAQ reader threads, via `Task.emitPartialResults` → `partialResult()` → `_updatePartial`, swap `_frames`, the `_daqResult` reference, caches and settlement.
  - The GUI thread reads it later through a queued signal (`frames()`, `settlement()`, `daqResult()`, and possibly `asArray`/`asMetaArray`/`frameTimes`).
  - The thread that calls `getResult()` runs `_finish`.

  This needs `_partialLock` (non-blocking, a contended update is skipped) plus `result.lock`. `result.lock` is the *consumer's* cache lock and is now also the producer's lock, acquired with `tryLock`, so the update is skipped. As a result:
  - A consumer computing `asMetaArray()` (concatenating every frame) on the GUI thread silently freezes `settlement()['frames']` until the next DAQ chunk.
  - `_finish` blocks behind that consumer, with no timeout.
  - `info()` reads `_frames` and `_frameTimesPrecise` without the lock, so it can pair new frames with a flag that was cleared or computed for the old ones.
  - `SettlementMixin` documents "producers call `_setSettled`/`_setComplete` from any one thread", but the camera calls them from reader threads and from the `getResult()` thread. Locks serialize these calls, but the code breaks the documented contract.

  For the camera, the in-place mutation is not needed. Frames only grow, `Frame` objects are immutable, and the DAQ result's settled values never change. A partial could be an immutable snapshot (the settled frame list plus the DAQ result reference) at almost no cost. The shared object exists only to meet the PR's own contract that "the partial result *is* the final result". Nothing in the camera consumers needs identity: the dock uses `id(result)` only to dedupe repaints.

  Cost: every future change to `CameraTaskResult` (new cached fields, new accessors) has to reason about writers on a foreign thread and about updates dropped under lock. Bugs here are intermittent and get past the unit tests.
- **Importance:** 3 — concurrency machinery whose only justification is a self-imposed identity contract. It works today, but it is the most expensive kind of coupling to keep up.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Weaken the contract for the camera. Each partial is a fresh, immutable `CameraTaskResult(complete=False)` over `arrived[:n]` and the current DAQ result, and `getResult()` builds the final object as before. This removes `_partialLock`, `_updatePartial`, `_isPrefixOf`, `_finish`, `_clearCaches` and the warn-and-replace branch (F1), and leaves `result.lock` as a consumer-only cache lock. Consumers that need completion use `handleResult`, as they already do.
  - **F2.2** Keep identity, but make the producer side single-owner. Only the thread that calls `getResult()` mutates the object, and reader threads hand settled-frame counts over through a queue or atomic integer. Consumers then read `frames()[:settled]` from an append-only list. This is worse than F2.1 because the result stays mutable while consumers read it.

### F3. Frame settlement restates `frameTimes()`'s timing rules in another class, and nothing checks that the copy agrees with the original

- **Where:** acq4/devices/Camera/Camera.py:831–862 (`_preciseTimingApplies`, `_settledFrameCount`), 865–903 (`_ExposureEdges`), 1012–1090 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** Whether a frame's time is final depends entirely on `CameraTaskResult._computeFrameTimes`: which trigger configuration uses the exposure channel, the edge thresholds, and the `triggerProtocol` first-sample rule. `CameraTask` re-encodes each of these:
  - `_preciseTimingApplies` duplicates the `triggerMode`/`triggerProtocol` test.
  - `_ExposureEdges` re-implements edge detection, and its docstring says it "uses CameraTaskResult.frameTimes()' edge rule".

  The copies have already diverged. `_ExposureEdges` treats an off-edge as `exd < -0.5`, while `_computeFrameTimes` uses `exd < 0.5` (line 1048). The divergence happens not to affect the times that are published, but the claim of "the same rule" is already false. The DAQ path has a loud check (`_sameValues`) that published settled values equal the final ones. The camera has none: `getResult()` compares only frame identity, never the frame times that consumers saw. Cost: whoever next changes `frameTimes()` (for example, to fix that off-edge threshold, or to handle `Normal` trigger mode) can silently break "settled means final" for cameras, and no test or runtime check will notice.
- **Importance:** 3 — the guarantee rests on duplicated knowledge kept in two classes with no runtime check.
- **Action:** fix
- **Solutions:**
  - **F3.1** Make the result own both parts. Have one function compute the frame times from the exposure data *and* report how many frames have determined times, so `_settledFrameCount` calls it on the settled DAQ prefix. Then a rule change updates both together. If the per-chunk cost matters, the function can keep its incremental scan state.
  - **F3.2** Keep the incremental scanner, but move it and the trigger predicate next to `_computeFrameTimes` and have both use them, so there is a single edge rule. This is weaker than F3.1 because the "which frames are final" decision still sits apart from the time computation.

### F4. `partialResult()` uses duck typing on the future's type to learn something the task already knows

- **Where:** acq4/devices/Camera/Camera.py:809–811, 818–823
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` works out "fixed-count acquisition" from which future class happens to back `_future` (`asynch(...)` for a fixed count, `FrameAcquisitionFuture` otherwise). `settleSpecs()` decides the same fact from `self.fixedFrameCount`. If the fixed-count path ever returns a future that has `peekAtResult` (or the continuous path stops having one), partials change behaviour silently, and the report from `settleSpecs()` no longer matches.
- **Importance:** 2 — small coupling to another class's type, with an obvious fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Branch on `self.fixedFrameCount is not None`, the same predicate `settleSpecs()` uses, and call `self._future.peekAtResult()` directly otherwise.
