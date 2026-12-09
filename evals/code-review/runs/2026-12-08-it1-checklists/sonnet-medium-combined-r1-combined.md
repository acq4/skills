# Review of acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6), lens: correctness + code health

Overall the camera change is carefully built. The settled-frame count follows complete exposure pulses, partial and final frame times agree, and the lock discipline avoids deadlock: `_partialLock` is only try-acquired by the reader and never held while waiting on the camera. The tests are extensive: chunk schedules, straddling pulses, a legacy oracle, a busy-lock reader, and a non-prefix fallback. The findings below are the exceptions.

### F1. `getResult()` silently returns a different object when the final frames don't extend the partial

- **Where:** acq4/devices/Camera/Camera.py:777-781 (the `_isPrefixOf` fallback in `CameraTask.getResult`)
- **Scope:** in-diff
- **Problem:** The stated contract is that the partial result is the final result, and that a disagreement makes `getResult()` log and raise instead of returning a different object. The camera path only logs a warning and builds a new `CameraTaskResult`. Consumers (docks, analysis modules) that kept the partial object then hold frames that are not part of the final result, with no error. The test `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` pins this behaviour, so it is deliberate, but it conflicts with the PR's own "loud failures" rule. The case is unlikely today: `peekAtResult` copies a list of the same Frame objects that `wait()` returns. It would show up if frames were ever copied or filtered between peek and resolve.
- **Importance:** 3 — the behaviour contradicts the stated contract, though the trigger is unlikely.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Raise, matching the DAQ layer's loud-failure rule, and flip the test.
  - **F1.2** Keep the fallback and document in the PR and docstring that camera results are the exception to "partial is final".

### F2. The edge-detection rule is copied three times and the docstring misstates it

- **Where:** Camera.py:865-905 (`_ExposureEdges`), Camera.py:1020-1060 (`_computeFrameTimes`), and `completePulses` in tests/test_camera_partial_results.py
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements how `_computeFrameTimes` finds on-edges (`exd > 0.5`, plus `startsHigh` for sample 0). Two code paths, plus a test oracle, must be kept in step by hand, and settled frame times are only exact if they agree. The docstring says it "uses frameTimes()' edge rule: ... an off-edge, less by more than 0.5". That is not what `_computeFrameTimes` does. It computes `offTimes` with `exd < 0.5`, which is true for almost every sample, and it uses those only for `txLen` and `expLen`, which never feed the frame times. The new off-edge rule (`< -0.5`) is a different, deliberate definition of a "complete pulse". The comment asserts an equivalence that is false, and a later reader will trust it.
- **Importance:** 3 — a false rationale comment and hand-synchronised duplicate logic in the code that decides what is "final".
- **Action:** fix
- **Solutions:**
  - **F2.1** Correct the docstring: on-edges follow `frameTimes()`, and a pulse is complete once a `< -0.5` off-edge follows it.
  - **F2.2** Have `_computeFrameTimes` take its `onTimes` indices from a shared helper that `_ExposureEdges` also uses (a full-array call for the final result, incremental for partials).

### F3. Per-partial consumer calls recompute everything from scratch

- **Where:** Camera.py:980-1000 (`asArray`/`asMetaArray`), `_clearCaches` called from `_updatePartial` (Camera.py:~937-948), `_computeFrameTimes`
- **Scope:** in-diff
- **Problem:** Every change clears `_arr`, `_marr` and `_frameTimes`. A consumer that calls `asMetaArray()` or `asArray()` on each partial re-concatenates all settled frames every time. Example: a 10 s run at 50 fps with 1 MB frames gives 500 frames, 200 partials and about 50 GB of copying in total. The same consumer re-runs `_computeFrameTimes` over the whole exposure row (roughly 10^6 samples) each time, including the unsettled tail. The built-in camera dock reportedly only uses the newest frame, so this affects analysis modules and other programmatic consumers. The cost is quadratic in run length and the docs do not warn about it.
- **Importance:** 2 — only matters if a consumer takes the whole-array path on every partial; the cheap path is `frames()`.
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Document in `CameraTaskResult` that partial consumers should use `frames()` and `frameTimes()`, not `asArray()` and `asMetaArray()`, per partial.
  - **F3.2** Make `_arr` grow incrementally by appending only the new frames.

### F4. Frame times in a partial are computed over the whole exposure row, not just the settled prefix

- **Where:** Camera.py:1020-1030 (`expose = daqResult["Channel":"exposure"]`)
- **Scope:** in-diff
- **Problem:** While running, `_computeFrameTimes` reads the full DAQ array, whose unsettled tail the reader thread is writing at the same time. This is safe only because spurious edges in the tail can only add on-times after the settled ones, and the settled frames take the first on-times. That invariant is not written anywhere and depends on the unsettled fill value. It also makes the mean-of-empty-slice and `framePeriod` extrapolation for extra frames meaningless in partials. Nobody consumes those values yet, since unsettled frames are excluded.
- **Importance:** 2 — it works today; a short comment or a bound at the settled sample count would make it robust.
- **Action:** fix
- **Solutions:**
  - **F4.1** Slice `expose` to `settlement()["exposure"]` samples while the result is incomplete.
  - **F4.2** Add a one-line comment naming the invariant.
