# Review: acq4/devices/Camera/Camera.py, mini-rig@175c16bf..claude/partial-task-results@8fe76c61 (combined lens)

Reviewed `git diff 175c16b 8fe76c6 -- acq4/devices/Camera/Camera.py` in the read-only worktree, with the supporting code it calls (`partial_results.py`, `resultAccumulator.py`, `Mutex`, the frame-acquisition future, the camera task GUI) and the camera tests.

## What the change is for, and what forces the complexity

Camera frames join the "settled means final" partial-result model. The same `CameraTaskResult` object is handed to consumers mid-run and returned by `getResult()`, and its frames and frame times must never change once published.

For triggered cameras, a frame's time comes from the recorded exposure channel, which is itself still settling. A frame can therefore only be published once its exposure pulse is complete and settled. That requirement forces:

- `_ExposureEdges`, an incremental edge scanner,
- `_settledFrameCount`,
- the `_partialLock` and `tryLock` dance so the reader thread never waits,
- the prefix-extension check in `getResult()`.

Verdict: the logic I traced is sound. Settled frames `i < completePulses` get `times[i] = onTimes[i]`, which depends only on the settled prefix. The unsettled tail of the DAQ array is zero-filled, so it cannot create spurious earlier edges. The lock ordering is consistent: the accumulator lock is taken in `getResult` before `_partialLock`, and `partialResult` takes `_partialLock` and then the accumulator lock, but `partialResult` runs only on the reader thread, which `stop()` joins first. Tests cover chunk-straddling pulses, equality with legacy output and partial-times-equal-final-times. The findings below are mostly about drift, honesty of the contract, and neighbouring code.

### F1. A final that does not extend the partial silently becomes a different object, contradicting the stated "loud failure" contract

