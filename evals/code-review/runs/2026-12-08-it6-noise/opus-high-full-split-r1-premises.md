# Premises review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: premises. Scope: acq4/devices/Camera/Camera.py, with its callers and contracts (partial_results.py, DAQGeneric resultAccumulator, Manager.Task.emitPartialResults, TaskRunner partialUpdateReport, Camera taskGUI) read for context.

### F1. "Settled means final" applied to frame *times* adds a second exposure-edge detector that no in-tree consumer needs, and it already disagrees with the rule it claims to copy

- **Where:** acq4/devices/Camera/Camera.py:818–851 (settleSpecs frames branch, _preciseTimingApplies, _settledFrameCount), 865–903 (_ExposureEdges), 1031–1052 (frameTimes edge rule); acq4/devices/Camera/taskGUI.py:117–132 (the only consumer of camera partials)
- **Scope:** in-diff
- **Problem:** With triggered acquisition plus a recorded exposure channel, a frame counts as settled only after the DAQ has settled a full exposure pulse for it. That way `frameTimes()` on a partial already returns the final times. Supporting this takes about 80 lines: an incremental edge scanner (`_ExposureEdges`), a copy of frameTimes' "precise timing" condition (`_preciseTimingApplies`), the `_settledFrameCount` gating, a three-way `SettleSpec` for frames, and the tests for them (`test_partial_frame_times_are_final_times` and the per-chunking cases). frameTimes() itself still has its own batch implementation, so the same rule now lives in two places, and they can drift.
  - They have already drifted. `_ExposureEdges`' docstring says it uses frameTimes' rule, with "an off-edge, less by more than 0.5". frameTimes actually uses `exd < 0.5` (line 1048), which matches every sample that is not an on-edge, and its off-times only feed `txLen`/`expLen`, which nothing uses.
  - `completePulses()` also requires an off-edge after each on-edge. frameTimes never needs that to assign a frame's time, so frames are held back for one extra exposure.
  - Nothing benefits from it. The only in-tree consumer of camera partials is the camera dock, which shows `frames[-1].data()` and never reads partial times. `AnalysisModule.newPartialFrame` has no in-tree overrides. What users do get is a cost: in the triggered case the live image lags by the DAQ settle delay plus an exposure. If the exposure line is miswired or produces no pulses, the live view stays empty until the task ends, because frames never settle.
  - Pixel data is final as soon as a frame arrives. Only the time axis depends on the DAQ.
- **Importance:** 3 — this contract adds the most camera-specific complexity, and nothing in the tree uses it.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Settle frames as they arrive. Treat time finality separately: a partial's `frameTimes()` returns `precise=False` (camera timestamps) until the result is complete, or the result gets its own `'frameTimes'` settlement component driven by the exposure channel. This removes `_ExposureEdges`, `_preciseTimingApplies` and `_settledFrameCount`.
  - **F1.2** If final partial times are a requirement, keep a single rule: have frameTimes() take on-edges from `_ExposureEdges` run over the full row. That matches how the PR handles the DAQ ("one incremental computation produces both the partial and the final result"). Also drop the off-edge requirement and fix the docstring.

### F2. Camera partials only arrive when some DAQ chunk drives them, but `settleSpecs()` still promises live frames with "camera timestamps" lag

- **Where:** acq4/devices/Camera/Camera.py:793–829 (partialResult docstring, settleSpecs `SettleSpec(0.0, "camera timestamps")`); acq4/Manager.py emitPartialResults (only DAQ reader threads call it); acq4/modules/TaskRunner/TaskRunner.py:33–63 (partialUpdateReport)
- **Scope:** in-diff (settleSpecs); outside-diff (Manager driving model)
- **Problem:** The PR's premise is that partials are driven by DAQ chunks. For the camera, that means frame delivery depends on whether *other* buffered DAQ channels exist in the task. A camera-only protocol, one that just records frames with no DAQ channels, gets no partials at all.
  - In that case, `settleSpecs()` still reports `frames` as updating, with lag of 0 plus the interval. `partialUpdateReport` only shows the red `!` when some component reports that it won't update, so the user sets "Update every", sees no live image, and gets no explanation.
  - The PR lists this limit under "known limits", but the camera's declared specs contradict it.
