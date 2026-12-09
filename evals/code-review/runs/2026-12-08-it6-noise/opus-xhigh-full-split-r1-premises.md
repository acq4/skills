# Premises review: acq4/devices/Camera/Camera.py

Range: `mini-rig` 175c16bf..`claude/partial-task-results` 8fe76c61 (merge base = base). Lens: premises.

### F1. Requiring the partial result to be the same object getResult() returns, filled in place, turns CameraTaskResult into mutable state shared across threads, and no camera consumer needs it

- **Where:** acq4/devices/Camera/Camera.py:629–632, 764–791, 793–816, 908–961, 1008–1012; contract at acq4/devices/Device.py:323–329 and acq4/Manager.py:1341–1350; only consumer at acq4/devices/Camera/taskGUI.py:117–131
- **Scope:** in-diff (the contract text lives in files outside the paths in scope)
- **Problem:**
  - **What it forces.** Before this change, CameraTaskResult was built once from final data and had only lazy caches. To return the same object during and after the run, the camera now needs all of the following:
    - a `_resultComplete` flag kept separately from `resultObj is None`
    - a task-level `_partialLock`, taken without blocking on the reader thread and with blocking in getResult(), plus a double-checked completion test
    - a `complete=False` constructor mode
    - `_updatePartial`, which uses tryLock and skips the update if the lock is held, so a GUI reader holding `result.lock` can't stall the DAQ reader
    - `_clearCaches`, `_finish`, and `_isPrefixOf` with a fallback branch and its own test
    - frameTimes() split so it runs under the lock

    That is roughly 70 lines, and three threads now touch one object: the DAQ reader (`_updatePartial`), the Manager thread (`_finish`) and the GUI (dock reads). Anyone who later adds a cached view to CameraTaskResult must also clear it in `_clearCaches` and read it under `lock`.
  - **Who relies on it.** In the tree, only CameraTaskGui reads camera partials. It reads `settlement()['frames']`, `frames()[-1].data()` and `daqResult()`, and uses `id(result)` in a dedup key. None of that needs the object to stay the same. No AnalysisModule overrides `newPartialFrame`, and the only `addPartialResultHandler` caller is TaskRunner.
  - **The DAQ benefit doesn't carry over.** For DAQ devices, keeping the same object lets them publish the preallocated buffer without copying it. The camera already copies its frame list twice per partial: `peekAtResult()` returns `self._frames[:]`, then `arrived[:n]` copies again. The guarantee that a published settled value is the stored value holds in any design, because Frame objects are shared by reference.
  - **The camera doesn't keep the guarantee anyway.** When the final frames don't extend the partial ones, getResult() logs a warning and returns a different object (Camera.py:776–779). The stated intent says getResult "logs and raises instead of returning a different object", and the DAQ ResultAccumulator does raise RuntimeError (`_fail`, resultAccumulator.py:194–223). With FrameAcquisitionFuture this branch can't be reached: it only appends, and `peekAtResult` copies references to the same Frame objects. So the branch is defensive code for a case that exists only because of the contract.
  - **Consumers already break the contract's own rule.** Manager says to read the live object "only until fn returns" (Manager.py:1346). TaskRunner's handler re-emits the object through a queued signal (TaskRunner.py:197, 1276–1278), so docks read it after fn has returned, and RepaintThrottle keeps it for up to 50 ms. That is safe only because CameraTaskResult was made internally locked: the contract's cost has spread into the result type.
  - **Without the contract,** partialResult() would build `CameraTaskResult(self, arrived[:n], DAQGenericTask.partialResult(self), complete=False)` on each call. That object never changes apart from its existing lazy caches, and getResult() goes back to its base form. `_partialLock`, `_resultComplete`, `_updatePartial`, `_isPrefixOf`, `_finish`, `_clearCaches` and two tests would go. A reader thread that outlives SuperTask's 5 s join timeout would then only build a throwaway snapshot and could not race `_finish`.
- **Importance:** 3 — about 70 lines of concurrency code and a permanent locking burden on CameraTaskResult, buying nothing any camera consumer uses, while the fallback path silently breaks the promise that the object stays the same.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Weaken Device.partialResult's contract to "a result whose settled part equals the final result's". DAQ devices keep returning their live TaskResultArray; the camera returns a fresh snapshot on each call, and getResult() builds the final object.
  - **F1.2** If the same-object rule stays a hard contract, make the camera's mismatch path raise as `ResultAccumulator._fail` does, instead of warning and returning a new object, so the contract either holds or fails loudly.

### F2. Treating a frame as settled only once its time is final forces a second, incremental copy of frameTimes() that no consumer of partial frames needs

