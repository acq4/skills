# Review: acq4/devices/Camera/Camera.py

Change: `mini-rig` 175c16bf..`claude/partial-task-results` 8fe76c61. Lens: combined (correctness and code health).

### F1. getResult() quietly returns a new result object when the final frames don't extend the partial

- **Where:** acq4/devices/Camera/Camera.py:775–785, 949–952 (docstring at 765)
- **Scope:** in-diff
- **Problem:** Sometimes the final frame list doesn't start with the frames already published as settled. When that happens, `getResult()` logs a warning and returns a new `CameraTaskResult`. That goes against the PR's own rule ("getResult() logs and raises instead of returning a different object"). It also goes against `ResultAccumulator._fail`, which raises, and against `getResult()`'s docstring ("the object partialResult() returned"). Anyone still holding the published partial is left with a broken object: `isComplete()` never turns True, and its "settled" frames are not the final frames. That includes a partial-result handler or an `AnalysisModule` that kept it. The only signal is a warning. `FrameAcquisitionFuture`'s frame list only ever grows, so this branch can't really be reached today. That makes it a defensive path that hides the very bug it would detect. `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` locks the difference in.
- **Importance:** 3: breaks the PR's stated rule for one device, though it is unlikely to fire.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Log an error and raise `RuntimeError`, as `ResultAccumulator` does, so a camera mismatch is as loud as a DAQ one.
  - **F1.2** Keep returning the frames. State the camera exception in `getResult()`'s docstring and in the PR's rule, and mark the dropped partial (complete it or flag it) so whoever holds it can tell.

### F2. The settlement code repeats frameTimes()' rules in a second place

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 865–903 (`_ExposureEdges`), compared with 1028–1087 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** The camera's "settled means final" promise holds only while the settlement rule agrees with `_computeFrameTimes`. Two places copy its logic:
  - `_preciseTimingApplies` restates frameTimes' trigger condition in a different form: it checks `bufferedChannels` instead of `hasColumn`, and inverts the boolean.
  - `_ExposureEdges` re-implements frameTimes' edge detection, including the special case for the first sample under `triggerProtocol`.

  Only tests keep the copies in step. If a later edit changes frameTimes, settled frames would get times that change when the task completes, with no error. The `triggerProtocol` first-edge rule is one example of such an edit. The docstring has already drifted from the code (F3). The root cause is that `_computeFrameTimes` decides "is timing precise" and "where are the edges" inside the same function that does the arithmetic. This change could not reuse those decisions without refactoring frameTimes, which it kept unchanged so the frozen-oracle tests still apply.
- **Importance:** 2: `test_partial_frame_times_are_final_times` catches the main drift today. The cost is future upkeep.
- **Action:** fix
- **Solutions:**
  - **F2.1** Make `_computeFrameTimes` and the settlement code use one shared predicate, for example a module-level function of `camCmd`. Land it as a `refactor:` commit with no behaviour change.
  - **F2.2** Log the frameTimes monolith in `docs/architecture-friction.md`. One edge-detection helper that both frameTimes and `_ExposureEdges` call would remove the second copy.

### F3. _ExposureEdges waits for an off-edge that frameTimes() never uses, and its docstring misstates frameTimes' rule

- **Where:** acq4/devices/Camera/Camera.py:866–871, 879, 895–897, 901–903; compare 1048–1055 and 1065–1071
- **Scope:** in-diff
- **Problem:** A frame's final time is `onTimes[i]` (`times[:len(onTimes)] = onTimes[:len(times)]`). An on-edge at sample j depends only on samples j-1 and j, so once it is settled it is final. Off-edges feed only `txLen` and `expLen`, which are computed and never used.
  - Even so, a frame settles only after an off-edge follows its on-edge. That costs extra state (`_lastOff` and the `bisect`). It also adds up to one more update interval of lag per frame whenever the camera's readout is shorter than the DAQ's chunk lag.
  - The docstring says the class uses frameTimes()' edge rule, "less by more than 0.5" for an off-edge. frameTimes' actual off-edge rule is `exd < 0.5`, which matches every sample that isn't rising.

  A false explanation on the code that carries the "settled means final" promise will mislead the next reader.
- **Importance:** 2: the extra wait is cautious, not wrong. The problems are a misleading docstring plus state and lag that could be avoided.
- **Action:** fix
- **Solutions:**
  - **F3.1** Count settled on-edges only, drop `_lastOff` and the `bisect`, and update the falling-edge tests.
  - **F3.2** If the off-edge wait is deliberate, explain why in the docstring and stop calling it frameTimes' rule.

### F4. The 'frames' SettleSpec makes frames look more prompt than they are

- **Where:** acq4/devices/Camera/Camera.py:818–829
- **Scope:** in-diff
- **Problem:** The specs understate the lag, and the TaskRunner report repeats that:
  - **Camera-timestamp mode:** frames are declared `SettleSpec(0.0)`. In practice a frame settles only when it arrives, which is exposure plus readout after the acquisition edge. It also needs some DAQ chunk to trigger a partial.
  - **Precise mode:** the delay is the exposure channel's alone. Frames also wait for their exposure to end (F3) and for the frame itself to arrive.
  - **Lag shown in TaskRunner:** the expected lag is shown as `updateInterval + delay`, so a 500 ms exposure is shown as about 50 ms.
  - **Camera-only protocol:** there is no chunked DAQ, so no partial ever arrives. The frames are still listed as updating, so the `!` button stays hidden.
  - **NiDAQ chunking off:** when the update interval is at least the acquisition length, the button does appear. But the camera row still promises a lag of about one update interval, which contradicts the NiDAQ row.

  The PR lists "no buffered DAQ, no partials" as a known limit, and the report says otherwise.
- **Importance:** 2: only an informational tooltip is wrong. It misleads but harms no data.
- **Action:** fix
- **Solutions:**
  - **F4.1** Add the camera's exposure time (from the task's params or `dev.getParam('exposure')`) to the frames delay in both modes, and say so in the reason text.
  - **F4.2** Have `Manager.Task.settleSpecs` mark every component as not updating when no device installed a chunk handler. This is outside this file.

### F5. A loud DAQ failure in getResult() leaves the camera un-restored

- **Where:** acq4/devices/Camera/Camera.py:766–790
- **Scope:** in-diff
- **Problem:** `DAQGenericTask.getResult()` can now raise `RuntimeError` on purpose. It does so when the partial and final data disagree, or when a listener holds the result for more than 2 s. It is the first call in `CameraTask.getResult()`. It comes before `_future.stop()` and before the block that stops and restarts the camera, and there is no `try/finally`. So the error leaves the camera in the wrong state:
  - A camera that was live and was restarted for the task stays stopped, because `stop()` already called `stopCamera()`.
  - A camera that was idle before the task keeps running.

  Older error sources had the same gap, for example the `_future.wait` timeout. This PR adds new ones on purpose.
- **Importance:** 2: it takes a bug to trigger, but the camera is then in the wrong state for the next task.
- **Action:** fix
- **Solutions:**
  - **F5.1** Move the future stop and the device restore into a `finally` block, so they run whether or not the DAQ or frame result can be completed.
