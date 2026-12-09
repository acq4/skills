# Correctness review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

What the change has to do in this file: while the DAQ runs, `CameraTask.partialResult()` returns the same `CameraTaskResult` that `getResult()` will later return. Frames count as settled only once their times are final. In precise-timing mode that means once the exposure pulse that explains each frame has fully settled. A settled frame's time and data must equal the final ones.

What I checked and found sound:
- Frames are a prefix of the final list. `FrameAcquisitionFuture._frames` only ever grows, and `peekAtResult()` returns a copy of a prefix of it.
- Precise frame times: frame i gets `onTimes[i]`. Rising edges later in the trace never move earlier ones, and `n <= completePulses <= len(onTimes)`. So each settled frame's time is its final time, including when the unsettled tail of the zero-filled DAQ buffer is present.
- `_ExposureEdges` follows the same edge rule as `frameTimes()`: the same `+1` index offset, the same `startsHigh` rule, and the same int32 cast. It also gets chunk boundaries right, because it carries the previous sample over.
- `_preciseTimingApplies()` matches the branch condition in `frameTimes()`.
- Locks: getResult holds `_partialLock` and then takes `result.lock`. Consumers never take `_partialLock`, so these cannot deadlock. The reader never blocks, because `_partialLock` is acquired non-blocking and `result.lock` uses `tryLock`.
- `settleSpecs()` is called only after configure, so `bufferedChannels` is filled in by then.

### F1. getResult() quietly returns a different object when the final frames do not extend the partial

- **Where:** acq4/devices/Camera/Camera.py:774–785
- **Scope:** in-diff
- **Problem:** The PR's stated contract is "Loud failures": if settled values disagree with the final data, getResult() "logs and raises instead of returning a different object". `ResultAccumulator` does that for DAQ data. The camera instead logs a warning, builds a new `CameraTaskResult` and returns it, and a test (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`) locks this in. Anyone holding the partial object (docks, analysis modules, programmatic handlers) keeps an object whose `isComplete()` stays False forever, and whose published "settled" frames were never final. That breaks "settled means final" without raising. It is unlikely to happen today, because the future only appends. Still, it is the very case the guard exists for, and the camera handles it the opposite way from the rest of the design.
- **Importance:** 2 — goes against the stated invariant, but the trigger is close to impossible with the current future.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Log an error and raise RuntimeError, as `ResultAccumulator._fail` does, and update the test to match.
  - **F1.2** If falling back to a new object is intended for cameras, state that exception in the PR and in the getResult docstring.

### F2. frameTimes()/asMetaArray() on early partials raise numpy RuntimeWarnings

- **Where:** acq4/devices/Camera/Camera.py:1040–1075 (`_computeFrameTimes`); the warnings are suppressed in acq4/devices/Camera/tests/test_camera_partial_results.py:23–28
- **Problem:** In precise mode the first partials have 1 settled frame and only 1 rising edge:
  - `expLen = (offTimes[1:len(onTimes)] - onTimes[1:len(offTimes)]).mean()` takes the mean of an empty slice ("Mean of empty slice").
  - `framePeriod = (times[-1] - times[0]) / (len(times) - 1)` divides 0.0 by 0 ("invalid value encountered").

  Normal mode with an exposure channel and `<= 1` on-edges hits the same `expLen` warning. In final results this needed a one-pulse acquisition. With partials it happens near the start of almost every precise run, whenever a consumer (analysis module, programmatic handler) calls `frameTimes()` or `asMetaArray()` on a partial. The values are unused (`txLen` and `expLen` are dead, and `framePeriod` is unused when there are no extra frames), so no result is wrong. The cost is warning noise in logs and stderr. The test suite hides it with an autouse `simplefilter('ignore', RuntimeWarning)` fixture, which would also hide real warnings.
- **Importance:** 2 — noisy output newly hit on a routine path. The results themselves are unaffected.
- **Action:** fix
- **Solutions:**
  - **F2.1** Guard the dead `txLen`/`expLen` computations and the `len(times) == 1` division, or remove them. Then drop the blanket warning filter from the test.

### F3. Each partial clears the result caches, so consumers re-concatenate every frame and partial updates can stall

- **Where:** acq4/devices/Camera/Camera.py:933–948 (`_updatePartial`), 979–1003 (`asArray`/`asMetaArray`)
- **Problem:** Each time the frame count grows, `_clearCaches()` drops `_arr`/`_marr`. The next `asMetaArray()` rebuilds them with `np.concatenate` over every frame so far, while holding `result.lock`. A consumer that calls it on every partial does O(n²) work over a run. Also, `_updatePartial` skips its update whenever that lock is busy (`tryLock`), so settlement falls behind for as long as the rebuilds keep the lock busy. The final result is unaffected, and the bundled camera dock uses only `frames()`. The risk is for analysis modules and programmatic consumers, which the PR names as audiences.
- **Importance:** 2 — degrades live updates under a plausible consumer pattern. The final data is not affected.
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Keep the cached array and append only the newly settled frames, rather than clearing it on each partial.
  - **F3.2** Document that `asMetaArray()` on a partial costs time proportional to the frame count and blocks updates while it runs.
