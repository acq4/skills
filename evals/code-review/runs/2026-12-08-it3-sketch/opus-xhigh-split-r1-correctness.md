# Correctness review: acq4/devices/Camera/Camera.py

Range: mini-rig 175c16bf4865ef90eb7ad8f97aedd5739e20091d .. claude/partial-task-results 8fe76c61063b6a874f7cd31ecf585bdf91723002, scope `acq4/devices/Camera/Camera.py`.

What I checked and found to hold (no finding):
- **Settled frame times are final.** In every mode the final `frameTimes()` gives frame *i* the time `onTimes[i]` (precise mode) or `t_i - t_0` (camera-timestamp mode), and it is index-based. `_settledFrameCount` only settles frames *i* < (complete pulses in the settled exposure prefix). On-edge detection depends only on samples k-1 and k, so it does not change as more samples arrive. `_preciseTimingApplies()` is exactly the negation of `frameTimes()`' Normal-mode branch, and "exposure in bufferedChannels" is the same as the result having an exposure column. So every published settled frame keeps its final time. Zeros beyond the settled prefix in the partial DAQ row cannot add on-edges before the settled ones. Partial and final Time axes are built from the same rate and numPts.
- **`_ExposureEdges` matches `frameTimes()`.** I ran a randomized property check (3000 traces, random chunking, both `startsHigh` values). Its on-edge list and complete-pulse count matched a whole-record recomputation using `frameTimes()`' on-edge rule, with 0 mismatches.
- **No lock-order inversion.** `getResult` takes `_partialLock` and then `result.lock`, both blocking. `partialResult` takes `_partialLock` non-blocking, then `ResultAccumulator._lock`, then `result.lock` via `tryLock`. Consumers take only `result.lock`. `Manager.Task.stop()` stops every device (which joins the DAQ readers) before any `getResult()`, so partials and finishing never run at the same time.
- **Frame list.** `FrameAcquisitionFuture._frames` is append-only, and `wait()` returns that same list. So partial frames are always a prefix of the final frames, and `n` (settled frames) only grows.

---

### F1. A DAQ result failure in `getResult()` skips stopping the frame future and restoring the camera

- **Where:** acq4/devices/Camera/Camera.py:764–791 (the DAQ call at 767 comes before `_future.stop()` at 773 and the camera restore at 786–790)
- **Scope:** in-diff
- **Problem:** `CameraTask.getResult()` calls `DAQGenericTask.getResult(self)` first. This change gives that call several deliberate new ways to raise `RuntimeError`, the "loud failures": settled values or layout disagree, listener-lock timeout, untracked channels. If it raises, nothing after it runs:
  - `self._future.stop()` is never called.
  - The camera is never put back. A camera that was not running before the task stays running, and later tasks then see `_dev_was_running=True` and never stop it. A camera that was running and needed a restart was already stopped with `stopCamera()` in `stop()`, and it is never restarted, so the live view freezes until someone restarts it by hand.
  - The partial `CameraTaskResult` that docks hold never completes.

  The ordering existed before this change, but the change is what makes this a designed failure path.
- **Importance:** 2 — rare (these are invariant guards), but the device is left in a wrong state after exactly the failure the change asks to be loud about.
- **Action:** fix
- **Solutions:**
  - **F1.1** Put the frame collection and camera restore in a `try/finally` around the DAQ `getResult()` call, then re-raise the DAQ error.
  - **F1.2** Collect the frames and stop the future first, then call `DAQGenericTask.getResult()`, with the restore in a `finally`.

### F2. The reported lag for `frames` is too low, and can say "updates" for frames that never settle during the run

- **Where:** acq4/devices/Camera/Camera.py:818–829 (precise branch 823–826, timestamp branch 828), and the off-edge requirement at 901–903
- **Scope:** in-diff
- **Problem:** The TaskRunner's `!` report shows `updateInterval + spec.delay` as the "expected lag" (TaskRunner.py:54).
  - **Precise mode:** `frames` reports only the exposure channel's settle delay. But a frame settles only after its pulse's *falling* edge has settled (`completePulses` counts on-edges before the last off-edge) and after the frame has arrived. Its time is the rising edge, so the real lag is at least the exposure time plus the readout delay on top of the reported figure. Example: a `di` exposure line with 100 ms exposures reports "50 ms expected lag" at 50 ms updates, but frames trail by 150 ms or more.
  - **Exposure that never goes low between frames** (overlapping exposure, where the line stays high): no frame ever settles during the run, yet the spec reports a finite delay. So the `!` indicator stays hidden even though `frames` will not update.
  - **Camera-timestamp mode:** the reported 0.0 ignores the frame readout delay.
