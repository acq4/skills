# Premises review: acq4/devices/Camera/Camera.py

Change reviewed: `mini-rig` @ 175c16bf..`claude/partial-task-results` @ 8fe76c61, limited to `acq4/devices/Camera/Camera.py` (+221 lines). Line numbers refer to head. Callers and contracts in other files are cited where they decide whether a premise is worth what it costs.

### F1. Holding frames back until their exposure pulse settles buys final frame times that no partial-result reader uses

- **Where:** acq4/devices/Camera/Camera.py:818–829, 831–837, 839–850, 865–903; frameTimes() 1048–1071; only consumer acq4/devices/Camera/taskGUI.py:117–132
- **Scope:** in-diff
- **Problem:** The stated premise is that "frames count as settled only once the DAQ exposure data explaining their timing has settled". It accounts for the largest block of new camera code:
  - `_ExposureEdges`, a second, incremental implementation of frameTimes()' edge rule;
  - `_preciseTimingApplies`, which restates frameTimes()' precise-timing branch condition;
  - `_settledFrameCount`;
  - three `settleSpecs()` branches.

  That is about 65 lines, plus most of test_camera_partial_results.py. In return, frameTimes() and asMetaArray() give final times when called on a partial result. Nothing calls them on a partial:
  - The only consumer of camera partials is `CameraTaskGui._showLiveImage`. It reads `frames()[-1].data()`, and a frame's pixels are final as soon as the frame arrives.
  - No AnalysisModule overrides `newPartialFrame`.
  - Every caller of frameTimes() and asMetaArray() works on a final result: taskGUI.py:144–149, Scanner/DeviceGui.py:481, and `storeResult`.

  The premise has costs beyond the code:
  - The live image waits for the next DAQ chunk after each pulse settles.
  - The PR says the camera path was not run on hardware.
  - The two edge rules must agree bit for bit, and nothing checks this at run time: getResult() compares frame identity (`_isPrefixOf`) but never compares the published times.

  Even if the premise stays, the code waits for more than frameTimes() needs. A frame's time is `onTimes[i]` (1069–1071), which is final once its rising edge is in the settled prefix. In frameTimes(), falling edges are found with `exd < 0.5` (1048) and feed only `txLen` and `expLen` (1052, 1055), which are never used. So `_lastOff` and the bisect in `completePulses()` add a pulse width of lag for no reason. The `_ExposureEdges` docstring says it "uses CameraTaskResult.frameTimes()' edge rule … (an off-edge, less by more than 0.5)". That is false: frameTimes() uses `< 0.5`.

  `settleSpecs()['frames']` also reports the exposure channel's own delay. For an exposure line without downsampling that delay is 0 s (NiDAQ/accumulator.py:73–80), so the TaskRunner `!` report understates how long frames are held back.
- **Importance:** 4 — the largest source of complexity in the file, and it guards a property nothing reads
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Count a frame as settled when it arrives, since its pixels are final: set `n = nArrived`. Delete `_ExposureEdges`, `_settledFrameCount` and `_preciseTimingApplies`. Make settleSpecs return 0.0 for frames (inf for a fixed frame count). Document that frameTimes() and asMetaArray() are final only once `isComplete()` is true.
  - **F1.2** If final times are wanted during the run:
    - count settled rising edges only, dropping `_lastOff` and the bisect;
    - take the edge rule from one helper that frameTimes() also uses, instead of restating it;
    - correct the docstring;
    - make the frames SettleSpec report the real lag.

### F2. "The partial result is the final object" adds two locks, a skip-on-contention update and mutation-safe caches to a result that costs nothing to snapshot

- **Where:** Camera.py:629–632, 764–791, 793–816, 913–961, 979–984, 1008–1012; the contract is stated in acq4/devices/Device.py:454–460 and acq4/modules/TaskRunner/analysisModules/AnalysisModule.py:24–30
- **Scope:** in-diff
- **Problem:** Because the partial must be the same object getResult() returns, CameraTaskResult becomes an object that one thread changes while others read it. That requires:
  - a `complete=False` construction mode;
  - a `_resultComplete` flag checked both before and after a non-blocking `_partialLock`;
  - `_updatePartial`, whose `tryLock` drops the update whenever a reader holds `result.lock`;
  - `_clearCaches`, `_finish` and `_isPrefixOf`;
  - frameTimes() and asArray() reworked so the whole computation runs under the lock.

  That is about 50 lines of state and locking. DAQ results get a real benefit from keeping one object: no copy of the whole record every 50 ms. A camera gets none. A camera partial is a list of Frame references, and `peekAtResult()` already copies that list on every call (1368–1369). Building a new `CameraTaskResult(self, arrived[:n], daqResult, complete=False)` for each partial would cost the same and need none of the locking, and getResult() could stay as it is on the base branch.

  No code depends on the camera result keeping its identity:
  - CameraTaskGui uses `id(result)` only as a key to skip duplicate repaints.
  - Only tests assert `final is partial`.

  The camera does not keep the contract either. When the final frames do not extend the partial, getResult() returns a new object (777–781), and the old partial is never marked complete. The case that check guards against cannot happen with FrameAcquisitionFuture: `_frames` is only ever appended to, and the future resolves with that same list (1304, 1323–1331, 1351, 1362–1365). Only test fakes reach it.
