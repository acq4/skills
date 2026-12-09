# Correctness review: acq4/devices/Camera/Camera.py

Change: `mini-rig` (175c16bf) .. `claude/partial-task-results` (8fe76c61), limited to `acq4/devices/Camera/Camera.py` (commit 08fd8fd67, "feat: camera tasks publish settled frames while running").

What I checked and found sound:
- **Settledness rule.** Settled frames are exactly the ones whose final times are fixed. `_ExposureEdges` uses the same int32 rising-edge rule as `frameTimes()`, including the `triggerProtocol`/`ex[0] > 0.5` prepend. It counts only pulses whose falling edge is settled. With `n <= completePulses <= len(onTimes)`, the partial's `times[:n]` is `onTimes[:n]`, which is the final value. The zero tail past the settled prefix (left by `ResultAccumulator._allocate`) can only add edges past index `n`, so it cannot change settled times.
- **Incremental edge scan.** The index bookkeeping (`base = scanned + 1` on the first chunk, `scanned` after that) is correct.
- **Prefix property.** `FrameAcquisitionFuture._frames` only grows by appends, so the frames in every partial are a prefix of `wait()`'s list, as the same objects. `_resultComplete` is written under `_partialLock` after `resultObj` is assigned.
- **Lock ordering.** `partialResult` takes `_partialLock`, then the accumulator lock, then `tryLock` on `result.lock`. `getResult` takes the accumulator lock first, then `_partialLock`, then `result.lock`. Neither order inverts the other, and the reader thread never blocks on the camera or on the result lock.
- **Per-chunk cost.** It is negligible: list copies of at most about 1000 frame references, and edge detection only over newly settled samples.

Tests could not be run here: pytest-qt fails at startup in this environment ("module 'PyQt5' has no attribute 'QtCore'"). The findings below come from reading the code. The numpy warning in F3 was reproduced on its own.

### F1. `getResult()` silently returns a different object when the final frames don't extend the partial, against the PR's "loud failure, same object" contract

- **Where:** acq4/devices/Camera/Camera.py:775–783, 949–952; acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** The stated intent says that when settled values disagree with the final data, "`getResult()` logs and raises instead of returning a different object", and that "the partial result *is* the final result". `ResultAccumulator._fail` follows that rule for DAQ data. When `_isPrefixOf(frames)` fails, the camera logs a warning, builds a new `CameraTaskResult` and returns it. Every consumer that kept the published partial object then holds an object that never becomes complete (`isComplete()` stays False and its frames stay partial), while the final result looks normal. TaskRunner docks key on `id(result)` and handlers are told the partial is the live final object. A test (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`) locks in this behaviour, so it is a design choice. It is still undocumented and contradicts the PR description. With today's append-only future the branch is close to unreachable, so the cost is mainly a broken contract if the future ever changes.
- **Importance:** 3: it contradicts the stated invariant and could hide a divergence, though it is unlikely to fire today.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Match the DAQ path: `logger.error` and raise `RuntimeError`, as `ResultAccumulator._fail` does, and change the test to expect the raise.
  - **F1.2** Keep the fallback, but call `_finish` on the stale partial anyway (or mark it complete with a failure flag) so its holders are not left with an object that never completes. Add the camera exception to the PR description.

### F2. A raise from `DAQGenericTask.getResult()` skips the camera's stop and restart

- **Where:** acq4/devices/Camera/Camera.py:766–791
- **Scope:** in-diff
- **Problem:** `CameraTask.getResult()` calls `DAQGenericTask.getResult(self)` first. The restore steps run only after it returns: `self._future.stop()` and the `_dev_needs_restart` / `not _dev_was_running` block that restarts or stops the camera. The PR adds deliberate raise paths to that call (`ResultAccumulator._fail` on a settled-value, layout or dtype mismatch, and on the 2 s lock timeout). When one fires, a camera that `stop()` halted via `stopCamera()` is never restarted. A camera the task started itself is left running. `_dev_needs_restart` also stays set. The ordering existed before, but before this PR the call only raised on unexpected `getData` errors. "Raise loudly" is now an intended outcome, so the device should still be restored when it happens.
- **Importance:** 2: the raise paths should only fire on bugs, but when they do, the camera is left in the wrong state for later tasks.
- **Action:** fix
- **Solutions:**
  - **F2.1** Wrap the body after `if not self._resultComplete:` in `try/finally` so the camera restore block always runs. The DAQ exception still propagates.

### F3. `frameTimes()` on early partials emits "Mean of empty slice" RuntimeWarnings

- **Where:** acq4/devices/Camera/Camera.py:1052–1055; acq4/devices/Camera/tests/test_camera_partial_results.py:259–277
- **Scope:** in-diff (the body was re-indented in this change; the arithmetic itself is older)
- **Problem:** `expLen = (offTimes[1:len(onTimes)] - onTimes[1:len(offTimes)]).mean()` takes the mean of an empty array whenever fewer than two exposure on-edges are present. numpy then emits `RuntimeWarning: Mean of empty slice` and `invalid value encountered in scalar divide` (reproduced). `expLen` and `txLen` are never used. A final record almost always has two or more pulses, but early partials routinely have zero or one, in both precise and Normal-with-exposure modes. So every consumer that calls `frameTimes()` or `asMetaArray()` on a partial now gets warnings at the start of each run. `test_partial_frame_times_are_final_times` does exactly that from `n = 0`, so its output is not clean.
- **Importance:** 2: log and test-output noise on a new, routine path. Values are unaffected.
- **Action:** fix
- **Solutions:**
  - **F3.1** Compute `txLen`/`expLen` only when both slices are non-empty, or remove the two unused computations.
