# Premises review: acq4/devices/Camera/Camera.py

Change: `mini-rig` 175c16bf..`claude/partial-task-results` 8fe76c61 (merge-base is the base commit). Lens: premises. Scope: `acq4/devices/Camera/Camera.py`. Other files were read only to check who relies on the camera's contracts.

### F1. The camera keeps "the partial result is the final object" at real cost, then drops it on mismatch anyway

- **Where:** acq4/devices/Camera/Camera.py:629–631, 764–791 (fallback at 776–783), 793–816, 913–962, 1008–1010; acq4/devices/Camera/taskGUI.py:120; acq4/devices/DAQGeneric/resultAccumulator.py:183–226 (for comparison)
- **Scope:** in-diff
- **Problem:** Because the partial and the final result have to be the same object, `CameraTask`/`CameraTaskResult` need a second state machine: the `_resultComplete` flag; a `_partialLock` taken with a non-blocking acquire and a double-checked completion test; a `complete=` constructor flag; `_updatePartial`, which skips silently when `tryLock` fails and clears every lazy cache whenever frames grow; `_isPrefixOf`; `_finish`; and a `frameTimes()` that now holds the lock for the whole computation. This is most of the thread-coordination code in the file. In the tree, nothing depends on the identity for camera results. The camera dock uses `id(result)` only to skip duplicate repaints (taskGUI.py:120), `handleResult` redraws from whatever final object it receives, and no analysis module overrides `newPartialFrame`. The code also gives up the contract when it is tested. If the final frames do not extend the partial, `getResult()` logs a warning and returns a *new* object (776–783, tested by `test_final_frames_that_do_not_extend_the_partial_give_a_new_object`). The stated intent says getResult() "logs and raises instead of returning a different object", and `ResultAccumulator._finish` does exactly that through `_fail`. So the camera pays for the identity but does not guarantee it. A programmatic consumer that does what the docs invite, keeping the live partial and waiting for `isComplete()`, waits forever on that path.
- **Importance:** 3. A sizeable share of the camera diff's locking and caching serves a guarantee no consumer uses, and the change applies that guarantee inconsistently.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Drop the identity for camera results. `partialResult()` would return a fresh `CameraTaskResult(self, settledFrames, DAQGenericTask.partialResult(self), complete=False)` with its settled count set, and `getResult()` would go back to building the result once, as before the change. `_resultComplete`, `_partialLock`, `_updatePartial`, `_isPrefixOf`, `_finish` and the cache invalidation all disappear. The DAQ part inside the snapshot stays the live `TaskResultArray`. Snapshots also make camera partials safe to read after a handler returns, which TaskRunner's queued GUI dispatch already does. This needs the `Device.partialResult` docstring weakened to "an object shaped like getResult()'s, the same object where the result is a preallocated array", and the dock's repaint key reduced to the settled count.
  - **F1.2** If identity is meant to be a hard contract, make the mismatch path raise as `ResultAccumulator._fail` does, so every device fails the same way, and update the test.

### F2. Holding frames back until the exposure pulse settles guarantees final partial frame times that nobody reads, and it does so by copying frameTimes()' edge rule, which has already drifted

- **Where:** acq4/devices/Camera/Camera.py:818–829, 831–837, 839–850, 865–903, 1036–1071
- **Scope:** in-diff
- **Problem:** The premise "settled means final", applied to *derived* frame times, forces three things: `_preciseTimingApplies` (a copy of frameTimes()' branch conditions), `_ExposureEdges` (an incremental second implementation of frameTimes()' edge detection, with its own state), `_settledFrameCount`, and a three-way `'frames'` SettleSpec. Covering them takes about 150 lines of tests (pulse traces, chunk schedules, a from-scratch `completePulses` oracle).
  - **Who relies on it:** no in-tree consumer reads partial camera times. The dock shows only `frames[-1].data()`.
  - **Copies already disagree:** `_ExposureEdges`' docstring says it uses frameTimes()' rule, with an off-edge meaning "less by more than 0.5". frameTimes() actually uses `exd < 0.5` (line 1048), and its off-times feed only `txLen`/`expLen` (1052, 1055), which nothing uses. Frame times depend only on on-edges (1041, 1069–1071). So `completePulses()`' requirement for a falling edge corresponds to nothing in the final timing.
  - **Nothing catches drift:** no runtime check ties the copies together. `ResultAccumulator` verifies DAQ settled values against the final data, but `getResult()` does not compare settled frame times with final ones. If frameTimes() changes, cameras silently break "settled means final".
  - **Untested on hardware:** by the PR's own account this is the one path never run on real hardware.
  - **What dropping it would cost:** frames reach the live view up to about one update interval sooner, and partial `frameTimes()` would become provisional.
