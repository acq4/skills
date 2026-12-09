# Correctness review: acq4/devices/Camera/Camera.py

Range: mini-rig 175c16bf..claude/partial-task-results 8fe76c61, limited to `acq4/devices/Camera/Camera.py`.

## What was checked and holds

- **Settled frame times are final.** In the precise-timing path, `frameTimes()` sets frame *i*'s time to on-edge *i* of the exposure row. A partial settles at most `completePulses()` frames, and every pulse it counts has its on-edge inside the settled exposure prefix. That prefix is bit-identical to the final data, because `ResultAccumulator._finish` checks this and the DAQ result is the same object. So the first *n* on-edges are the same in the partial and the final, and none of the settled frames falls into the extrapolation branch (`len(onTimes) >= n`). In the camera-timestamp path, times are `t_i - t_0` and frame 0 is fixed, so they are final too. The zero-filled unsettled tail can only add edges after the settled ones.
- **`_ExposureEdges` indexing.** It matches `frameTimes()`'s on-edge rule, including `startsHigh` / `ex[0] > 0.5` for `triggerProtocol` and the `+1` offset. This was checked for the first chunk and for later chunks, where the previous sample is concatenated on.
- **`_preciseTimingApplies()` agrees with the branch condition in `frameTimes()`.** The trigger mode or `triggerProtocol` must be set, and the exposure channel must be recorded.
- **Monotonicity.** `n = min(nArrived, completePulses())` never decreases, and `_updatePartial` only grows the frame list, so `_setSettled` cannot raise.
- **Locking.** `partialResult` takes `_partialLock` without blocking and the result lock with `tryLock`. `getResult` takes `_partialLock` and then the result lock. No path holds the result lock while waiting for `_partialLock`, so they cannot deadlock. `resultObj` is assigned before `_resultComplete`, so the lock-free fast path is safe.
- **Frame identity.** `peekAtResult()` copies the same `_frames` list that `wait()` resolves with, so the identity-based `_isPrefixOf` is correct. Fixed-count futures have no `peekAtResult`, so no frames settle before the end, which matches `settleSpecs`.
- **Unsettled DAQ data.** The unsettled part of the DAQ result is zero-filled and has the Time axis, so `frameTimes()` / `asMetaArray()` on a partial do not crash.

---

### F1. When the frames are not a prefix, `getResult()` returns a different object with only a warning, against the stated loud-failure contract

- **Where:** acq4/devices/Camera/Camera.py:775–784
- **Scope:** in-diff
- **Problem:** The PR says that when settled data disagrees with the final data, `getResult()` "logs and raises instead of returning a different object". `ResultAccumulator` does this. The camera does not: if the final frames do not extend the partial frames, it logs a warning and builds a fresh `CameraTaskResult`. Any consumer still holding the partial object, such as a `TaskRunner` dock, an analysis module or a programmatic consumer, then keeps an object whose `isComplete()` stays False forever and whose frames silently differ from the stored result. Today this path is close to unreachable, because the future's frame list only ever has items appended. Even so, it is the one place where the camera breaks the "partial result *is* the final result" promise, and it does so quietly.
- **Importance:** 2 — contradicts the stated contract, but no current code path reaches it.
- **Action:** fix
- **Solutions:**
  - **F1.1** Log an error and raise, as `ResultAccumulator._fail` does, instead of building a fresh `CameraTaskResult`.

### F2. The declared settle delay for `'frames'` understates the real lag in precise-timing mode

- **Where:** acq4/devices/Camera/Camera.py:818–826, 901–903
- **Scope:** in-diff
- **Problem:** `settleSpecs()` reports the `'frames'` delay as just the exposure channel's settle delay. But `completePulses()` counts only on-edges that are followed by an off-edge, so a frame settles only once its whole exposure pulse has ended and that off-edge has settled. The frame must also have arrived from the camera. With long exposures, for example 100 ms to 1 s, the "expected lag" in the TaskRunner `!` report is too small by about one exposure plus the readout time. The frame time depends only on the on-edge, so the off-edge requirement is a conservative choice. Either the spec or the rule should change so that the two agree.
- **Importance:** 2 — wrong number in a user-facing report; the data itself is unaffected.
- **Action:** fix
- **Solutions:**
  - **F2.1** Settle on on-edges, which is all `frameTimes()` needs. This also cuts the lag.
  - **F2.2** Keep the off-edge rule, and say in the SettleSpec reason that the lag includes one exposure duration.

### F3. The `_ExposureEdges` docstring misstates `frameTimes()`'s off-edge rule

- **Where:** acq4/devices/Camera/Camera.py:868–869 (compare with 1048)
- **Scope:** in-diff
- **Problem:** The docstring says it uses `frameTimes()`'s edge rule and gives the off-edge as a drop of more than 0.5. `frameTimes()` actually uses `exd < 0.5`, which counts every sample that is not a rise. So the claim that the two rules match is false for off-edges. It does no harm today, because `frameTimes()` uses off-edges only for the unused `txLen` / `expLen`. A later reader who relies on "same rule" could still be misled, for example when changing `frameTimes()`. The pre-existing `exd < 0.5` is almost certainly a typo for `< -0.5`.
- **Importance:** 2 — the comment asserts that two rules are equivalent when they are not.
- **Action:** fix
- **Solutions:**
  - **F3.1** Say that only the on-edge rule matches `frameTimes()`, and that off-edges are drops of more than 0.5.

### F4. The new DAQ failure paths skip the camera's state restore in `getResult()`

- **Where:** acq4/devices/Camera/Camera.py:766–791
- **Scope:** in-diff
- **Problem:** `getResult()` calls `DAQGenericTask.getResult()` first. That call can now raise, by design, when settled values or layout disagree, or when a chunk listener holds the result for more than 2 s. When it raises, the stop/restart block at 786–790 never runs. A camera that was not running before the task keeps acquiring, and one that needed a restart is left stopped. The ordering is not new, but this PR adds the raise paths that make it reachable. The partial `resultObj` is also left incomplete.
- **Importance:** 2 — rare failure path, but it leaves the hardware in the wrong state after an error.
- **Action:** fix
- **Solutions:**
  - **F4.1** Restore the camera in a `try/finally` around the result assembly. The partial-lock completion stays inside the `try`.

### F5. Early partials run `frameTimes()`'s degenerate cases and emit numpy RuntimeWarnings

- **Where:** acq4/devices/Camera/Camera.py:1055, 1077
- **Scope:** outside-diff
- **Problem:** When a consumer calls `frameTimes()` or `asMetaArray()` on a partial that holds one settled frame and one detected pulse, two warnings fire. `expLen` takes the mean of an empty slice, and `framePeriod` computes `0.0 / 0`. Both give a NaN and a RuntimeWarning. These values are not used for the settled times, so the data is correct. A final result with a single frame always did this. Partials make it routine at the start of every precise-timing run, for any consumer that asks for times. The camera dock reads only `frames()` on partials, so it is not affected.
- **Importance:** 1 — log noise only, for consumers that ask for times on partials.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Guard the `expLen` / `framePeriod` computations for `len < 2`.
