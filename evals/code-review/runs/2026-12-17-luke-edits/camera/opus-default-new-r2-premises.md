# Premises review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: premises. I traced each camera addition to the code that finally uses it. In the tree:
- `CameraTask.partialResult()` is reached only through `Manager.Task.emitPartialResults` (called from `NiDAQ/nidaq.py:292`). From there it goes to `TaskRunner.handlePartialFrame` and on to `CameraTaskGui.handlePartialResult` (`Camera/taskGUI.py:117–132`) and `AnalysisModule.newPartialFrame`.
- No analysis module (Imaging, PatchAnalysis, Photostim, Uncaging) overrides `newPartialFrame`.
- No caller other than TaskRunner uses `addPartialResultHandler`.
- So the camera dock is the only consumer of camera partials. It reads `result.frames()[-1].data()` (pixels) and `result.daqResult()`. It never reads `frameTimes()`, `asMetaArray()` or `info()` of a partial.

### F1. Holding frames back until their exposure pulse settles serves no consumer, and it costs a second edge detector plus a second copy of the precise-timing rule

- **Where:** acq4/devices/Camera/Camera.py:818–829 (`settleSpecs`), 831–837 (`_preciseTimingApplies`), 839–851 (`_settledFrameCount`), 865–903 (`_ExposureEdges`), 808–813 (call site in `partialResult`)
- **Scope:** in-diff
- **Problem:** The change makes a camera frame count as "settled" only when its final *time* is known. The intent says: "frames count as settled only once the DAQ exposure data explaining their timing has settled". Meeting that takes:
  - an incremental, stateful edge detector (`_ExposureEdges`);
  - `_preciseTimingApplies`, a second copy of the precise-timing condition inside `_computeFrameTimes` (lines 1053–1059). The two copies test different things: `bufferedChannels` here, `daqResult.hasColumn` there. Both have to be kept in step by hand.
  - a three-way `settleSpecs` branch;
  - about six tests and an oracle (`test_camera_partial_results.py:32–118, 259–278`).

  The only consumer shows the pixels of the newest frame, and pixels are final the moment a frame arrives. Holding frames back only makes the live image lag by the exposure channel's settle delay, plus one exposure and readout.

  The rule is also stricter than its stated purpose:
  - Frame *i*'s final time is `onTimes[i]`, which is fixed as soon as on-edge *i* is in the settled prefix. `completePulses()` also waits for a later off-edge, which the timing does not need.
  - The `_ExposureEdges` docstring says it uses "frameTimes()' edge rule". For off-edges it does not: it uses `exd < -0.5`, while `frameTimes()` uses `exd < 0.5`.
- **Importance:** 3 — about 70 production lines, about 150 test lines and a duplicated timing rule exist to guarantee something no caller reads.
- **Action:** ask_human (it narrows a contract written into the stated intent)
- **Solutions:**
  - **F1.1** Weaken the contract. Frames settle when they arrive (`settlement()['frames'] = len(peekAtResult())`). Document that `frameTimes()`, `asMetaArray()` times and `info()['preciseTiming']` are final only once `isComplete()`. This deletes `_ExposureEdges`, `_settledFrameCount` and `_preciseTimingApplies`, and leaves `settleSpecs` with two branches: inf for a fixed frame count, 0 otherwise. Prefer this to F1.2: it removes the mechanism instead of rewriting it.
  - **F1.2** If times of partial frames must be final, keep the contract but count only on-edges (drop the off-edge requirement). Take the edges from one helper shared with `_computeFrameTimes`, recomputed over the settled prefix on each partial. That is one `np.diff` per 50 ms over at most a few hundred thousand samples, so the incremental state is not needed. Derive "precise applies" from the same place `_computeFrameTimes` decides it.

### F2. "The partial result *is* the final result" makes the camera keep a cross-thread state machine that a per-partial snapshot would not need

- **Where:** acq4/devices/Camera/Camera.py:629–632, 764–791 (`getResult`), 793–816 (`partialResult`), 913–962 (`complete=`, `_updatePartial`, `_isPrefixOf`, `_finish`), 1008–1012 (lock split of `frameTimes`)
- **Scope:** in-diff
- **Problem:** For DAQ results, keeping the same object makes sense: the large `TaskResultArray` is filled in place and never copied. A `CameraTaskResult` is only a list of frame references plus a reference to that DAQ array. Making it the same live object still requires:
  - a `_resultComplete` flag that is checked twice;
  - a non-blocking `_partialLock`;
  - a `resultObj` that is created lazily by either thread;
  - `_updatePartial`, which silently skips the update when a reader holds `result.lock`;
  - `_isPrefixOf` with a fallback;
  - `_finish`;
  - a `complete=` constructor flag;
  - tests for each of these (`test_reader_does_not_wait_for_a_busy_result`, `test_final_frames_that_do_not_extend_the_partial_give_a_new_object`).

  Nothing depends on the identity:
  - The camera dock uses `id(result)` only as a key to skip repeated repaints.
  - TaskRunner swaps the partial for the final result in `handleResult`.
  - `Task.addPartialResultHandler` already says to read the object "only until fn returns", so a consumer may not keep it and watch it complete.
