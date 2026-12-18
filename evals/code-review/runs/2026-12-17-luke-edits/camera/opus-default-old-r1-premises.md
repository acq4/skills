# Premises review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: premises. Only Camera.py is in scope. I followed its new surface (partialResult, settleSpecs, the 'frames' settlement, CameraTaskResult identity, validFrames) to where it is finally used: Manager.Task._emitPartialResults → TaskRunner.handlePartialFrame → CameraTaskGui.handlePartialResult / AnalysisModule.newPartialFrame, and partialUpdateReport for the specs.

What the partials are actually used for: the only production consumer of a partial camera result is `CameraTaskGui.handlePartialResult` (taskGUI.py:117–132). It uses `settlement()['frames']` only as a "has it changed" key, then shows `frames()[-1].data()`, the pixels of the newest frame. No analysis module overrides `newPartialFrame`, and nothing calls `frameTimes()`, `asMetaArray()`, `isComplete()` or `info()` on a running camera result.

### F1. Frames are held back until their exposure pulse settles, which protects frame times that nothing reads during a run

- **Where:** acq4/devices/Camera/Camera.py:632, 808–811, 818–850, 865–903; acq4/devices/Camera/taskGUI.py:117–132 (the only consumer)
- **Scope:** in-diff
- **Problem:** The intent says a camera frame counts as settled only once the DAQ exposure data that times it has settled. That rule needs `_ExposureEdges` (~40 lines of incremental edge detection), `_preciseTimingApplies` (a copy of `_computeFrameTimes`' rule for when times are precise), `_settledFrameCount`, the `_exposureEdges` state, the exposure-dependent branch of `settleSpecs`, and about six tests in test_camera_partial_results.py (complete pulses across chunks, pulse straddling a chunk boundary, no rescans, late frames, timestamp mode, partial frame times equal final times). The only thing it protects is `frameTimes()` on a running result, and nothing calls that. The live dock shows pixel data, which is final when a frame arrives, so the dock lags by the exposure channel's settle delay for no benefit. If the exposure spec is missing, that delay is `math.inf` and the dock shows no live image at all. The copied edge rule has already drifted from the one it says it copies. The docstring says "Uses CameraTaskResult.frameTimes()' edge rule", but off-edges use `< -0.5` here and `< 0.5` at Camera.py:1048. The off-edge requirement itself (`completePulses` counts only pulses that have ended) is stricter than `frameTimes` needs, because a frame's precise time is its on-edge alone (`times[:len(onTimes)] = onTimes`). `offTimes` only feeds `txLen`/`expLen`, which are computed and never used. So the extra code and lag protect an exactness that no consumer uses. The best case for keeping it is a plausible future live analysis module that lines up frame times with DAQ stimuli.
- **Importance:** 3 — about 80 lines of reader-thread logic plus their tests exist for a guarantee nobody uses, and they slow the one live view that exists.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Drop the rule: a frame is settled when it arrives (settle delay 0, or `inf` for fixed frame counts). State that `frameTimes()`/`asMetaArray()` are valid only on a complete result, and enforce it if needed: raise unless `isComplete()`. Delete `_ExposureEdges`, `_preciseTimingApplies`, `_settledFrameCount` and their tests.
  - **F1.2** If live precise times are wanted for a named future consumer, keep the rule in a weaker form. Count settled on-edges only, with no off-edge requirement. Share one edge-detection function with `_computeFrameTimes` instead of keeping a second copy that has to be kept in step with it.

### F2. Requiring the partial camera result to be the same object as the final one costs a lock protocol that nothing uses

- **Where:** acq4/devices/Camera/Camera.py:629–631, 764–791, 793–816, 906–961
- **Scope:** in-diff
- **Problem:** The cross-device premise "the partial result *is* the final result" makes the camera build `resultObj` early with `complete=False`, mutate it from the DAQ reader thread, and later complete it in `getResult`. That needs `_partialLock` plus the `_resultComplete` flag checked twice, `_updatePartial` with a `tryLock` that silently skips updates, `_finish`, `_clearCaches`, `_isPrefixOf` with its fallback path (F3), and settlement state on `CameraTaskResult`. Nothing depends on the identity. The dock keys on `id(result)` but clears that key in `handleResult`, so a fresh object per partial would behave the same. TaskRunner and Manager pass objects through without comparing them, and no analysis module reads partials. Filling in place saves no copying either: each partial already copies the frame list twice (`peekAtResult()` returns `self._frames[:]`, then `arrived[:n]`). For the DAQ, in-place accumulation is what makes "settled values are never rewritten" cheap. The camera wrapper gets no such benefit; it only carries the cost of a shared mutable object read from two threads.
- **Importance:** 3 — about 50 lines of locking and lifecycle code in the camera task exist only to meet a contract no consumer uses.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** For the camera, `partialResult()` returns a fresh `CameraTaskResult(self, arrived[:n], DAQGenericTask.partialResult(self), complete=False)` on each call, and `getResult()` goes back to building the result once from the final frames. Delete `_partialLock`, `_resultComplete`, `_updatePartial`, `_finish` and `_isPrefixOf`. In Device/Manager/AnalysisModule, document that the result is an object of `getResult()`'s type whose settled part equals the final one, not the same object.
  - **F2.2** Keep the identity contract for every device, and state in the PR which consumer it is for, so its cost is set against a real use.

### F3. The fallback for final frames that do not extend the partial frames handles a case that cannot happen, and it breaks the intent's "loud failures" rule

- **Where:** acq4/devices/Camera/Camera.py:775–785, 949–952
- **Scope:** in-diff
- **Problem:** `getResult` checks `_isPrefixOf(frames)`. If the check fails, it logs a warning and returns a *new* object. `FrameAcquisitionFuture._frames` is append-only, and both `wait()` and `peekAtResult()` read that same list, so the partial frames are always a prefix of the final frames. The intent's "Loud failures" rule says `getResult()` "logs and raises instead of returning a different object", and `ResultAccumulator._finish` does exactly that. If the camera's check ever did fail, it would do the opposite and quietly break identity for any consumer holding the partial. So the code guards a state that cannot occur, and its handling contradicts the rule it is meant to support. `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` locks that behaviour in.
- **Importance:** 2 — small, but it is dead code that contradicts the stated contract.
- **Action:** fix
- **Solutions:**
  - **F3.1** Delete the check, the fallback and its test (this goes away anyway under F2.1).
  - **F3.2** If a guard is wanted, raise as `ResultAccumulator._fail` does instead of returning a new object.

### F4. `validFrames` is stored permanently but can never differ from the number of stored frames

- **Where:** acq4/devices/Camera/Camera.py:967–977 (stored via `storeResult`, 852–862)
- **Scope:** in-diff
- **Problem:** `info()` now adds `validFrames: len(frames)`, and `storeResult` writes it into the frames file. The intent says this is permanent metadata so that an early stop can be added later. For the DAQ, the buffer is preallocated, so a count of valid samples could in principle differ from the array length. Camera frames are not preallocated: the stored array is built from exactly `frames`, so `validFrames` always equals `arr.shape[0]`, early stop or not. It is a field in the file format that carries no information, and future readers will have to keep supporting it.
- **Importance:** 2 — the cost is low, but it is a permanent storage-format commitment with no use.
- **Action:** fix
- **Solutions:**
  - **F4.1** Drop `validFrames` from `CameraTaskResult.info()` and from the intent's "(cameras: `validFrames`)" bullet.
