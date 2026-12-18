# Premises review — acq4/devices/Camera/Camera.py (175c16bf..8fe76c61)

Lens: premises. Line numbers refer to the head commit 8fe76c61.

Who uses camera partials, traced to the end: `CameraTask.partialResult()` is called only by `Manager.Task._emitPartialResults` (Manager.py:1411). From there, results go to TaskRunner → `CameraTaskGui.handlePartialResult` (taskGUI.py:117–124) and to `sigPartialFrame` → `AnalysisModule.newPartialFrame`. No analysis module overrides `newPartialFrame` (the base is a no-op), and nothing else in the tree calls `partialResult()`, `settlement()` or `frameTimes()` on a camera partial. So the only real consumer is the dock. It uses `frames()[-1].data()` for the live image (taskGUI.py:126–132) and `daqResult()` for the DAQ traces. It never reads frame times, `asMetaArray()` or `info()` on a partial.

### F1. Holding frames back until their exposure timing settles costs the most machinery, and its only consumer never reads frame times

- **Where:** acq4/devices/Camera/Camera.py:818–850 (`settleSpecs` exposure branch, `_preciseTimingApplies`, `_settledFrameCount`), 865–903 (`_ExposureEdges`), 632 (`_exposureEdges`), 812–813 (the call site in `partialResult`). Test support exists only for this: `camera_fakes.py` `SyntheticDaq`/`pulseTrace`, and `test_camera_partial_results.py` `test_partial_frame_times_are_final_times` plus the settle-count tests.
- **Scope:** in-diff
- **Problem:** The stated intent says "frames count as settled only once the DAQ exposure data explaining their timing has settled". That one rule is why the change has a second, incremental exposure-edge detector. The detector is hand-kept in step with the edge rule in `_computeFrameTimes()` (1037–1050), and the docstring at 868–871 already describes that rule wrongly (see F4). The rule also brings an exposure-dependent `SettleSpec` for `'frames'`, a per-task edge cache, and a synthetic-DAQ test harness. What the rule buys: `frameTimes()` on a partial result gives final times. Nobody calls it. The dock shows pixel data, and pixel data is final the moment a frame arrives. So in triggered mode with an exposure channel, the rule only makes the dock's live image lag by at least one DAQ chunk plus one exposure, with no gain. "Programmatic consumers" of live, precise frame times are hypothetical. Such a consumer can already get frames from `camera.sigNewFrame`/`acquireFrames`, and precise times from the final result.
- **Importance:** 4. About 70 lines of production code plus a test harness exist only to serve a guarantee that nothing consumes, and the guarantee makes the one real consumer slower.
- **Action:** ask_human (it challenges a rule stated in the intent)
- **Solutions:**
  - **F1.1** Count a frame as settled when it arrives: `settlement()['frames']` = frames received. Frame *times* stay provisional until `isComplete()`. Either `frameTimes()` on an incomplete result returns camera timestamps with `precise=False`, or the docstring says times are final only once complete. This deletes `_ExposureEdges`, `_settledFrameCount`, `_preciseTimingApplies`, `_exposureEdges`, the `bisect` import, the exposure branch of `settleSpecs` (`'frames'` becomes `0.0`, or `inf` for a fixed frame count) and the synthetic-DAQ tests. It is better than keeping the rule: it removes the duplicated edge logic instead of maintaining it, and the dock gets frames sooner.
  - **F1.2** Keep the rule but make it cheaper, as in F4: count on-edges only.

### F2. The "partial result *is* the final result" identity contract buys the camera nothing and forces a mutable, double-try-locked result object

- **Where:** acq4/devices/Camera/Camera.py:629–631, 764–791 (`getResult` merge under `_partialLock`), 793–816 (`partialResult` with non-blocking `_partialLock` and the double `_resultComplete` check), 906–965 (`complete=` flag, `_clearCaches`, `_updatePartial` with `lock.tryLock()` skip, `_isPrefixOf`, `_finish`), 1008–1010 (`frameTimes` split to hold the lock throughout). The contract itself is in Device.py:323–329 ("Return the object getResult() will return") and Manager.py:1343–1350.
- **Scope:** in-diff (the contract lives outside the diff)
- **Problem:** For the DAQ devices, identity avoids copying a large preallocated buffer. That is the reason given in the intent ("filled in place … no copy"). `CameraTaskResult` is a thin wrapper around a frame list and the DAQ result. The DAQ result is already the shared live `TaskResultArray`, and `peekAtResult()` already copies the frame list on every call. A fresh `CameraTaskResult(task, arrived[:n], daqResult, complete=False)` per partial therefore costs one small object. Identity forces several things: a result object that is mutated while the GUI thread may be reading it, cache invalidation, two separate try-lock layers that silently skip updates ("update skipped, not lost"), a merge step in `getResult`, and an unreachable fallback (F3). The dock is the only consumer, and it uses identity only as half of a dedupe key (`id(result)`, taskGUI.py:120). The settled count alone would serve.
- **Importance:** 3. A contract the camera cannot benefit from drives most of the concurrency code in this file.
- **Action:** ask_human (the identity contract is stated in the intent and in the base-class docstrings)
- **Solutions:**
  - **F2.1** Weaken the base contract in `Device.partialResult`/`Task.addPartialResultHandler`/`AnalysisModule.newPartialFrame` to "an object shaped like getResult()'s whose settled part equals the final result". DAQ devices may still return the live object. The camera then returns an immutable snapshot per partial, and `getResult` goes back to building its result once. This deletes `_partialLock`, `_resultComplete`, `_updatePartial`, `_isPrefixOf`, `_finish`, `_clearCaches`, the `complete=` flag's incomplete path and the try-lock test. It is better than keeping identity: it removes the shared mutable state instead of guarding it with try-locks.
  - **F2.2** Keep the contract for every device and accept the cost. If so, at least delete the unreachable fallback (F3).