- **Importance:** 3 — a likely camera use case silently gets no updates, and the UI built to explain missing updates says everything is fine.
- **Action:** fix
- **Solutions:**
  - **F2.1** In `Task.settleSpecs()`, if no device in the task has buffered DAQ channels, report every component as non-updating ("no DAQ channels to drive updates"). The `!` report then tells the truth, and this fixes it for every device, not just the camera.
  - **F2.2** Longer term (log as friction): let the camera's frame future also call `emitPartialResults`, so camera-only tasks get partials.

### F3. The fallback for "final frames do not extend the partial" breaks both the same-object contract and the loud-failure contract, and production code cannot reach it

- **Where:** acq4/devices/Camera/Camera.py:774–785 (getResult), 949–952 (_isPrefixOf); acq4/devices/Camera/tests/test_camera_partial_results.py `test_final_frames_that_do_not_extend_the_partial_give_a_new_object`
- **Scope:** in-diff
- **Problem:** The stated intent says that when settled data disagrees with the final data, "getResult() logs and raises instead of returning a different object". The camera instead logs a warning and returns a new object. The partial object that docks hold (the dock keys on `id(result)`) then stays `isComplete() == False` forever.
  - The branch cannot happen with the real `FrameAcquisitionFuture`. `_frames` only ever grows by append (in the monitor and in `_resolveOnStop`), and `peekAtResult()` returns a copy of that list, so the final list always starts with every frame that was peeked.
  - Fixed-count futures have no `peekAtResult`, so their partial frames are `[]`, which is trivially a prefix.
  - The only test for this branch reaches it by replacing `future._frames` wholesale. So the branch is defensive code with its own test, and it weakens the contract it was meant to protect.
- **Importance:** 2 — unreachable today, but if it is ever reached it quietly breaks the PR's main guarantee.
- **Action:** fix
- **Solutions:**
  - **F3.1** Raise, matching the DAQ path: log the error and raise, rather than returning a new object.
  - **F3.2** Delete `_isPrefixOf`, the fallback and its test, relying on the future's append-only frame list.

### F4. Keeping the same object for the camera adds in-place mutation machinery to a result whose data is just a list of frame references

- **Where:** acq4/devices/Camera/Camera.py:629–632, 764–791, 793–816, 919–958, 1008–1010
- **Scope:** in-diff
- **Problem:** The PR requires the partial result to *be* the final result. For DAQ arrays, filling in place avoids large copies. For the camera, the payload is a list of `Frame` references, and `frames()` already returns a copy of that list, so a snapshot would cost almost nothing.
  - The requirement still brings two layers of skip-if-busy locking (`_partialLock.acquire(blocking=False)` and then `lock.tryLock()`), cache invalidation on every update (`_clearCaches`), separate `_updatePartial` and `_finish` paths, a `complete` constructor flag, and frameTimes split into locked and unlocked halves.
  - The camera's need for it is small: the dock's `(id(result), count)` key, and the uniform contract.
- **Importance:** 2 — a real cost, but keeping one contract across all devices is a reasonable reason to pay it.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Leave it as is for uniformity. If camera results grow more state, consider an immutable `CameraTaskResult(complete=False)` snapshot per partial, with getResult() building the final object.

### F5. `validFrames` is permanent stored metadata that, for cameras, always equals the number of frames stored

- **Where:** acq4/devices/Camera/Camera.py:966–977 (info), 852–862 (storeResult writes info() into every frames file)
- **Scope:** in-diff
- **Problem:** `validFrames` comes from the PR's rule that every result records how much of it is valid (`validSamples`), kept so early stop can be added later. For a DAQ record, `validSamples` can differ from the record length after an early stop. A camera result only ever holds the frames it has, so `validFrames == len(frames) == stored array length` by construction, even after an early stop. It is also missing when there are no frames, because info() returns `{}`.
  - Nothing outside the tests reads it, yet it becomes part of every stored camera file's metadata from now on.
- **Importance:** 2 — trivial to drop now, and a file-format commitment once released.
- **Action:** fix
- **Solutions:**
  - **F5.1** Drop `validFrames` from `info()` and change `test_directly_constructed_result_is_complete` to match. Readers can use the frame axis length.
