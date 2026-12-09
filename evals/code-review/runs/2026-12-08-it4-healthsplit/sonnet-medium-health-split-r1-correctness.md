# Correctness review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

Method: I read the diff and the surrounding code. I did not run the tests. I traced these paths:
- `CameraTask.partialResult`, `getResult` and `_settledFrameCount`
- `_ExposureEdges` against the unchanged `frameTimes` edge rule
- locking between the DAQ reader thread, GUI threads and `getResult`
- `peekAtResult` on the frame-acquisition future
- the `np.empty` buffers behind the partial DAQ result

I found no defect that makes a settled frame time differ from its final value. Details:
- Settled frames are capped at the number of completed exposure pulses, and `frameTimes` assigns `onTimes[:n]` to the first n frames. Those entries come from settled samples, so partial and final times agree.
- The `_preciseTimingApplies` condition matches the branch conditions in `frameTimes`.
- The lock order is safe. `getResult` takes `_partialLock` and then `result.lock`. The reader only calls `tryLock` on `result.lock` and a non-blocking acquire on `_partialLock`, so it cannot deadlock.
- Real `peekAtResult` returns the same Frame objects the final list holds, so `_isPrefixOf` holds in practice.
- The fixed-frame-count future has no `peekAtResult`, so it yields no partial frames, as the spec says.

The findings below are minor.

### F1. Mid-run `frameTimes()` reads the unsettled tail of the exposure row

- **Where:** acq4/devices/Camera/Camera.py:1012-1060 (`_computeFrameTimes`), reading the DAQ result that the accumulator allocates with `np.empty` (acq4/devices/NiDAQ/accumulator.py:82, 120, 132)
- **Scope:** in-diff
- **Problem:** While the task runs, `_computeFrameTimes` takes the whole exposure row, including samples past `settlement()['exposure']`. Those samples are uninitialised memory and are still being written by the reader thread.
  - The garbage can only add on-edges after the settled ones, so the first n `onTimes` stay correct. This is why final and partial times still agree.
  - `astype(np.int32)` on NaN or inf garbage can emit "invalid value in cast" RuntimeWarnings.
  - `txLen` and `expLen` are computed on that garbage and then never used.
  - Correctness therefore relies on an ordering argument that nothing in the code states. A later change that uses `offTimes`, `framePeriod` or `len(onTimes)` would silently consume garbage.
- **Importance:** 2. Output is currently right; the exposure is spurious warnings and fragility.
- **Action:** fix
- **Solutions:**
  - **F1.1** In `_computeFrameTimes`, slice the exposure row to `settlement()['exposure']` while `isComplete()` is False.
  - **F1.2** Delete the unused `txLen`/`expLen` computation.

### F2. A non-extending final frame list returns a new object, contrary to the stated "loud failure" contract

- **Where:** acq4/devices/Camera/Camera.py:776-781
- **Scope:** in-diff
- **Problem:** The intent says that on disagreement between the partial and the final data, `getResult()` logs and raises instead of returning a different object. Here the camera path logs a warning and returns a fresh `CameraTaskResult`, so any consumer still holding the partial object keeps stale frames. The path looks unreachable with the append-only frame future, and a test covers it as intended behaviour (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`). The code and the stated contract disagree.
- **Importance:** 2. The path is practically unreachable; the issue is inconsistency.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Raise, as the DAQ path does.
  - **F2.2** Keep the fallback and correct the documented contract.

### F3. `validFrames` is missing for an empty result, and the docstring misstates the off-edge rule

- **Where:** acq4/devices/Camera/Camera.py:970-978 (`info`), 868-872 (`_ExposureEdges` docstring)
- **Scope:** in-diff
- **Problem:** The intent says every result records `validFrames`, but `info()` returns `{}` when there are no frames, so a zero-frame partial or final result carries no `validFrames`. Separately, the `_ExposureEdges` docstring says it uses `frameTimes()`' off-edge rule (a drop of more than 0.5). `frameTimes` actually uses `exd < 0.5`, which matches nearly every non-rising sample. This does not affect times, because off-times are unused, but it is a false statement in a comment.
- **Importance:** 1
- **Action:** fix
- **Solutions:**
  - **F3.1** Return `{"validFrames": 0}` for an empty result, or document the omission.
  - **F3.2** Reword the docstring to say only the on-edge rule is shared.
