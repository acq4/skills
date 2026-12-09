# Correctness review: acq4/devices/Camera/Camera.py (175c16b..8fe76c6)

I traced the partial/final paths of `CameraTask` and `CameraTaskResult` and checked them against `DAQGenericTask`, `SettlementMixin` and the frame-acquisition future. I found no high-severity defect. The core pieces check out:

- `_ExposureEdges` follows the same edge rule as `frameTimes()` and carries its state across chunk boundaries correctly, including the `startsHigh` case.
- A settled frame's time equals the final `onTimes[i]`, so it cannot change after it settles.
- The settled count never decreases, so `_setSettled` cannot raise.
- `partialResult` only try-locks, and `_exposureEdges` is only touched under `_partialLock`.
- The frames the future hands out are the same objects `wait()` returns, so the `_isPrefixOf` identity check holds in normal operation.
- The test file covers chunk boundaries, hold-back of early frames, legacy equivalence and the busy-lock case.

The findings below are minor.

### F1. Camera result diverges from the stated "loud failure" contract

- **Where:** acq4/devices/Camera/Camera.py:776–783 (`getResult`)
- **Scope:** in-diff
- **Problem:** The stated intent says that if settled values or layout disagree with the final data, `getResult()` logs and raises instead of returning a different object. In the camera path, final frames that do not extend the partial's frames only log a warning, and the code returns a new `CameraTaskResult`. Any consumer holding the partial object (a dock or an analysis module) keeps showing frames that are not in the stored result. The new object also starts with settlement counts that differ from the partial's, and nothing tells the consumer that the object was replaced. This is only reachable if the identity check fails, which is unlikely. A test pins the current behaviour (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`), so the divergence looks deliberate. It is still inconsistent with the stated guarantee that the partial result is the final result.
- **Importance:** 3 — contradicts the documented contract in a rare failure path, and the silent replacement is the failure mode the design says it avoids.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Raise, as the DAQ path does, and update the test.
  - **F1.2** Keep the fallback and add it to the "Not verified / known limits" notes, so the contract is stated accurately.

### F2. Zero-frame partial results carry no `validFrames`

- **Where:** acq4/devices/Camera/Camera.py:~967–976 (`CameraTaskResult.info`)
- **Scope:** in-diff
- **Problem:** `info()` returns `{}` when there are no frames, so `validFrames` is absent. This happens for every early partial, and for the whole run in precise-timing mode until the first exposure pulse completes. The intent says every result records `validFrames`. A consumer reading `info()['validFrames']` mid-run gets a `KeyError`, or has to special-case an empty dict. Calling `settlement()['frames']` avoids the problem.
- **Importance:** 2 — small and easy to work around, but it contradicts the stated metadata guarantee.
- **Action:** fix
- **Solutions:**
  - **F2.1** For an incomplete result with no frames, return `{"validFrames": 0}`. Keep `{}` only for a complete result, to stay compatible with the old behaviour.

### F3. `settleSpecs` over-reports lag for fixed frame counts started through `acquireFrames`

- **Where:** acq4/devices/Camera/Camera.py:~817–820 (`settleSpecs`), versus the `fixedFrameCount` branches in `configure()` and `start()`
- **Scope:** in-diff
- **Problem:** The spec for a fixed frame count says "frames arrive when acquisition ends" (delay `inf`). That matches the `driverSupportedFixedFrameAcquisition` future created in `start()`, which has no `peekAtResult`. The report shown in the TaskRunner would be wrong only if some fixed-count future did support `peek`, because it would say frames never update when they do. In the current code this is consistent. However, it relies on a property of the future type (the `getattr(..., "peekAtResult")` duck-typing) that nothing ties to the spec. If the driver future ever gains `peekAtResult`, `partialResult` will deliver frames while `settleSpecs` still says none will arrive.
- **Importance:** 1 — latent coupling only, with no present misbehaviour.
- **Action:** ignore
- **Solutions:**
  - **F3.1** Make `partialResult` skip peeking when `fixedFrameCount is not None`, so the two stay in step.