- **Importance:** 3 — ongoing complexity whose only return for cameras is consistency with DAQ devices
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Make camera partials snapshots:
    - build a new incomplete CameraTaskResult in each partialResult() call;
    - restore getResult() and CameraTaskResult's locking to the base version;
    - reword the Device.TaskGui and AnalysisModule docstrings to "an object whose settled part is final; the final result may be a different object".
  - **F2.2** Keep one object for consistency with DAQ devices and log the friction. Delete the `_isPrefixOf` fallback, which the frame future makes unreachable.

### F3. The camera and its own DAQ part use opposite failure policies, and the PR describes only one of them

- **Where:** Camera.py:766–791, 852–853; acq4/devices/DAQGeneric/resultAccumulator.py:173–207; acq4/Manager.py:1303–1320; acq4/devices/NiDAQ/nidaq.py:374–381
- **Scope:** in-diff
- **Problem:** The PR says getResult() "logs and raises instead of returning a different object". For frames, the camera does the opposite: it logs a warning and returns a new object (777–781).

  For its DAQ channels, the camera inherits ResultAccumulator's raise. `DAQGenericTask.getResult(self)` is the first statement of getResult() (767), and nothing after it is in a try/finally. So when it raises:
  - the frames are thrown away, although nothing is wrong with them;
  - `_future.stop()` is skipped;
  - the restart block (786–790) is skipped. The camera stays stopped if stop() called `stopCamera()`, or keeps running if this task started it.

  Then `Manager.Task` sets the camera's result to None. `storeResult()` (852–853) calls getResult() again, which raises again, and no handler catches it (Manager.py:1320), so the devices after it are not stored either. That cleanup gap already existed for errors from `getData()`. This change adds deliberate raise paths to it.

  Those raises should never fire once the DAQ readers are joined. So the cost appears only in the case the premise exists for: a mismatch in what was shown during the run costs the recording and the camera's state. The PR already has a keep-and-flag mechanism for channels whose live updates failed (`partialsFailed`, nidaq.py:374–381).
- **Importance:** 3 — contradicts the stated contract, and when the raise fires it loses data and leaves the camera in the wrong state
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Choose one policy for the whole result and state it in the PR. The policy that keeps data: on a mismatch, log an error, complete the result from the final data, and flag it in info the way `partialsFailed` does.
  - **F3.2** Whichever policy is chosen, run the `_future.stop()` call and the camera restart in a `finally`, so a failure in the DAQ part does not leave the camera stopped or running when it should not be.

### F4. Every camera recording now stores `validFrames`, which always equals the number of frames stored with it

- **Where:** Camera.py:967–977
- **Scope:** in-diff
- **Problem:** The PR says every result records `validSamples` (`validFrames` for cameras). For DAQ data that is justified by a future early stop, where the valid samples could be fewer than `numPts`. For cameras, info() is written to disk only for a final result. There `validFrames == len(frames)`, which is already the length of the Time axis stored beside it. A future early stop does not change that, because a continuous acquisition has no requested frame count to fall short of. And info() returns `{}` when there are no frames, so the key is missing in the one case where it would say something. No code reads it. The cost is a permanent key in the file format that carries no information.
- **Importance:** 2 — very small, but a key is hard to remove once files containing it are on disk
- **Action:** fix
- **Solutions:**
  - **F4.1** Drop `validFrames` from CameraTaskResult.info(), or define it against a requested count such as `minFrames`, where it could carry information.

---

Workspace note (commit contract): no commit was made. This file is an eval-run artifact in an untracked directory, and the branch is `main`.

```
$ git rev-parse --show-toplevel
/home/martin/src/acq4/skills
$ git branch --show-current
main
```
