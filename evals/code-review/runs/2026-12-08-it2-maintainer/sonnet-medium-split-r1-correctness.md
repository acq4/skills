# Correctness review: acq4/devices/Camera/Camera.py (175c16b..8fe76c6)

Lens: correctness. Read-only review of the diff plus the helpers it relies on (`partial_results.py`, `resultAccumulator.py`, `DAQGeneric.py`, `Mutex.py`, `peekAtResult`). Nothing was run.

Summary: the central claim holds on reading. Settled frames are a stable prefix of the final frames, and their times equal the final times. Reasons:
- `_ExposureEdges` reproduces the on-edge indices of `frameTimes()` across chunk boundaries, including the `startsHigh` case.
- A frame is settled only if its pulse is complete, so the extrapolated "extra frames" branch is never used on a settled frame.
- `completePulses()` and the arrived-frame count are both monotone, so `_setSettled` cannot raise.
- Lock order is `_partialLock` -> accumulator lock -> `result.lock`, with no inversion found.

Four findings follow.

### F1. getResult() silently returns a different object when the final frames do not extend the partial frames

- **Where:** acq4/devices/Camera/Camera.py:776-781 (`getResult`, the `_isPrefixOf` fallback)
- **Scope:** in-diff
- **Problem:** The stated contract is that a mismatch between the partial and final result makes `getResult()` log and raise rather than return a different object. The DAQ path does this. The camera path instead logs a warning and builds a new `CameraTaskResult`. Consumers that kept the partial object (docks, handlers) are left holding a stale object that is not the stored result, and nothing flags it. The check compares frames by identity (`a is b`). Any case where `_future.wait()` returns different Frame objects than `peekAtResult()` saw (a restarted or re-created acquisition, a driver that copies frames) takes this branch every time. The fallback is also untested against the "loud failure" rule.
- **Importance:** 3, because it breaks a stated invariant but only on a path that should be rare.
- **Action:** fix
- **Solutions:**
  - **F1.1** Log an error and raise `RuntimeError`, matching `ResultAccumulator._fail`.
  - **F1.2** If the fallback is intentional for cameras, say so in the intent and mark the new result's settlement and info so consumers can tell the partial was abandoned.

### F2. `_ExposureEdges` docstring claims the same off-edge rule as frameTimes(), but the rules differ

- **Where:** acq4/devices/Camera/Camera.py:866-872 (`_ExposureEdges` docstring), :896 (`exd < -0.5`); compare `_computeFrameTimes`, `np.argwhere(exd < 0.5)`
- **Scope:** in-diff
- **Problem:** `frameTimes()` still treats every sample whose step is below 0.5 (including no change) as an off-edge. `_ExposureEdges` uses `exd < -0.5`. Only on-edges feed the frame times, so times are unaffected today. The settled count uses the stricter rule, so the two code paths disagree about what "pulse complete" means. If `frameTimes()` ever starts using the off-edges (the `txLen` and `expLen` values are computed but currently unused), partial and final times could diverge without any test noticing.
- **Importance:** 2, because the claim is false but harmless now.
- **Action:** fix
- **Solutions:**
  - **F2.1** Correct the docstring to say off-edges here are real falling edges and that `frameTimes()` off-edges are not used for times.

### F3. Reported settle delay for precise-timing frames understates the real lag

- **Where:** acq4/devices/Camera/Camera.py:818-830 (`settleSpecs`)
- **Scope:** in-diff
- **Problem:** `frames` gets `exposure.delay`. A frame only settles once its whole exposure pulse has ended (`completePulses`), so the true lag is the exposure delay plus pulse width, and the first frame can wait longer. The TaskRunner `!` report quotes this value as the expected lag, so it will be too small by up to one exposure period. Frames are also gated by arrival, which the spec does not mention.
- **Importance:** 2, because it is advisory text only.
- **Action:** log_friction
- **Solutions:**
  - **F3.1** State in the `reason` that settling also waits for the pulse to end, or add the configured exposure time to the delay when it is known.

### F4. `_updatePartial` drops updates whenever any thread holds `result.lock`, and `frameTimes()` now holds it for the whole computation

- **Where:** acq4/devices/Camera/Camera.py:932-945 (`_updatePartial`), :1008-1010 (`frameTimes`)
- **Scope:** in-diff
- **Problem:** `frameTimes()`, `asArray()`, and `asMetaArray()` hold the lock for the entire computation, including concatenating all settled frames. A GUI thread calling these (the camera dock) makes the reader-thread update skip silently. This is safe, since the next partial catches up and the final path blocks on the lock. The cost is that the settled count lags by an unbounded number of partials while a heavy consumer runs, and nothing is recorded in `partialResultErrors` or the logs. Widening the lock scope in `frameTimes()` made this more likely. Previously only the exposure-less part ran under the lock.
- **Importance:** 2, because the effect is bounded lag and the design looks intentional.
- **Action:** ignore
- **Solutions:**
  - **F4.1** If it matters, count skipped updates in a counter exposed through `info()` or the partial-result report.