- **Importance:** 2 — a user-facing number in the new report is wrong by roughly one exposure, and one configuration is shown as updating when it does not.
- **Action:** fix
- **Solutions:**
  - **F2.1** Add the configured exposure time (from `camCmd['params']` when present) to the precise-mode delay and name it in `reason`.
  - **F2.2** If the exposure time cannot be known without touching hardware, say in `reason` (and in the `SettleSpec` docs for cameras) that the delay is a lower bound.

### F3. A final frame list that does not extend the partial returns a new object instead of raising

- **Where:** acq4/devices/Camera/Camera.py:775–785, 949–952
- **Scope:** in-diff
- **Problem:** The stated intent says that when settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object". Here the camera logs a warning and returns a new `CameraTaskResult`. The partial object that docks and `newPartialFrame` consumers were given stays `isComplete() == False` forever, and nothing beyond a warning tells them it was abandoned. The test `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` locks in this behaviour, so the code and the PR text disagree. In practice the branch is close to unreachable, because the future's list is append-only.
- **Importance:** 2 — it contradicts the stated loud-failure contract, but is very unlikely to trigger.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Make it raise, like `ResultAccumulator._fail` (log an error, then `RuntimeError`), and update the test.
  - **F3.2** Keep the current behaviour, but state in the PR text and the `getResult` docstring that cameras are the exception.

### F4. `frameTimes()` gives RuntimeWarnings on early partials (one settled frame and pulse)

- **Where:** acq4/devices/Camera/Camera.py:1055 (`expLen`), 1074–1077 (`framePeriod`), reached through `partialResult()` 793–816
- **Scope:** in-diff (the lines were re-indented here; the arithmetic is older)
- **Problem:** The first precise-mode partial that has one complete pulse settles exactly one frame. The partial DAQ row then has exactly one on-edge, because the rest of the row is zeros. Calling `frameTimes()` or `asMetaArray()` on it computes `offTimes[1:1].mean()` and `(t-t)/(1-1)`. I reproduced the same arithmetic in numpy: it emits three RuntimeWarnings ("Mean of empty slice", and "invalid value encountered in scalar divide" twice). The resulting times are still correct. Final results almost never hit this, but every partial-aware consumer that reads frame times will, once per run (`test_partial_frame_times_are_final_times` does).
- **Importance:** 2 — log noise from a routine path, with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Compute `expLen` only when `len(onTimes) > 1`, and `framePeriod` from camera times only when `len(times) > 1`. Neither changes any returned time.

### F5. The `_ExposureEdges` docstring misstates `frameTimes()`' off-edge rule

- **Where:** acq4/devices/Camera/Camera.py:865–871 (compare 1048)
- **Scope:** in-diff
- **Problem:** The docstring says it "Uses CameraTaskResult.frameTimes()' edge rule … (an off-edge, less by more than 0.5)". But `frameTimes()` builds `offTimes` from `exd < 0.5`, which matches every sample that does not rise, flat ones included. That list only feeds the unused `txLen` and `expLen`, so behaviour is correct today. A reader who trusts the comment, and "aligns" either side or starts using `offTimes`, would get settle counts and frame times that no longer agree.
- **Importance:** 2 — the comment states something false about code far away.
- **Action:** fix
- **Solutions:**
  - **F5.1** Say that only the on-edge rule matches `frameTimes()`, and that the off-edge test is this class's own (stricter) rule for deciding when a pulse is complete.

### F6. `validFrames` is missing from results that have no frames

- **Where:** acq4/devices/Camera/Camera.py:967–977
- **Scope:** in-diff
- **Problem:** `info()` returns `{}` when there are no frames, so `validFrames` is absent. This covers every partial before its first settled frame, and any zero-frame final result. The intent says every result records it. In practice nothing is stored for a zero-frame result, and `settlement()['frames']` carries the count.
- **Importance:** 1 — a literal mismatch with the intent, with almost no effect.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Return `{'validFrames': 0}` (or document that it is absent) when there are no frames.

---

Not verified: I could not run the repository's camera tests here. In the available environment PyQt5 is broken, and under PyQt6 `Mutex(recursive=True)` fails because `QMutex.Recursive` does not exist; that problem predates this change. The edge-detector equivalence and the warning claim come from standalone numpy checks (`/tmp/claude-1000/s/503268760237/scratchpad/camrev/check_edges.py`).
