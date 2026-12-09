# Bugs review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

I traced the camera partial-result path: `CameraTask.partialResult()` -> `DAQGenericTask.partialResult()` (ResultAccumulator) -> `_settledFrameCount()` / `_ExposureEdges` -> `CameraTaskResult._updatePartial()`, and the completion path `getResult()` -> `_isPrefixOf()` / `_finish()`. Things I checked and found sound:
- The settled-frame rule matches `frameTimes()`. On-edges use the same `exd > 0.5` rule, and the triggerProtocol start-high case is handled. Every settled frame has its own pulse, so its time is `onTimes[i]` both in the partial and in the final result.
- The lock order (`_partialLock`, then the accumulator lock, then a non-blocking `result.lock`) cannot deadlock against `getResult()`.
- Settled counts never decrease.
- Fixed-count acquisitions publish no frames, which matches their `inf` SettleSpec.

### F1. Camera `getResult()` swaps in a new result object, where the intent says completion fails loudly

- **Where:** acq4/devices/Camera/Camera.py:775–785
- **Scope:** in-diff
- **Problem:** If the final frames are not an extension of the published partial frames, `getResult()` logs a warning and builds a new `CameraTaskResult`. The stated intent says "getResult() logs and raises instead of returning a different object", and the DAQ accumulator does raise. Here, a consumer that kept the partial object (a dock, an analysis module, a programmatic handler) holds an object whose `isComplete()` stays False forever and whose frames stop at the last partial. Meanwhile the task returns and stores a different object, and nothing tells the consumer it was dropped. The prefix should hold with the current `FrameAcquisitionFuture`, which only appends. So the branch is a guard against a broken invariant, and it hides the break instead of reporting it.
- **Importance:** 3 — the guarded case is rare, but it silently breaks the "partial result is the final result" contract for live consumers.
- **Action:** fix
- **Solutions:**
  - **F1.1** Log an error and raise `RuntimeError`, as `ResultAccumulator._fail()` does, instead of returning a new object.
  - **F1.2** If the fallback is wanted, also mark the stale partial object complete (or flagged as failed), so consumers waiting on `isComplete()` are not left waiting.

### F2. `getResult()` can block without limit on `result.lock` while it holds `_partialLock`

- **Where:** acq4/devices/Camera/Camera.py:775–785, 954–961
- **Scope:** in-diff
- **Problem:** `_finish()` takes `self.lock` with a blocking `with`, and the caller holds `_partialLock`. Partial results now hand the result object to consumers on other threads while the task runs. Any of them calling `asArray()`, `asMetaArray()` or `frameTimes()` holds `result.lock`; concatenating a large frame stack can take a while. `getResult()` then waits for as long as that consumer holds the lock, with no timeout and no error. The DAQ side bounds the same situation with `_FINISH_LOCK_TIMEOUT` and raises, per the intent ("a chunk listener holds the result too long -> getResult() logs and raises"). The camera has no such bound.
- **Importance:** 2 — it needs a slow or stuck consumer, but the effect is a silent hang at the end of the task, which is the failure the DAQ path was designed to avoid.
- **Action:** fix
- **Solutions:**
  - **F2.1** Acquire `result.lock` with a timeout in `_finish()`, and log and raise on failure, as `ResultAccumulator._finish()` does.

### F3. Partial `frameTimes()` with one settled pulse emits numpy "Mean of empty slice" warnings

- **Where:** acq4/devices/Camera/Camera.py:1048–1055 (reached via `CameraTaskResult` partials at 919–947)
- **Scope:** outside-diff
- **Problem:** In precise-timing mode, early partials often hold exactly one complete exposure pulse. On such a partial, `frameTimes()` / `asMetaArray()` compute `expLen = (offTimes[1:len(onTimes)] - onTimes[1:len(offTimes)]).mean()` over an empty slice, which raises `RuntimeWarning` (both "Mean of empty slice" and "invalid value encountered"). `expLen` and `txLen` are never used. Before this change the code ran once, on the final result, and only with a single frame. Now any partial consumer that asks for frame times (an `AnalysisModule.newPartialFrame` handler, a programmatic handler) sets it off on almost every precise-timing run. The camera dock itself only calls `frames()` on partials.
- **Importance:** 2 — noisy warnings in consumers and test output; the frame times themselves are correct.
- **Action:** fix
- **Solutions:**
  - **F3.1** Remove the unused `txLen` / `expLen` computations, or skip them when the slices are empty.

### F4. The `_ExposureEdges` docstring says it uses `frameTimes()`' edge rule, but the off-edge rule differs

- **Where:** acq4/devices/Camera/Camera.py:868–870, 895; compare 1048
- **Scope:** in-diff
- **Problem:** The docstring says off-edges follow `frameTimes()`' rule ("less by more than 0.5"). `frameTimes()` actually uses `exd < 0.5`, which counts every sample that is not rising (an existing bug in its unused `offTimes`). `_ExposureEdges` uses `< -0.5`. The behaviour is fine, because off-edges never affect frame times. But the comment claims an equivalence that does not hold, and someone who later "fixes" one rule to match the other on the strength of this docstring could change which frames are settled.
- **Importance:** 2 — a false rationale in a comment, next to a subtle invariant.
- **Action:** fix
- **Solutions:**
  - **F4.1** Reword the docstring: on-edges match `frameTimes()`; the off-edge is only used to mark a pulse as complete.
