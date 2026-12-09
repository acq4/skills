# Correctness review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: correctness. Scope: `acq4/devices/Camera/Camera.py`. I traced callers in Manager.Task, NiDAQ `_onChunk`, ResultAccumulator, FrameAcquisitionFuture and the camera dock.

What holds up: the settled-frame rule is sound. In precise mode frame k's time is `onTimes[k]`. A frame is published only once at least k+1 complete pulses lie inside the settled exposure prefix, so its partial time equals its final time. The zero-filled unsettled tail adds edges only after that prefix. `peekAtResult()` and `wait()` share one append-only list, so the partial frames are an identity prefix of the final frames. The lock order is safe: the reader thread only ever takes `_partialLock` and `result.lock` without blocking, and `getResult()` runs after `stop()` has joined the readers.

Tests run on a `git archive` copy of head, in the `acq4` env: `test_camera_partial_results.py` passed 36/36. I could not run `test_camera_task_mock.py` or `test_camera_task_gui.py` because the local Qt plugin is broken (the platform plugin aborts).

### F1. The camera says frames update live even when nothing in the task can deliver partials, so TaskRunner's `!` stays hidden

- **Where:** acq4/devices/Camera/Camera.py:818–829 (`settleSpecs`); acq4/devices/Camera/tests/test_camera_partial_results.py:187 asserts this behaviour
- **Scope:** in-diff
- **Problem:** Partials come only from NiDAQ `_onChunk`. SuperTask starts its reader only when the task has buffered inputs (`if self._chunkHandler is not None and self.raw`). Outside fixed-frame-count and precise mode, `settleSpecs()` always returns `frames: SettleSpec(0.0, "camera timestamps")`, even when the camera has no buffered input of its own and nothing else in the task has one. Examples: a camera-only task, or a free-running camera with only DAQ output waveforms such as an LED stimulus. In those tasks no partial ever arrives. The only spec says "updates", so `partialUpdateReport()` returns '' and the red `!` stays hidden. The user picks "Update every 50 ms", sees no live frames, and gets no explanation. Warning about exactly this case is what the indicator is for.
- **Importance:** 3 — the user-facing report gives a false "will update" in a realistic imaging setup.
- **Action:** fix
- **Solutions:**
  - **F1.1** In Manager `Task.settleSpecs()`, add a task-level `''` SettleSpec(inf, "no buffered DAQ input drives partial results") when no device task chunks.
  - **F1.2** In `CameraTask.settleSpecs()`, mark frames inf when neither this task nor any sibling DAQ task in `parentTask().tasks` has buffered input channels.

### F2. The frames SettleSpec understates lag by at least the exposure time plus readout

- **Where:** acq4/devices/Camera/Camera.py:822–828
- **Scope:** in-diff
- **Problem:** TaskRunner shows `updateInterval + delay` as the "expected lag". In precise mode the camera reports only the exposure channel's DAQ delay. Yet frame k settles only after its exposure ends (`completePulses` requires the off-edge) and after the camera has delivered it (`min(nArrived, …)`). In camera-timestamp mode it reports 0.0, but frames arrive only after exposure and readout. With 100 ms exposures the report understates the lag by more than 100 ms.
- **Importance:** 2 — informational display only, but the figure is wrong in a predictable direction.
- **Action:** fix
- **Solutions:**
  - **F2.1** Add the configured exposure time to the frames delay (and say so in `reason`), or label it as a lower bound.

### F3. Final frames that do not extend the partial produce a new object with a warning, contrary to the stated loud-failure contract

- **Where:** acq4/devices/Camera/Camera.py:775–784; test_camera_partial_results.py `test_final_frames_that_do_not_extend_the_partial_give_a_new_object`
- **Scope:** in-diff
- **Problem:** The stated intent says "If settled values … disagree with the final data … `getResult()` logs and raises instead of returning a different object." ResultAccumulator does raise. The camera instead logs at warning level and returns a fresh `CameraTaskResult`. Any consumer holding the partial object (the intent says "the partial result *is* the final result") then holds an object that never becomes complete, and whose published "settled" frames differ from what was stored. With the real append-only `FrameAcquisitionFuture` this path should be unreachable. If it ever fires, though, it means settled values were wrong, and the code hides that.
- **Importance:** 2 — unreachable in practice today, but it breaks the PR's own contract, and a test now locks that in.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Log at error level and raise `RuntimeError`, as ResultAccumulator `_fail` does, and change the test to expect the raise.
  - **F3.2** If leniency for the camera is intended, state the exception in the PR description and the `getResult()` docstring.

### F4. If the DAQ part of `getResult()` raises, the camera is never restored and the frame future never stopped