### F3. The non-prefix fallback in `getResult` guards a state that cannot happen, and handles it quietly instead of loudly

- **Where:** acq4/devices/Camera/Camera.py:776–779, 949–952 (`_isPrefixOf`). Test: `test_camera_partial_results.py:310–317`.
- **Scope:** in-diff
- **Problem:** `FrameAcquisitionFuture` only ever appends to `_frames` (Camera.py:1314–1355). `peekAtResult()` returns a copy of a prefix of it, and the future resolves with that same list. A fixed-count future has no `peekAtResult`, so its partial frames are always `[]`. The final frames therefore always extend the partial ones. The only test reaches this branch by replacing the fake future's list, which the real future never does. The intent also promises the opposite behaviour: "If settled values … disagree with the final data … `getResult()` logs and raises instead of returning a different object." The camera instead logs a warning and returns a different object. AGENTS.md says not to write defensive handling for states that cannot occur, and not to turn a failure into a plausible-looking substitute.
- **Importance:** 3. It goes against a written project rule and the change's own loud-failure contract.
- **Action:** fix
- **Solutions:**
  - **F3.1** Delete `_isPrefixOf`, the fallback branch and its test. `getResult` then always calls `_finish` on an existing partial result.
  - **F3.2** If a check is wanted, make it raise, as the intent specifies for DAQ results.

### F4. `_ExposureEdges` waits for an off-edge that frame times never use, and misstates the rule it claims to copy

- **Where:** acq4/devices/Camera/Camera.py:865–903 (`_lastOff`, `completePulses` via `bisect`), 868–871 (docstring), 822–825 (`'frames'` delay = exposure delay). Compare 1041–1050 and 1068–1071.
- **Scope:** in-diff
- **Problem:** In `_computeFrameTimes`, the times of pulsed frames are `times[:len(onTimes)] = onTimes[:len(times)]`, which uses on-edges only. Off-edges feed only `txLen`/`expLen`, and nothing reads those. Off-edges there are also found with `exd < 0.5`, not "less by more than 0.5" as the `_ExposureEdges` docstring says. An on-edge inside the settled prefix is already final. So requiring a following off-edge adds one exposure of lag to every frame, plus the `_lastOff`/`bisect` bookkeeping, without making any time more exact. For the same reason, the `SettleSpec` for `'frames'` (the exposure channel's delay) understates the real lag. This finding matters only if F1 keeps the rule.
- **Importance:** 2. Extra lag and code, and a docstring that will mislead whoever maintains the duplicated rule.
- **Action:** fix
- **Solutions:**
  - **F4.1** Count on-edges in the settled prefix, so settled frames = `min(nArrived, len(onEdges))`. Drop `_lastOff` and `bisect`, and correct the docstring.

### F5. `validFrames` is permanent metadata that can never differ from the frame count

- **Where:** acq4/devices/Camera/Camera.py:967–977. It reaches every stored camera file through `storeResult` (852–862) → `info()`.
- **Scope:** in-diff
- **Problem:** The intent's reason for `validSamples` is that a DAQ record is preallocated, so a future early stop could leave fewer valid samples than the record holds. A camera result has no preallocation: `validFrames` is always `len(frames)`, which is the stored array's first-axis length. It adds a field to the on-disk format, forever, that carries no information. It also has to be popped out in the legacy-equivalence tests (`test_camera_partial_results.py:197–204`).
- **Importance:** 2. Small, but it is a file-format addition with no reader.
- **Action:** ask_human (the intent lists it as a deliberate per-result field)
- **Solutions:**
  - **F5.1** Drop `validFrames`. Readers use `len(frames())` or `asMetaArray().shape[0]`.
  - **F5.2** Keep it only if the project wants camera and DAQ metadata to look alike, and say so in the docstring.

### F6. The dock's live camera image repeats a view the Camera module already shows, and only works when the task records DAQ channels

- **Where:** acq4/devices/Camera/Camera.py:793–816 (exists to feed it). Related: acq4/devices/Camera/taskGUI.py:117–132, acq4/modules/Camera/CameraWindow.py:183–184 (live frames via `CameraInterface.sigNewFrame`).
- **Scope:** in-diff (the end use is outside the path in scope)
- **Problem:** The camera keeps running during a task and sends every frame to the Camera module window through `camera.sigNewFrame`. That window already shows frames live and without delay. The new dock image shows the same frames later, gated by DAQ chunks and (per F1) by exposure settling. The intent notes it gets no updates at all when the camera task has no buffered DAQ channels. The camera override of `partialResult()` exists mostly to feed this image; the dock's DAQ traces could come from `DAQGenericTask.partialResult()` alone.
- **Importance:** 2. A real convenience inside the TaskRunner, but it repeats an existing view, and with F1 and F2 it is the reason for most of the complexity in this file.
- **Action:** ask_human
- **Solutions:**
  - **F6.1** Keep the dock image but feed it from frame arrival (F1.1), so it at least matches the Camera window's timing.
  - **F6.2** Drop the camera-specific partial (the `partialResult` override and `CameraTaskResult` settlement). The dock relies on the Camera module for live frames and gets only the DAQ traces live.
