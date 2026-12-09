# Correctness review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

I traced the locking (`_partialLock`, `result.lock`, `tryLock`), the settled-frame rule, and the final-versus-partial equivalence of frame times. Nothing in this file produces a wrong final result. I found no deadlock, and the frame-time logic holds up. The findings below are minor.

How I checked frame times: frame `i` is only published once exposure pulse `i` is complete. In the original `frameTimes()`, `times[i] = onTimes[i]` for `i < len(onTimes)`. The on-edge indices come from the same int32 rule, including the `startsHigh` and chunk-boundary handling. So settled frame times match the final ones, and the extrapolated `framePeriod` only affects frames that are not yet settled.

### F1. For a fixed frame count, the settle spec says "frames arrive at the end" but the real future publishes frames during the run

- **Where:** acq4/devices/Camera/Camera.py:806-812 (`partialResult`), :816-818 (`settleSpecs`); `FrameAcquisitionFuture.peekAtResult` at :1368
- **Scope:** in-diff
- **Problem:** `partialResult` calls `peekAtResult` whenever the future has it. The real `FrameAcquisitionFuture` has it for fixed-count acquisitions too. So partial frames do appear mid-run, in Normal timing mode and in precise mode once pulses complete. `settleSpecs()` reports `SettleSpec(math.inf, "fixed frame count: ...")` and the comment says "fixed-count acquisitions deliver their frames only at the end". The TaskRunner `!` report therefore tells the user the camera won't update during the run when it does. The tests only use a fake fixed-count future that has no `peekAtResult`, so this is untested against the real class. The data is still correct, because the frames are final, so the cost is only a wrong report and a misleading comment.
- **Importance:** 2 — a misleading report and a false comment, with no wrong data
- **Action:** fix
- **Solutions:**
  - **F1.1** Skip peeking when `fixedFrameCount is not None`, so behaviour matches the spec and the comment.
  - **F1.2** Drop the fixed-count special case in `settleSpecs` and the comment, so it follows the exposure or camera-timestamp rule.

### F2. `_updatePartial` publishes frames before the settled count, and reads are unlocked

- **Where:** acq4/devices/Camera/Camera.py:938-952 (`_updatePartial`), `frames()` and `settlement()` (the latter in partial_results.py)
- **Scope:** in-diff
- **Problem:** `self._frames` is replaced first, then `_setSettled("frames", n)` runs. `frames()` and `settlement()` are read without the lock from the GUI or handler threads. A consumer can briefly see more frames than `settlement()['frames']` reports. The code does not claim these two reads are consistent. A consumer that trusts `settlement()` is safe, and a consumer that uses `len(frames())` could see an unsettled frame. In practice the frames are already settled, because `_setSettled` only lags behind them.
- **Importance:** 1 — a harmless transient with no wrong values
- **Action:** ignore
- **Solutions:**
  - **F2.1** Call `_setSettled` before swapping `_frames`, or document that `settlement()` is the authority.

### F3. Comment claims the `_ExposureEdges` off-edge rule is the same as `frameTimes()`'s, but it is not

- **Where:** acq4/devices/Camera/Camera.py:868-872
- **Scope:** in-diff
- **Problem:** `frameTimes()` finds off times with `exd < 0.5`, which matches any non-rising sample. `_ExposureEdges` uses `exd < -0.5`. This does not change behaviour, since the off-times only feed the unused `txLen` and `expLen`, and `onTimes` is identical. The docstring's "CameraTaskResult.frameTimes()' edge rule" is still false for off-edges. The completeness gate is deliberately conservative, so the stricter rule is the right one.
- **Importance:** 1 — a wrong comment only
- **Action:** fix
- **Solutions:**
  - **F3.1** Reword the docstring to say only the on-edge rule is shared, and that a pulse counts as complete after a real falling edge.

### F4. Every partial clears the result caches, so a consumer that reads `asMetaArray()` per update does quadratic work

- **Where:** acq4/devices/Camera/Camera.py:937-950 (`_clearCaches` called on each change), :981-985 (`asArray`)
- **Scope:** in-diff
- **Problem:** Each partial that adds frames drops `_arr`, `_marr` and `_frameTimes`. A caller of `asArray()` or `asMetaArray()` then re-concatenates every settled frame. For a 10 s run at 30 fps with 2048x2048 uint16 frames (8 MB each), that is about 300 frames, so the last partials copy over 2 GB each. Every update recopies everything, so total copying grows quadratically. The stated camera dock uses only the newest frame, so the cost depends on other consumers such as analysis modules or `newPartialFrame`, and I did not verify those. Update rates are throttled at the dock, but `AnalysisModule.newPartialFrame` receives every partial.
- **Importance:** 2 — only a problem if some consumer asks for the whole array on every partial
- **Action:** log_friction
- **Solutions:**
  - **F4.1** Document that mid-run consumers should use `frames()` and slice, and not call `asArray()`.
  - **F4.2** Make `asArray` incremental by appending only the new frames.