- **Importance:** 3 — most of the new locking and state in `CameraTask`/`CameraTaskResult` exists only to keep one object across threads, and no caller uses it.
- **Action:** ask_human (it narrows a project-wide contract from the stated intent for one device)
- **Solutions:**
  - **F2.1** Make camera partials snapshots: `partialResult()` returns `CameraTaskResult(self, arrived[:n], DAQGenericTask.partialResult(self), complete=False)` each time, with no stored state. `getResult()` goes back to building the result once. The DAQ array inside keeps its identity, so no DAQ data is copied. This removes `_partialLock`, `_resultComplete`, `_updatePartial`, `_isPrefixOf`, `_finish`, the fallback and the tests that pin them. Then reword the Manager/AnalysisModule docstrings ("the live object getResult() will return") to "an object whose settled part equals the final result's".
  - **F2.2** Keep the identity contract and delete only the dead parts (see F3).

### F3. The "final frames do not extend the partial" fallback guards a case that cannot happen, and it breaks the change's own loud-failure promise

- **Where:** acq4/devices/Camera/Camera.py:775–784; acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** `FrameAcquisitionFuture` only ever appends to `_frames` (`Camera.py:1322–1366`). `peekAtResult()` returns a slice of that list, and the final `wait()` returns the list itself. Fixed-count futures have no `peekAtResult`, so their partials hold no frames. Published frames are therefore always a prefix of the final frames.

  If the case did happen, the code does the opposite of what the intent promises. The intent says that when settled values disagree with the final data, "`getResult()` logs and raises instead of returning a different object". Here a warning is logged and a *different* object is returned, so a consumer that saw settled frames finds them silently replaced. That is close to the AGENTS.md rule against turning a failure into a plausible-looking result. The test pins this behaviour.
- **Importance:** 3 — dead defensive code, and its behaviour contradicts the stated contract.
- **Action:** fix
- **Solutions:**
  - **F3.1** Delete the `_isPrefixOf` check, the warning branch, `_isPrefixOf` itself and its test. Frames are append-only by construction. (F2.1 removes it as well.)
  - **F3.2** If a guard is wanted, raise as the intent says, rather than logging and returning a new object. This is worse than F3.1 because it keeps code for a state that cannot occur.

### F4. The only consumer of camera partial frames, the dock's live image, repeats the Camera module's live view

- **Where:** acq4/devices/Camera/Camera.py:793–851 (everything that feeds it); acq4/devices/Camera/taskGUI.py:54–57, 117–132
- **Scope:** in-diff
- **Problem:** The Camera module already shows every frame live, task or no task: `CameraInterface` connects `camera.sigNewFrame` (`CameraInterface.py:29`) and `CameraWindow` draws it (`CameraWindow.py:184`). The dock shows the same raw pixels (`frames[-1].data()`), throttled and somewhat delayed. No analysis module or programmatic handler uses camera partials.

  Dropping live frames from the camera dock would remove the reason for most of the camera additions: `partialResult`'s frame path, F1's hold-back, F2's state, the `'frames'` settle spec, and the camera fakes and tests (`camera_fakes.py`, much of `test_camera_partial_results.py`, `test_camera_task_gui.py`). The dock could still draw the camera's DAQ channels live through `DAQGenericTask.partialResult`, if that is wanted.
- **Importance:** 3 — rated by how much complexity it would remove; the feature is in the stated intent, so whether to keep it is the author's call.
- **Action:** ask_human
- **Solutions:**
  - **F4.1** Drop live camera frames from this change. The camera's partial result then carries only its DAQ channels, or nothing. Users watch frames in the Camera module, as they do today.
  - **F4.2** Keep the dock image, but take F1.1 and F2.1 so it costs only a snapshot per partial.

### F5. The camera's settle specs claim frames update in cases where they don't, so the `!` report stays hidden

- **Where:** acq4/devices/Camera/Camera.py:818–829
- **Scope:** in-diff
- **Problem:** `SettleSpec.delay` is documented as "seconds behind the acquisition edge". The camera reports `frames: SettleSpec(0.0, "camera timestamps")`. But camera partials are produced only on DAQ chunks, and a task with no buffered DAQ channels gets none (a limit the intent admits). In that case every spec says "updates", `partialUpdateReport` shows no `!`, and the camera dock never changes during the run.

  In the precise-timing case, `delay = exposure.delay` also understates the real lag. Frames also wait for the off-edge (F1) and for readout and arrival.
- **Importance:** 2 — the user-facing report says the camera will update live when it won't.
- **Action:** fix
- **Solutions:**
  - **F5.1** Decide "nothing will drive partials" once in `Manager.Task.settleSpecs`: if no device has buffered DAQ channels, mark every component `math.inf` with that reason. Keep the camera's spec to what it knows. The fix is outside this path, so check with the Manager owner.
  - **F5.2** At minimum, have the camera report `math.inf` ("no DAQ channels to drive updates") when its own `bufferedChannels` is empty. This is only partial: another device's channels can still drive updates.

### F6. `validFrames` adds permanent stored metadata that always equals the frame count

- **Where:** acq4/devices/Camera/Camera.py:967–977
- **Scope:** in-diff
- **Problem:** `info()` now writes `validFrames = len(frames)` into every stored camera file, through `storeResult` → `asMetaArray` → `self.info()`. The DAQ `validSamples` makes sense because the array is preallocated to `nPts`. A camera result holds only the frames it has, so `validFrames` is always the length of the Time axis and adds nothing. Once files are written it is a format key that cannot be removed, and readers may come to trust it as if it meant something more.
- **Importance:** 2 — a small, tautological, permanent addition to the file format.
- **Action:** fix
- **Solutions:**
  - **F6.1** Drop `validFrames` and use the frame/Time-axis length. Bring it back only if camera results are ever preallocated.
