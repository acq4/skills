# Review: partial task results, `acq4/devices/Camera/Camera.py`

- **Lens:** combined (correctness + code health)
- **Range:** `mini-rig` @ 175c16bf..`claude/partial-task-results` @ 8fe76c61 (175c16bf is the merge base)
- **Scope:** `acq4/devices/Camera/Camera.py`. I also read callers and collaborators: `DAQGenericTask`/`ResultAccumulator`, `partial_results.py`, `Manager.Task`, Camera `taskGUI.py`, the camera tests and fakes.
- **Checks run:** I exported head to a scratch tree and ran `test_camera_partial_results.py`: 36 passed. Probes on that tree:
  - Partial vs final frame times are bit-identical in TriggerStart, triggerProtocol and Normal modes, at 1-, 7- and 111-sample chunks.
  - Settling frames on the rising edge alone keeps them bit-identical too (see F3).
  - `frameTimes()` on the first one-frame partial emits numpy RuntimeWarnings (see F5).

I found no present-day bug where a published settled value changes. The findings below are about contract consistency, duplicated rules that could drift, and small hazards.

### F1. On a mismatch, getResult() returns a different object with a warning, which contradicts the PR's rule to log and raise

- **Where:** acq4/devices/Camera/Camera.py:775–785 (fallback at 777–779). Test: acq4/devices/Camera/tests/test_camera_partial_results.py:310
- **Scope:** in-diff
- **Problem:** The PR says the partial object *is* the final object, and that when they disagree `getResult()` "logs and raises instead of returning a different object". `ResultAccumulator._fail` does exactly that for DAQ data. The camera does the opposite: if the final frames do not extend the partial's frames, it logs a warning and returns a new `CameraTaskResult`. Anything that still holds the partial object then has one that never reaches `isComplete()` and silently differs from what `handleResult()` receives. That includes TaskRunner docks (the camera dock keys on `id(result)`) and partial-result handlers. With the real `FrameAcquisitionFuture` this branch cannot run: `peekAtResult()` copies an append-only list, and `wait()` returns that same list. Only `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` reaches it, by editing a fake's private `_frames`. So this is defensive code that teaches readers the wrong failure rule.
- **Importance:** 3. It contradicts the stated loud-failure contract. It is harmless today only because it cannot trigger.
- **Action:** fix
- **Solutions:**
  - **F1.1** Log an error and raise `RuntimeError`, as `ResultAccumulator._fail` does, and change the test to expect the raise.
  - **F1.2** Remove the prefix check and fallback entirely, and state in a comment that `FrameAcquisitionFuture`'s frame list is append-only.

### F2. Frame-time settlement copies frameTimes()'s rules by hand, and nothing checks that settled times stay final

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 839–850, 865–903 (`_ExposureEdges`), 1028–1048 and 1057–1065 (`frameTimes`)
- **Scope:** in-diff
- **Problem:** Two pieces of new code decide whether a frame is settled, and both re-derive rules that live in `frameTimes()`:
  - `_preciseTimingApplies()` re-derives `frameTimes()`'s `triggerMode == "Normal" and not triggerProtocol` branch and its exposure-column test.
  - `_ExposureEdges` re-implements the int32 on-edge rule and the `triggerProtocol and ex[0] > 0.5` special case.

  The docstrings point from the new code to `frameTimes()`, but `frameTimes()` has nothing pointing back. Suppose someone changes `frameTimes()`, for example by filling in the Normal-mode estimate its `pass` branch invites. The partial path keeps the old rules and publishes "settled" frame times that the final result then rewrites. Nothing would catch this:
  - `CameraTask.getResult()` checks only frame identity, never that settled frames' times are unchanged. The DAQ side does check settled values (`_sameValues`).
  - The only test that compares partial and final times (`test_partial_frame_times_are_final_times`) runs in TriggerStart mode only.

  Today the copies agree (probe above), so this is a maintenance hazard, not a current bug. It costs whoever next changes camera frame timing: they must update three places plus the frozen oracle in `tests/legacy_camera_result.py`, and nothing fails if they miss one.
