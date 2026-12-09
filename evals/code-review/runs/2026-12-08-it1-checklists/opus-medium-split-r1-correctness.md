# Correctness review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Things I checked and found sound: the `_ExposureEdges` incremental edge rule matches `frameTimes()` for on-edges, including the `triggerProtocol` / sample-0 case and pulses that straddle a chunk boundary. A settled frame count of `min(arrived, completePulses)` means every published frame time comes from `onTimes[:n]`, so it equals the final time, and the zero-filled unsettled tail of the DAQ result cannot add earlier on-edges. `peekAtResult()` returns the same `Frame` objects that `wait()` resolves with, so `_isPrefixOf` holds in normal runs. The two locks never wait on each other: the reader uses only `acquire(blocking=False)` / `tryLock`, and `getResult` holds `_partialLock` then `result.lock`, while consumers take only `result.lock`. Settled counts only go up.

### F1. When the final frames don't extend the partial, getResult only warns and returns a different object

- **Where:** acq4/devices/Camera/Camera.py:774–785 (`getResult`), 951–954 (`_isPrefixOf`)
- **Scope:** in-diff
- **Problem:** The stated intent says two things. First, that "the partial result *is* the final result". Second, that when settled values or layout disagree with the final data, `getResult()` "logs and raises instead of returning a different object". The DAQ side does this: `resultAccumulator._fail` logs and raises `RuntimeError`. The camera does not. It logs a warning, builds a new `CameraTaskResult`, and returns it. Every dock, analysis module or handler that kept the partial object then holds an object that never completes: `isComplete()` stays False and its frames stay stale. Nothing reports this beyond the warning. The check also covers only frame identity. It never compares the settled frames' published `frameTimes()` with the final ones, although frame times are the part this PR's settle rule exists to protect. The new-object path is tested on purpose (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`), so this looks like a deliberate choice that disagrees with the description, not an oversight.
- **Importance:** 3 — the failure mode that the PR says is loud is quiet for cameras, and consumers keep holding a dead object.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Make it match the DAQ behaviour: log an error and raise. Optionally, before `_finish`, also check that the settled frames' times equal the final times.
  - **F1.2** Keep the current behaviour, and change the PR description and docstring to say that cameras fall back to a new object. Also mark the old partial object somehow, so its holders can tell it is dead.

### F2. Calling frameTimes() on an early partial emits numpy RuntimeWarnings

- **Where:** acq4/devices/Camera/Camera.py:1053–1075 (`_computeFrameTimes`: `expLen`, `framePeriod`)
- **Scope:** in-diff
- **Problem:** On the precise-timing path, a partial with exactly one settled frame normally also has one on-edge: the second pulse has not risen yet, and the zero-filled unsettled tail adds none. In that state, `expLen = (offTimes[1:1] - onTimes[1:...]).mean()` warns "Mean of empty slice". Then `framePeriod = (times[-1] - times[0]) / (len(times) - 1)` divides 0.0 by 0 and warns "invalid value encountered in scalar divide". I confirmed both warnings with the same expressions in numpy. Before this change, the code reached this state only for a whole recording with a single pulse. With partials it happens routinely, on the first partial of any triggered acquisition whose frame period is longer than the update interval, whenever a consumer calls `frameTimes()` or `asMetaArray()` on the partial. The returned times are still correct: `txLen` and `expLen` are never used, and `framePeriod` only matters when there are more frames than on-edges. So the cost is noise in logs and test output, plus a trap for anyone running with warnings as errors.
- **Importance:** 2 — wrong-looking warnings in a routine path; the values are unaffected.
- **Action:** fix
- **Solutions:**
  - **F2.1** Skip the unused `txLen`/`expLen` averages. Compute `framePeriod` only when `len(onTimes) < len(times)`, which is the only case that uses it.