- **Importance:** 3. About 65 lines of intricate code, plus a matching test burden, protect a property no consumer uses, and nothing keeps the duplicated rule honest.
- **Action:** fix
- **Solutions:**
  - **F2.1** Keep the guarantee but make one rule serve both paths. Factor frameTimes()' on-edge extraction (including the triggerProtocol sample-0 case) into one helper. Call it from frameTimes() and from the settled count, and require only a settled on-edge. Recomputing over the settled prefix on every partial, with no `_ExposureEdges` state, costs about 1.2 ms per partial at 500k samples and 2.5 ms at 1M (measured with numpy here). If long, high-rate records matter, keep incremental scanning, but through the shared helper.
  - **F2.2** Weaken the premise. Frames settle on arrival, since pixel data is final then. Document partial `frameTimes()`/`asMetaArray()` as provisional, or have them return None until `isComplete()`. Delete `_ExposureEdges`, `_settledFrameCount` and `_preciseTimingApplies`; `'frames'` would be `inf` for fixed-count acquisitions and `0.0` otherwise.
  - **F2.3** Whichever option stays, have `getResult()` check that the published settled frames' times equal the final ones, as `ResultAccumulator` does for samples, so a drifted rule fails loudly.

### F3. The camera says its frames update live in tasks where no partial will ever be emitted

- **Where:** acq4/devices/Camera/Camera.py:818–829 (line 828); acq4/drivers/nidaq/SuperTask.py:248–257, 346; acq4/devices/NiDAQ/nidaq.py:254–264, 292, 322–324; acq4/devices/Camera/tests/test_camera_partial_results.py:184
- **Scope:** in-diff (the root cause is outside the diff)
- **Problem:** Under the design, only NI-DAQ chunk readers emit partials, and a reader starts only when the NI task has input channels: `self.raw` holds ai/di buffers only. Each device states its SettleSpec from local knowledge. The camera returns `SettleSpec(0.0, "camera timestamps")` whenever it is neither fixed-count nor precise. That includes a camera with no DAQ channels (the test asserts this) and a camera whose only DAQ channel is a `do` trigger. In those cases an output-only NI task reports `{}`, so TaskRunner's red `!` stays hidden while the camera dock never updates. The `!` exists to flag exactly this situation. The PR's known-limits note ("tasks with no buffered DAQ channels get none") also understates the gap, because buffered *output* channels do not drive partials either.
- **Importance:** 2. The live-update report fails silently, but only for imaging tasks that record no DAQ input.
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Make `Manager.Task.settleSpecs()` mark every component as not updating when no device will drive emission. This needs NiDAQ to report whether it installed a chunk handler (outside the diff).
  - **F3.2** Drive emission from a task-level timer at `updateInterval` instead of from DAQ chunks. Camera-only tasks would then get partials too, and camera specs would become true locally (larger, outside the diff).

### F4. `validFrames` adds permanent metadata that can never carry information for cameras

- **Where:** acq4/devices/Camera/Camera.py:967–977, 852–862; acq4/devices/Camera/tests/test_camera_partial_results.py:198–206
- **Scope:** in-diff
- **Problem:** The stated rationale is that `validSamples`/`validFrames` should be permanent metadata, so that early stop can be added later. That only helps when the stored array is preallocated and can be longer than its valid part, as DAQ results are. Camera results are a growing list of frames. `validFrames` always equals `len(frames)`, the frame-axis length of the stored MetaArray, both in partials and in the final result. Still, it changes the info written for every stored camera recording (via `asMetaArray()` and `info()` in `storeResult`), and the legacy-equivalence tests have to pop it before comparing.
- **Importance:** 2. It is a small, speculative format change with no information content, and the fix is easy.
- **Action:** fix
- **Solutions:**
  - **F4.1** Drop `validFrames` from `CameraTaskResult.info()`, keep `validSamples` for DAQ results, and add a camera equivalent only if early stop ever preallocates frames.