- **Where:** acq4/devices/Camera/Camera.py:818–851 (`settleSpecs`, `_preciseTimingApplies`, `_settledFrameCount`), 865–903 (`_ExposureEdges`), compared with frameTimes at 1036–1079 (off-edges at 1048, `txLen`/`expLen` at 1052–1055); a third copy of the rule at acq4/devices/Camera/tests/test_camera_partial_results.py:31–43; consumer at acq4/devices/Camera/taskGUI.py:126–131
- **Scope:** in-diff
- **Problem:**
  - **What it forces.** To hold back frames whose exposure pulse hasn't settled, the camera keeps:
    - a streaming edge detector (`_ExposureEdges`, with its own scanned/last/onEdges/lastOff state stored on the task)
    - a copy of frameTimes()' "timing is precise" condition (`_preciseTimingApplies`)
    - a settle count and a three-way settleSpecs branch
    - a separate from-scratch version in the tests to check against

    So one edge rule now exists in three places, and all of them must track a 60-line legacy function.
  - **The copies already disagree.**
    - `_ExposureEdges`' docstring says it uses frameTimes()' rule, with off-edges where the value is "less by more than 0.5". frameTimes() actually uses `exd < 0.5` (Camera.py:1048).
    - frameTimes()' output never depends on off-edges: `offTimes` only feeds `txLen`/`expLen`, which are assigned and never used. Frame i's time is `onTimes[i]`, which is final once its on-edge sample has settled.
    - So `completePulses`' rule of "an on-edge followed by an off-edge" is stricter than finality requires. It adds one exposure length of lag, and the docstring's claim that the rules match is false.
  - **Who relies on it.** The only reader of camera partials in the tree, `CameraTaskGui._showLiveImage`, shows `frames()[-1].data()`. That is image data, and it is final the moment the frame arrives. Nothing reads frameTimes() or asMetaArray() on a running result except `test_partial_frame_times_are_final_times`. The live image therefore lags by the exposure channel's settle delay plus one exposure, to protect timestamps nobody reads during the run. The intent also lists the camera on real hardware as not verified, and this is the most hardware-dependent part (triggered camera with a recorded exposure line).
  - **With a weaker premise,** 'frames' would settle when a frame arrives, since its image data is final then. Frame times on an incomplete result would be documented as provisional, or frameTimes() and asMetaArray() would return None until isComplete(). Exact timing stays available on the final result. `_ExposureEdges`, `_preciseTimingApplies`, `_settledFrameCount`, the exposure branch of settleSpecs and the test version of the rule would all go, and `settleSpecs()['frames']` would be 0 except for fixed frame counts. A later consumer that needs frame-aligned timing during the run could check the 'exposure' component's settlement itself, or the timed view could be added once such a consumer exists.
- **Importance:** 3 — about 70 lines plus a hand-maintained copy of frameTimes()' rule, already out of step with it, which slows the live display to protect a guarantee no current consumer reads.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Settle frames when they arrive, and offer frame times (frameTimes, asMetaArray's Time axis, `preciseTiming`) only once the result is complete.
  - **F2.2** If final times on partials are wanted, settle frame i once on-edge i has settled: drop the off-edge requirement and `_lastOff`, and correct `_ExposureEdges`' docstring so it describes the rule frameTimes() actually uses.

### F3. `validFrames` tells a reader nothing for cameras, because it always equals the length of the frame array

- **Where:** acq4/devices/Camera/Camera.py:967–977 (`info`), read by `asMetaArray` (980–1000) and `storeResult` (852–861); tests that work around it at acq4/devices/Camera/tests/test_camera_partial_results.py:197, 204
- **Scope:** in-diff
- **Problem:** The intent's premise is that every result records how many of its values are valid, so early stopping can be added later. For DAQ results that count can differ from the array length, because the buffer is preallocated. For the camera, `info()` sets it to `len(self._frames)`, and asMetaArray's array is made from exactly those frames. So `validFrames` equals `shape[0]` by construction, and during a run it equals `settlement()['frames']`. It is also missing when there are no frames (`info()` returns `{}`), so it isn't on every result either. What it costs:
  - a permanent extra key in every stored camera recording
  - a second copy of a fact the file already holds
  - legacy-comparison tests that have to pop it
- **Importance:** 2 — small, but it adds to the on-disk format, which is easy to extend later and hard to take back.
- **Action:** fix
- **Solutions:**
  - **F3.1** Drop `validFrames` from `CameraTaskResult.info()`, and add it back only if early stopping can ever leave frames in the stored array that aren't valid.