- **Importance:** 3. Silent drift would break "settled means final" for camera frame times.
- **Action:** fix
- **Solutions:**
  - **F2.1** Give each rule one home. Add a shared `_cameraTriggered(camCmd)` predicate for `_preciseTimingApplies()` and `frameTimes()`. Have `frameTimes()` take its on-edges from `_ExposureEdges` run over the whole row (`timeVals[edges.onEdges]`).
  - **F2.2** In `getResult()`, before `_finish()`, keep the partial's settled frame times. Log and raise if the final `frameTimes()` changes them, matching the DAQ side's check.
  - **F2.3** Extend `test_partial_frame_times_are_final_times` to triggerProtocol and Normal modes.

### F3. `_ExposureEdges` misstates frameTimes()'s off-edge rule, and frame times don't use off-edges at all

- **Where:** acq4/devices/Camera/Camera.py:866–871, 878–879, 895–897, 901–903 (and `import bisect`, line 3); compare 1048
- **Scope:** in-diff
- **Problem:** The docstring says the class follows `frameTimes()`'s edge rule, with an off-edge being a sample "less by more than 0.5". `frameTimes()` actually uses `exd < 0.5` (line 1048). That matches every sample that doesn't rise, and it feeds only `txLen`/`expLen`, which are never used. Frame *i*'s time is `onTimes[i]`, which is final as soon as on-edge *i* falls in the settled prefix, because both samples of the edge are settled. Waiting for a later falling edge (`_lastOff`, `bisect`, `completePulses`) adds state and an unverified claim without making any published time more final. I monkeypatched `completePulses()` to `len(self._onEdges)`: partial times stayed bit-identical to final in both precise modes at 1-, 7- and 111-sample chunks, and frames settled sooner. A maintainer who trusts the docstring and makes one side "match" the other is chasing a rule that doesn't exist.
- **Importance:** 2. A misleading comment plus a little unneeded machinery, with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F3.1** Settle on rising edges, `min(nArrived, len(onEdges))`. Drop `_lastOff`, `completePulses()` and `bisect`, reword the docstring, and update `test_pulse_straddling_chunk_boundary_settles_on_its_falling_edge`.
  - **F3.2** If waiting for the whole pulse is intended, keep it, but make the docstring say why and drop the claim that it mirrors `frameTimes()`.

### F4. Fixed-frame-count acquisitions are detected two different ways

- **Where:** acq4/devices/Camera/Camera.py:809–811, 821–822
- **Scope:** in-diff
- **Problem:** `settleSpecs()` decides that frames won't update from `self.fixedFrameCount is not None`. `partialResult()` decides there are no frames to peek from whether the future happens to have a `peekAtResult` attribute. They agree only because `start()` uses `asynch(driverSupportedFixedFrameAcquisition)` for fixed counts. `FrameAcquisitionFuture` also supports fixed counts and does have `peekAtResult()`. If `start()` switched to `dev.acquireFrames(n=...)`, partials would publish frames as settled while `settleSpecs()`, and so the TaskRunner `!` report, still said "frames arrive when acquisition ends".
- **Importance:** 2. One fact read from two signals, with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Use `arrived = self._future.peekAtResult() if self.fixedFrameCount is None else []` and drop the `getattr` duck-typing.

### F5. frameTimes() on an early partial emits numpy RuntimeWarnings, and the tests suppress them module-wide

- **Where:** acq4/devices/Camera/Camera.py:1051–1055, 1073–1077. Tests: test_camera_partial_results.py:24–28, test_camera_task_mock.py:45–48
- **Scope:** in-diff. This change re-indented the body; the arithmetic itself predates it.
- **Problem:** Partials make degenerate inputs routine. In precise mode, the first partial with one settled frame has `len(onTimes) == 1`. So `expLen` takes the mean of an empty slice, and `framePeriod` computes 0/0. A probe on the head tree (TriggerStart) confirmed it: the first `frameTimes()` call on that partial emits "Mean of empty slice." and two "invalid value encountered in scalar divide" warnings. `txLen` and `expLen` are never used, so most of the noise comes from dead code. The tests hide it with `warnings.simplefilter('ignore', RuntimeWarning)` fixtures applied to every test in the module, which would also hide any new warning from the new code. No in-tree dock calls `frameTimes()` on a partial. Any programmatic consumer that reads `asMetaArray()`/`frameTimes()` mid-run, as the PR invites, gets these warnings.
- **Importance:** 2. Log noise plus blanket test suppression, with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F5.1** Delete the unused `txLen`/`expLen` lines. Compute the camera-time `framePeriod` only when `len(times) > 1`. Then narrow or remove the tests' RuntimeWarning filters.

