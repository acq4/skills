# Correctness review: acq4/devices/Camera/Camera.py (175c16bf..8fe76c61)

I traced `getResult`, `partialResult`, `_ExposureEdges`, `_updatePartial`/`_finish` and `_computeFrameTimes`, and read the camera partial-result tests. Nothing important survived scrutiny. Checks that came back clean:

- **Edge rule:** `_ExposureEdges` reproduces `frameTimes()`' on-edge rule, including the start-high case and chunk boundaries.
- **Settled frame times:** settled frames always have an on-edge (`n <= completePulses`), so their times are final.
- **Settled count:** it is monotonic, so `_setSettled` cannot raise.
- **Lock order:** `_partialLock` is taken before `result.lock`, and the reader only try-locks, so there is no deadlock.
- **`tryLock`:** `Mutex` here is pyqtgraph's, whose `tryLock` returns a bool. The `ThreadsafeWrapper.tryLock` that drops the return value is not used by this code.
- **Frame identity:** the future's `peekAtResult()` and `wait()` share Frame objects, so the identity-based `_isPrefixOf` holds.

### F1. Partial frame times can emit "mean of empty slice" and divide-by-zero RuntimeWarnings

- **Where:** acq4/devices/Camera/Camera.py:1046-1066 (`_computeFrameTimes`, `txLen`/`expLen`/`framePeriod`)
- **Scope:** in-diff (these lines are unchanged, but partial results now call them with 1-2 settled frames, over and over)
- **Problem:** `expLen = (offTimes[1:len(onTimes)] - onTimes[1:len(offTimes)]).mean()` is taken over an empty slice when only one on-edge exists. `(times[-1]-times[0])/(len(times)-1)` divides by zero when one frame is settled and `len(onTimes) == 1`. Both only warn, and `txLen`/`expLen` are unused afterwards. But every early partial of a precise-timing run, called from the dock or `asMetaArray`, can now log these. That would break the pristine-test-output rule.
- **Importance:** 2 — harmless to results, but noisy.
- **Action:** fix
- **Solutions:**
  - **F1.1** Drop the unused `txLen`/`expLen` computations, or guard them with `len(...) > 0`.

### F2. Every frame-count change rebuilds the whole settled image stack

- **Where:** acq4/devices/Camera/Camera.py:933-945 (`_updatePartial`), 980-990 (`asArray`/`asMetaArray`)
- **Scope:** in-diff
- **Problem:** Each new settled frame calls `_clearCaches`. A consumer that calls `asArray()` or `asMetaArray()` on each partial, for example an analysis module at 20 Hz, then re-concatenates all N frames every time. That is O(N·frameBytes) per call. 1000 frames of 512x512 uint16 is about 0.5 GB copied per call. The camera dock only shows the newest frame, so this is not the default path. I did not confirm whether `newPartialFrame` consumers call `asArray`.
- **Importance:** 2 — it only costs time if a consumer polls the full array.
- **Action:** ignore
- **Solutions:**
  - **F2.1** If it shows up in practice, extend the cached array incrementally with the new frames.

### F3. A partial skipped on a busy result lock leaves `settlement()` stale until the next chunk

- **Where:** acq4/devices/Camera/Camera.py:933-945
- **Scope:** in-diff
- **Problem:** If a GUI thread holds `result.lock` (for example in `asMetaArray`), the update is dropped, though `_exposureEdges` has already advanced. The next partial catches up, because `n` is recomputed from cumulative state, and `getResult` finishes the object either way. The only cost is that one partial delivers a stale count, which conflicts a little with "every partial reaches every dock". The tests cover this ("update skipped, not lost").
- **Importance:** 1 — deliberate, bounded, tested.
- **Action:** ignore
- **Solutions:**
  - **F3.1** None needed.