- **Where:** acq4/devices/Camera/Camera.py:766–790
- **Scope:** in-diff
- **Problem:** `daqResult = DAQGenericTask.getResult(self)` comes first. The `_future.stop()` call and the `_dev_needs_restart`/`_dev_was_running` restore block come later, and nothing is in a `try/finally`. The PR adds new deliberate raise paths to that DAQ call: settled-value mismatch, layout mismatch, and the listener lock timeout. When one fires, a camera that `stop()` halted for the task stays stopped, so the live view is frozen after the task. The monitor thread also keeps waiting for a frame newer than `_stopTime` until its 10 s timeout. The structure is old; this PR makes it reachable on purpose.
- **Importance:** 2 — it only happens on an already-failing task, but it leaves the device state wrong for the next run.
- **Action:** fix
- **Solutions:**
  - **F4.1** Put `_future.stop()` and the camera-restore block in a `finally` around the result assembly.

### F5. `frameTimes()` / `asMetaArray()` on an early partial emit three RuntimeWarnings, and the tests suppress them

- **Where:** acq4/devices/Camera/Camera.py:1053–1077 (`expLen` mean of an empty slice; `framePeriod` 0/0 when `len(times) == 1`); test_camera_partial_results.py:23–28 and test_camera_task_mock.py:44–48 (`_quietMeans`)
- **Scope:** in-diff
- **Problem:** I checked this with a script. In precise mode, the first partial with one settled frame and one detected on-edge emits "Mean of empty slice" and two "invalid value encountered in scalar divide" warnings from `frameTimes()`. Before this PR that needed a single-frame acquisition. Now it happens on most precise-mode runs for any consumer that reads times or `asMetaArray()` while the task runs, and the intent advertises programmatic consumers. The values are unaffected, since the NaNs feed unused variables or a loop that does not run. The new tests hide the warnings with an autouse `simplefilter('ignore', RuntimeWarning)` instead of fixing them.
- **Importance:** 2 — noisy logs on a common path, with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F5.1** Compute `expLen`/`txLen` only when there are enough edges (or drop them, since they are unused), compute `framePeriod` only when `len(times) > 1`, and remove the test-wide warning filter.

### F6. Precise-mode frame settling is never tested against a real DAQ result, and a silent `.get(…, 0)` would hide a break

- **Where:** acq4/devices/Camera/Camera.py:839–850 (`settlement().get("exposure", 0)`, `listColumns("Channel").index("exposure")`); acq4/devices/Camera/tests/test_camera_task_mock.py:67, 86–88
- **Scope:** in-diff
- **Problem:** `_settledFrameCount` relies on ResultAccumulator naming settlement keys and rows by the DAQGeneric channel name, and putting the Channel axis first. Only `SyntheticDaq` exercises it, and `SyntheticDaq` copies those conventions by hand. The one end-to-end test (MockCamera through Manager.Task and mock NiDAQ) notes that TriggerStart partials see no pulses and asserts only `prev <= len(finalFrames)`. So no test checks that any frame settles in precise mode through the real accumulator. If the accumulator ever keyed settlement differently, `.get("exposure", 0)` would quietly return 0. Live frames would stop updating in every triggered acquisition and every test would still pass.
- **Importance:** 2 — today's code is consistent, but this core new behaviour has no test that would catch it breaking.
- **Action:** fix
- **Solutions:**
  - **F6.1** Add an integration test that feeds `CameraTask.partialResult()` a real `ResultAccumulator` result with a pulsed exposure row and asserts that `settlement()['frames']` becomes > 0 mid-run. Also replace `.get("exposure", 0)` with a lookup that raises when the key is missing.

### F7. The `_ExposureEdges` docstring misstates `frameTimes()`'s off-edge rule

- **Where:** acq4/devices/Camera/Camera.py:865–871 vs 1048
- **Scope:** in-diff
- **Problem:** The docstring says the class "uses CameraTaskResult.frameTimes()' edge rule … (an off-edge, less by more than 0.5)". In fact `frameTimes()` finds off-edges with `exd < 0.5`, which counts every non-rising sample. The class's `< -0.5` is the sensible rule, and the result is unaffected because `frameTimes()` uses off-times only for its unused `txLen`/`expLen`. Still, the comment claims an equivalence that does not hold. A maintainer who "aligns" one rule with the other would act on a false premise.
- **Importance:** 2 — the comment is inaccurate where it explains why the code is correct; the fix is one line.
- **Action:** fix
- **Solutions:**
  - **F7.1** Reword it: the on-edge rule matches `frameTimes()`, and off-edges are true falling edges (frame times do not depend on off-edges).