- **Where:** acq4/devices/Camera/Camera.py:774–787 (`getResult`, the `_isPrefixOf` fallback)
- **Scope:** in-diff
- **Problem:** The PR says that if settled values disagree with the final data, `getResult()` logs and raises instead of returning a different object. The camera path only logs a warning and builds a new `CameraTaskResult`. TaskRunner docks and analysis modules that hold the partial object keep a result that never completes. They only see the replacement in `handleResult`, so a "partial is the final" violation is quiet. The behaviour is deliberate and tested (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`), but it is the one place the camera diverges from the DAQ result's guarantee.
- **Importance:** 3 — an inconsistency in a contract the PR advertises, in a path that should be unreachable in normal runs.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Raise, as `ResultAccumulator.getResult` does, and keep the test as a raises-test.
  - **F1.2** Keep the fallback but say so in the PR's "Loud failures" section, and record a flag in `info()` (as `partialsFailed` does for DAQ channels) so a stale partial is detectable.

### F2. The "is this frame's time final" rule exists three times, and the docstring about the off-edge rule is wrong

- **Where:** acq4/devices/Camera/Camera.py:818–825 (`_preciseTimingApplies`), 865–903 (`_ExposureEdges`), 1020–1080 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements the on-edge detection and the "triggered, so exposure gives times" condition from `_computeFrameTimes`. The `_ExposureEdges` docstring says it uses the `frameTimes()` edge rule, "an off-edge, less by more than 0.5". The existing code actually uses `exd < 0.5`, which matches every non-rising sample, not only falling edges. Behaviour is not affected, because `offTimes` only feeds the unused `txLen`/`expLen` values. But the comment asserts something false, and the two implementations are kept in step only by tests. If the on-edge rule or the Normal/triggered predicate in `_computeFrameTimes` changes, settlement can silently publish frames whose times later change. `test_partial_frame_times_are_final_times` is the only guard.
- **Importance:** 2 — works today and is tested. The maintenance hazard is real but bounded, and the false docstring is cheap to fix.
- **Action:** fix
- **Solutions:**
  - **F2.1** Correct the docstring, and note that the only requirement is "on-edges are those `_computeFrameTimes` uses".
  - **F2.2** Make `_computeFrameTimes` use `_preciseTimingApplies()` for its Normal-versus-triggered branch, so there is one predicate.
  - **F2.3** Longer term, have `_computeFrameTimes` take on-edge indices from one shared helper.

### F3. The `frames` SettleSpec understates the lag users are told to expect

- **Where:** acq4/devices/Camera/Camera.py:798–809 (`settleSpecs`)
- **Scope:** in-diff
- **Problem:** In precise-timing mode the spec's delay is the exposure channel's DAQ settling delay. A frame actually settles only after its pulse completes (exposure plus transfer) and the frame has arrived from the camera thread. At low frame rates that is far larger than the channel delay. The TaskRunner `!` report presents this number as the expected lag, so it will under-report for slow or long-exposure cameras. The reason string "waits for the exposure channel" is accurate but does not mention the pulse length.
- **Importance:** 2 — informational UI value, no data effect.
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Add the exposure time, or the frame period when known, to the delay. Or word the reason as "at least this long; frames also wait for their exposure pulse to end".

### F4. Per-run state is set only in `__init__`, while the DAQ side resets in `configure()`

- **Where:** acq4/devices/Camera/Camera.py:629–632 (`resultObj`, `_resultComplete`, `_exposureEdges`)
- **Scope:** in-diff, with a pre-existing cause for `resultObj`
- **Problem:** `DAQGenericTask.configure` now calls `_resultAcc.reset()`, so a DeviceTask is evidently meant to tolerate reconfiguration. `CameraTask` never resets `_resultComplete`, `resultObj` or the new `_exposureEdges`. If a task object were ever configured twice, `getResult` would return the stale result and the edge scanner would keep a stale row and `_scanned`. `Manager.Task` currently creates tasks per run, so this is latent. The original code had the same limitation for `resultObj`, but the new `_exposureEdges` state makes the failure subtler, because it gives wrong frame counts rather than a stale result.
- **Importance:** 2 — latent, with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Reset `resultObj`, `_resultComplete` and `_exposureEdges` at the top of `configure()`, matching the DAQ side.

### F5. `partialResult` picks the fixed-count case by duck-typing `peekAtResult`

- **Where:** acq4/devices/Camera/Camera.py:809–812
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` stands in for "this is a fixed-count acquisition". The condition is already available as `self.fixedFrameCount is not None`, which `settleSpecs` uses. The two decisions can drift apart, and a reader has to look at the test fakes to learn why `getattr` is there.
- **Importance:** 1 — style and clarity.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Branch on `self.fixedFrameCount` and call `peekAtResult()` directly.

### F6. Every settled-frame change makes a consumer's `asArray()`/`asMetaArray()` re-concatenate all frames, under the lock that makes the reader skip updates

- **Where:** acq4/devices/Camera/Camera.py:977–1002 (`asArray`, `asMetaArray`), `_updatePartial` (cache clear)
- **Scope:** in-diff
- **Problem:** The caches are cleared whenever frames grow, so a consumer calling `asMetaArray()` on every partial copies the entire settled stack each time. Over a long run that is quadratic memory traffic. While the GUI thread holds `self.lock` for it, `_updatePartial` is skipped via `tryLock` (silently). The camera dock only uses `frames()[-1]`, so nothing in the diff is hit. The risk is for future analysis-module consumers, who will be tempted to call `asMetaArray()` on partials.
- **Importance:** 2 — a future footgun, not a current bug.
- **Action:** log_friction
- **Solutions:**
  - **F6.1** Document on `CameraTaskResult` that partial consumers should use `frames()`.
  - **F6.2** Grow the stacked array incrementally instead of rebuilding it.

### F7. `CameraTask.isDone()` is always true, which now matters more once task end is partly driven by partial-result timing

- **Where:** acq4/devices/Camera/Camera.py:738–740 (outside the diff; surrounding code)
- **Scope:** outside-diff
- **Problem:** `_stopTime` starts as `0`, so `self._stopTime is not None` is always true. `isDone()` therefore always returns True, and it raises `AttributeError` if called before `_future` exists on the fixed-count path. It has been harmless because `Manager.Task.isDone` only asks devices after the duration has elapsed. The PR itself touches end-of-task detection (the DAQmx per-task serialization note), so this is a trap for the next person who changes it.
- **Importance:** 2 — pre-existing, outside the diff, so held to a higher bar for fixing here.
- **Action:** log_friction
- **Solutions:**
  - **F7.1** Initialise `_stopTime` to `None` (the check in `getResult` would then need `or 0`), and guard the `_future is None` case. Do this in a separate change, not this PR.

## Not found

- No race or lock-order problem in `partialResult`/`getResult`/`_updatePartial`. The reader never blocks on the camera, and `_partialLock` is never held across the camera wait.
- Settled frame times do not depend on unsettled DAQ data. The zero-filled tail only adds edges after the settled prefix, which `times[:len(onTimes)]` truncation ignores.
- The `asArray` return-inside-lock change and the `frameTimes()` lock move are safe, because the lock is recursive.

## Verification gap worth noting

The camera path was exercised only against fakes and the mock camera. The precise-timing path (frame k is paired with exposure pulse k) relies on there being no dropped frames. It matches the final computation, so partial and final agree, but nothing checks that assumption on hardware.
