# Premises review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

### F1. Holding frames back until their exposure-derived times are final costs about 70 lines and a second copy of frameTimes' rules, and no current consumer uses those times

- **Where:** acq4/devices/Camera/Camera.py:818–850, 865–903, 1033–1087; consumer acq4/devices/Camera/taskGUI.py:117–131
- **Scope:** in-diff
- **Problem:** The stated rule "frames count as settled only once the DAQ exposure data explaining their timing has settled" is where most of the camera change goes. It needs `_ExposureEdges` (an incremental edge scanner that carries state across chunk boundaries), `_settledFrameCount`, `_preciseTimingApplies` and the exposure branch of `settleSpecs`. `_preciseTimingApplies` and `_ExposureEdges` re-encode two decisions that `_computeFrameTimes` already makes in its own way: which trigger modes give precise times (1057–1065) and what counts as an edge (1037–1049). They have to change in lockstep. If anyone touches frameTimes (its `exd < 0.5` off-edge line, or the empty Normal-mode branch at 1060–1063 that wonders about estimating times without a trigger), partial times can quietly stop matching final times. Unlike the DAQ accumulator, `getResult()` never checks published partial times against final times, so nothing would fail loudly. Nothing uses what this buys. The only live camera consumer, `CameraTaskGui.handlePartialResult`/`_showLiveImage`, reads `settlement()['frames']` and `frames()[-1].data()`, i.e. pixels only. No AnalysisModule overrides `newPartialFrame`. `asMetaArray`/`frameTimes` are only called on final results (storeResult, handleResult, Scanner DeviceGui). A frame's pixels are final the moment it arrives; only its time axis waits on the exposure row. The rule also has a user-visible failure mode. In a triggered mode where the exposure line records no pulses (unwired or miswired), `completePulses()` stays 0, so the live view shows no frames for the whole run. Meanwhile the final result falls back to camera timestamps (1065 `elif len(onTimes) > 0` is false), and `settleSpecs` reports frames as updating ("waits for the exposure channel"), so TaskRunner's `!` report does not flag it. This is also the part of the camera work that was never run on real hardware.
- **Importance:** 3 — this is the largest and most intricate camera code in the change, and it serves a guarantee only a hypothetical future live-timing consumer would read
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Weaken the premise for cameras: settle frames when they arrive (`SettleSpec(0.0, ...)`), and say that frame times are provisional until `isComplete()`, for example by having `frameTimes()` report `precise=False` while incomplete. This deletes `_ExposureEdges`, `_settledFrameCount` and `_preciseTimingApplies`.
  - **F1.2** Keep pixel settlement immediate and make times a separate component (`'frameTimes'`) declared `SettleSpec(math.inf, "computed from the exposure channel at the end")`, so the contract stays "settled means final" per component without in-run edge tracking.
  - **F1.3** If live precise times are wanted, keep the rule but extract one on-edge/trigger-mode helper that both `_computeFrameTimes` and the partial path call, so the rule exists only once. Also compare published partial times with final times in `getResult()`, as the DAQ side does for values.

### F2. Requiring the partial object to be the final object turns CameraTaskResult into a lock-guarded mutable object, which buys the camera nothing but uniformity

- **Where:** acq4/devices/Camera/Camera.py:629–632, 764–816, 906–961, 967–1010; contract text acq4/devices/Device.py:323–329, 454–461, acq4/Manager.py:1341–1352; acq4/devices/Camera/taskGUI.py:56, 117–124
- **Scope:** in-diff
- **Problem:** "The partial result *is* the final result" pays off for DAQ arrays, where filling one preallocated buffer in place avoids copying whole records. For the camera it forces:
  - a two-phase `CameraTaskResult` (`complete=False`, `_updatePartial`, `_finish`, `_clearCaches`);
  - a second lock with a non-blocking acquire and a double-checked `_resultComplete` flag;
  - a `tryLock` that skips updates whenever a reader holds `result.lock`;
  - race hardening in every accessor (`asArray`'s return moved under the lock, `info()` snapshotting `_frames`, `frameTimes` split into a locked wrapper and `_computeFrameTimes`);
  - an `_isPrefixOf` merge in `getResult()`.

  Readers on other threads see the object change underneath them. Calling `frames()` and then `frameTimes()` can return different lengths. The camera dock keys repaints on `(id(result), settled count)` only because the same object mutates. None of this saves anything: `peekAtResult()` already copies the frame list on every partial, so a fresh snapshot per partial would cost one small object. The camera does not fully keep the guarantee either. When the final frames do not extend the partial, `getResult()` logs a warning and returns a new object (775–785, pinned by `test_final_frames_that_do_not_extend_the_partial_give_a_new_object`). The stated intent instead says `getResult()` "logs and raises instead of returning a different object". A consumer still holding the partial would then wait on an object that never becomes `isComplete()`.
- **Importance:** 3 — about 65 lines of cross-thread lifecycle code, and a contract the camera already breaks on one path, all for a uniformity no in-tree consumer depends on
- **Action:** ask_human
- **Solutions:**
  - **F2.1** For non-DAQ results, relax the contract (Device.partialResult, TaskGui.handlePartialResult, AnalysisModule.newPartialFrame, Manager.addPartialResultHandler) to "an object whose settled part equals the final result". `CameraTask.partialResult()` then returns a fresh `CameraTaskResult(self, arrived[:n], daqResult, complete=False)`, and `getResult()` goes back to building the final as before. `_partialLock`, `_resultComplete`, `_updatePartial`, `_finish` and `_isPrefixOf` all go away.
  - **F2.2** If identity stays, make the camera match the stated loud-failure rule: when the final frames do not extend the partial, log an error and raise instead of returning a new object.

### F3. _ExposureEdges waits for a falling edge that frame times do not depend on, and its docstring misstates frameTimes' rule

- **Where:** acq4/devices/Camera/Camera.py:865–903 (866–871, 879, 895–897, 901–903), 1048–1055
- **Scope:** in-diff
- **Problem:** `completePulses()` counts only on-edges that are followed by an off-edge. In `_computeFrameTimes`, though, frame i's time is just `onTimes[i]` (1069–1071), and that value is final once on-edge i lies in the settled prefix. Off-edges feed only `txLen`/`expLen`, which are computed and never used. So the falling-edge wait is a requirement the code made up. It costs `_lastOff`, the bisect, a test built around it ("settles on its falling edge") and up to one extra chunk of lag, and it adds no exactness. The docstring says it "uses CameraTaskResult.frameTimes()' edge rule … (an off-edge, less by more than 0.5)". frameTimes actually uses `exd < 0.5` (1048), so that rationale is false, and a later reader will trust it.
- **Importance:** 2 — a small amount of extra state and a false comment, with an easy fix
- **Action:** fix
- **Solutions:**
  - **F3.1** Settle on on-edges alone (`completePulses` becomes `len(self._onEdges)`, drop `_lastOff`) and correct the docstring.
  - **F3.2** If the falling-edge wait is intentional, give the real reason in the docstring and drop the claim that it mirrors frameTimes.