### F6. CameraTask doesn't reset its per-run state in configure(), unlike the DAQ and laser state this PR resets

- **Where:** acq4/devices/Camera/Camera.py:629–632, 646–717
- **Scope:** in-diff
- **Problem:** This PR resets per-run result state in `configure()` for `DAQGenericTask` (`_resultAcc.reset()`, DAQGeneric.py:297) and `LaserTask` (`_laserResult = None`, Laser.py:843). `Manager.Task.execute()` can run the same device tasks again: TestPulse re-executes its cached `_lastTask`, and `execute()` now calls `_resetPartialResults()`. `CameraTask` keeps `resultObj`, `_resultComplete` and `_exposureEdges` from the previous run. A second `execute()` would therefore:
  - return the first run's completed result from both `partialResult()` and `getResult()`;
  - skip the camera stop/restart block in `getResult()`;
  - start with the edge scanner already past the new trace.

  `resultObj` wasn't reset before this change either, and no in-tree caller re-executes a camera task, so this is latent.
- **Importance:** 2. Latent, but it breaks the pattern the PR sets for DAQ and laser tasks, and the fix is a few lines.
- **Action:** fix
- **Solutions:**
  - **F6.1** Reset `resultObj`, `_resultComplete` and `_exposureEdges` at the start of `configure()`.

### F7. If DAQGenericTask.getResult() raises, the camera stop/restart is skipped

- **Where:** acq4/devices/Camera/Camera.py:766–790
- **Scope:** outside-diff (the call order is unchanged)
- **Problem:** The PR makes the DAQ `getResult()` raise on purpose: `ResultAccumulator._fail` raises on a layout mismatch, on changed settled values, and on a chunk-listener lock timeout. `CameraTask.getResult()` calls it first, with no `try/finally`. On a raise, the future is never stopped and lines 786–790 never run. A camera that was running before a task that needed a restart stays stopped, and a camera started for the task keeps running. Those raise paths are meant to be unreachable, so this only matters after something else has already failed.
- **Importance:** 2. Device state is left half-updated after a failure path that this PR adds.
- **Action:** ignore
- **Solutions:**
  - **F7.1** If `getResult()` is touched again, wrap the DAQ and frame collection in `try/finally` so the restore block always runs.

### F8. asArray()/asMetaArray() on a partial re-copy every settled frame after each update

- **Where:** acq4/devices/Camera/Camera.py:933–947, 979–1002
- **Scope:** in-diff
- **Problem:** `_updatePartial()` clears every cache whenever a frame settles. A consumer that calls `asMetaArray()` on each partial therefore re-concatenates all frames each time, which is quadratic in frame count. Take 10 s at 50 fps with 512×512 uint16 frames and 50 ms updates: about 200 calls averaging about 125 MB each, roughly 25 GB copied. If that happens in a partial handler, it runs on the DAQ reader thread and delays every other handler. No in-tree consumer does this (the camera dock uses `frames()[-1]`). But the PR offers partials to programmatic consumers, and `asMetaArray()` is the obvious way to get frames with their times.
- **Importance:** 2. The cost is real, but only for a usage pattern nobody has yet.
- **Action:** ignore
- **Solutions:**
  - **F8.1** Document on `CameraTaskResult` that `asArray()`/`asMetaArray()` copy all settled frames, and point mid-run readers at `frames()`.
  - **F8.2** If such a consumer appears, append newly settled frames to the cached array instead of discarding it.

### F9. `validFrames` always equals the number of frames in the result

- **Where:** acq4/devices/Camera/Camera.py:967–977
- **Scope:** in-diff
- **Problem:** DAQ rows are fixed-length arrays, where `validSamples` could mark a valid prefix. A camera result has no padding, so `validFrames` is `len(frames)` by construction and equals the stored MetaArray's first dimension, now and under any future early stop. It adds a second copy of one fact to every stored camera file's metadata and to `info()` for all callers.
- **Importance:** 1. Harmless redundancy, kept for symmetry with `validSamples`.
- **Action:** ignore
- **Solutions:**
  - **F9.1** Leave it, or describe it in the docstring as an alias of the frame count so nobody expects it to differ.
