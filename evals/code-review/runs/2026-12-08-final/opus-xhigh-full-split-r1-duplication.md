# Duplication review: acq4/devices/Camera/Camera.py

Range reviewed: `175c16bf4865ef90eb7ad8f97aedd5739e20091d..8fe76c61063b6a874f7cd31ecf585bdf91723002`, limited to `acq4/devices/Camera/Camera.py`. The local `mini-rig` ref in the worktree points at `0aac326b` (stale), so I used the base commit given in the dispatch. That commit is the second parent of the head merge. Line numbers refer to the head.

### F1. The exposure on-edge rule exists in three copies, and `_ExposureEdges`' docstring misstates what it copies

- **Where:** acq4/devices/Camera/Camera.py:865–903 (`_ExposureEdges`), 1036–1049 (`_computeFrameTimes`), and acq4/devices/Camera/tests/test_camera_partial_results.py:31–43 (`completePulses`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` counts on-edges to decide how many frames are settled. Its rule casts to int32, takes a step > 0.5 as an edge, and counts sample 0 if triggerProtocol is set and the sample is high. The frame times it vouches for come from somewhere else: `_computeFrameTimes` finds on-edges over the whole row with its own copy of that rule. Settled frames are final only while both copies find the same on-edges. Suppose frameTimes' detection changes: a new threshold, a different cast, or different handling of the first pulse under triggerProtocol. Frames would then be published as settled before frameTimes has a pulse for them, so their partial times are extrapolated and change at `getResult()`. Nothing at finish compares frame times (`_isPrefixOf` checks only that the frames are the same objects), so this drift is silent. The tests compare `_ExposureEdges` with `completePulses`, a third copy written from scratch, so they would not catch it either. Only `test_partial_frame_times_are_final_times`, which uses one PRECISE trace, checks against frameTimes. The copies already disagree on paper. The docstring (868–870) says the off-edge rule ("less by more than 0.5") comes from frameTimes, but frameTimes uses `exd < 0.5` (1048), which matches every step that does not rise. In frameTimes, offTimes feed only `txLen`/`expLen`, and nothing reads those, so results are unaffected. The claim is still false: the "complete pulse = on-edge followed by a falling edge" test is a rule of settlement's own and is not inherited from frameTimes.
- **Importance:** 3 — two hand-kept copies must agree for "settled means final" to hold for camera frames, and drift would go undetected.
- **Action:** fix
- **Solutions:**
  - **F1.1** Have `_computeFrameTimes` take its on-edges from one `_ExposureEdges` pass over the whole exposure row: use row 0 of `ex[np.newaxis]`, or let `update()` accept a 1-D row. One class then owns the on-edge rule, and the frozen legacy-oracle tests guard that the output is unchanged.
  - **F1.2** In any case, correct the docstring: only the on-edge rule is shared with frameTimes, and the falling-edge test belongs to settlement.

### F2. `_preciseTimingApplies` restates frameTimes()' choice to use exposure timing

- **Where:** acq4/devices/Camera/Camera.py:831–837 (used at 823 and 841); the original rule is at 1057–1065, with 1028–1031 deciding whether exposure was recorded
- **Scope:** in-diff
- **Problem:** The docstring says it is "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". It does not share frameTimes' predicate, though. It recomputes the answer from `camCmd` and `bufferedChannels`, while frameTimes tests `triggerMode == "Normal" and not triggerProtocol` on `self._task.camCmd` and checks `daqResult.hasColumn("Channel", "exposure")`. The two agree today. The `pass` branch at 1060–1063 invites a change, though ("Can we make a good guess about frame times even without having triggered the first frame?"). If frameTimes gains exposure-derived times for free-running cameras, settlement will still treat every arrived frame as settled on camera timestamps (`SettleSpec(0.0, "camera timestamps")`). Partial frame times would then change at the end with no check. The TaskRunner settle report would also be wrong.
- **Importance:** 3 — a rule kept in two places that must agree, with a visible invitation to change one of them.
- **Action:** fix
- **Solutions:**
  - **F2.1** Write one predicate (for example a module-level `_exposureTimesFrames(camCmd)`) and use it in both `_preciseTimingApplies` and the branch in `_computeFrameTimes`, so the mode rule lives in one place.

### F3. Camera `getResult()` handles a mismatch between partial and final the opposite way from `ResultAccumulator`

- **Where:** acq4/devices/Camera/Camera.py:775–785; acq4/devices/DAQGeneric/resultAccumulator.py:173–175, 190–207; the camera behaviour is pinned by acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** The rule "settled means final, and a disagreement fails loudly" is written twice.
  - `ResultAccumulator._finish` logs an error and raises `RuntimeError`. It also stops waiting on a chunk listener after `_FINISH_LOCK_TIMEOUT`.
  - `CameraTask.getResult` logs a warning and returns a new `CameraTaskResult`. Its `_finish` waits on `result.lock` with no time limit.

  The stated intent says `getResult()` "logs and raises instead of returning a different object". Under the camera's rule, a dock or partial-result handler that holds the partial keeps an object that never completes (`isComplete()` stays False) and differs from the stored result. A DAQ device in the same state fails the task. Each lifecycle is written by hand: the complete flag with its lock-free fast path, the try-lock partial path, and verify-then-complete. The two will keep drifting apart.
- **Importance:** 3 — contradicts the stated failure rule. It is reachable only if frame identity breaks, which the current frame future cannot cause.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Raise as `ResultAccumulator` does (same log level and exception), and change the test to expect the error.
  - **F3.2** Keep the camera fallback on purpose, and say so in the PR description and in a comment at line 777.

### F4. `CameraTask._resultComplete` duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 784–785, 799–805
- **Scope:** in-diff
- **Problem:** The flag is set right after `_finish()` or the `complete=True` constructor has already marked the result complete, so the same fact is stored twice and kept in step by hand. Any later path that completes or replaces `resultObj` has to update both. One example is a reset in `configure()` like `ResultAccumulator.reset()`. If it misses one, the lock-free fast path in `partialResult()` either returns an unfinished object as if it were final, or keeps updating a finished one.
- **Importance:** 2 — a redundant flag with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Replace the flag with `self.resultObj is not None and self.resultObj.isComplete()`. `_finish` sets complete last, after frames and daqResult are final, so the lock-free fast path still works.

### F5. `CameraTaskResult.__init__` repeats what `_clearCaches()` and `_finish()` do

- **Where:** acq4/devices/Camera/Camera.py:918–925 against 927–931 and 954–961; also `getResult` 780–783, which picks the constructor or `_finish` to build the completed result
- **Scope:** in-diff
- **Problem:** The four cache fields are listed in both `__init__` and `_clearCaches`. A cache added to `__init__` alone would never be cleared by partial updates, so the final result could serve values computed from a partial. The completed state is also built in two places: the `complete=True` constructor and `_finish`. The constructor sets the settled count only when `complete` is true, so `CameraTaskResult(task, frames, daq, complete=False)` given non-empty frames would report 0 settled while `frames()` returns them. That breaks the class docstring's promise that `settlement()['frames']` counts `frames()`. Today the only caller passes `[]`.
- **Importance:** 2 — the fix is small and obvious.
- **Action:** fix
- **Solutions:**
  - **F5.1** Have `__init__` call `self._clearCaches()`, then `self._finish(frames, daqResult)` when complete (otherwise set settled to `len(frames)`). `getResult` can then always complete through `_finish`.

### F6. The fact that fixed-count frames arrive only at the end is encoded twice

- **Where:** acq4/devices/Camera/Camera.py:821–822 (`settleSpecs`, keyed on `fixedFrameCount`), 809–811 (`partialResult`, keyed on whether the future has `peekAtResult`)
- **Scope:** in-diff
- **Problem:** The settle report says frames won't update exactly when `fixedFrameCount` is set. Partials skip frames exactly when the future has no `peekAtResult`. The two agree only by accident of the current types: `start()` wraps the fixed-count path in `asynch` (no `peekAtResult`), and `acquireFrames` returns a `FrameAcquisitionFuture` (which has one). If either future type changes, the TaskRunner `!` report contradicts what the partials deliver, and nothing raises an error. It might say frames won't update while they do, or report a 0 s delay while no frame ever arrives.
- **Importance:** 2 — a one-line fix makes both read the same fact.
- **Action:** fix
- **Solutions:**
  - **F6.1** `arrived = self._future.peekAtResult() if self.fixedFrameCount is None else []`.
