# Architecture review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: architecture. Scope: `acq4/devices/Camera/Camera.py`. To find out how the changed code is called and what it calls, I also read `acq4/util/partial_results.py`, `acq4/devices/DAQGeneric/resultAccumulator.py`, `DAQGenericTask`, `Device.py`, `Manager.Task.emitPartialResults`, `Camera/taskGUI.py`, `MockCameraTask` and `PVCamTask`.

### F1. The camera rebuilds the partial-to-final result lifecycle and handles a mismatch differently from the stated contract

- **Where:** acq4/devices/Camera/Camera.py:629–632, 764–791, 793–816, 933–961; compare acq4/devices/DAQGeneric/resultAccumulator.py:166–219
- **Scope:** in-diff
- **Problem:** For DAQ channels, `ResultAccumulator` owns the whole lifecycle: the live object, a lock, a complete flag, the finish step, and a check that the final data agrees with what was already published. When the check fails, it logs and raises. Its lock wait is also bounded (`_FINISH_LOCK_TIMEOUT`), so a listener that holds the result too long makes `getResult()` fail. `CameraTask` builds a second copy of this inline: `resultObj`, `_resultComplete`, `_partialLock`, `_isPrefixOf` and `_finish`. Its policy is different in two ways:
  - If the final frames do not extend the partial result, it logs a warning and returns a new `CameraTaskResult`. The PR says the opposite: "getResult() logs and raises instead of returning a different object". The method's own docstring also says it returns "the object partialResult() returned".
  - It waits on `_partialLock` and then `result.lock` with no timeout.

  The cost: any consumer that kept the live object goes stale without notice when this path runs. The camera dock keys on `id(result)`, and analysis modules get `newPartialFrame`. Anyone who later tightens or changes the partial/final contract (timeouts, `partialsFailed` flags, consistency checks) has to find and edit a second, hand-written copy that already disagrees with the first.
- **Importance:** 3. With the append-only frame list in `FrameAcquisitionFuture` the mismatch path is close to unreachable today. Still, the device type the author could not test on hardware is the one that breaks the PR's own contract.
- **Action:** fix
- **Solutions:**
  - **F1.1** On a mismatch, log an error and raise, as `ResultAccumulator._fail` does. Bound the `_partialLock`/`result.lock` waits the same way.
  - **F1.2** Move the shared finish protocol (live object, completion flag, bounded finish lock, fail-loudly policy) into a small helper in `acq4/util/partial_results.py`, used by both `ResultAccumulator` and `CameraTask`. If that is too much for this PR, log it as friction.

### F2. The rule for which frames are settled is kept apart from the rule that computes frame times, and a docstring claims they match when they don't

- **Where:** acq4/devices/Camera/Camera.py:831–862 (`_preciseTimingApplies`, `_settledFrameCount`), 865–903 (`_ExposureEdges`), 1012–1090 (`CameraTaskResult._computeFrameTimes`, in particular 1048 and the trigger-mode branch below it)
- **Scope:** in-diff
- **Problem:** "Settled means final" for frames depends on frame times not changing once published. Two rules decide this, and they live in different places:
  - **When frame times are final:** `CameraTask._preciseTimingApplies` plus `_ExposureEdges`.
  - **What the frame times are:** `CameraTaskResult._computeFrameTimes`.

  Nothing ties the two together except docstrings, and one of those is false. `_ExposureEdges` says it "uses CameraTaskResult.frameTimes()' edge rule", with an off-edge being a drop of more than 0.5. But `frameTimes` detects off-edges with `exd < 0.5` (line 1048), which also matches flat samples. `_ExposureEdges` uses `exd < -0.5` (line 895). There are also three separate copies of "is precise timing in effect": `_preciseTimingApplies`, the branch in `_computeFrameTimes`, and `settleSpecs`. Each reads `camCmd` on its own. `getResult()` checks only that the frame objects are a prefix. It never checks that the published frame times survived.

  The cost: someone editing `frameTimes` may fix the off-edge threshold, or fill in the `pass` branch that wants to estimate Normal-mode times from exposure. Either edit would quietly invalidate the camera's settlement rule with no test or runtime check failing. That person has no reason to know `CameraTask` holds a parallel copy.
- **Importance:** 3. Hidden coupling between distant code that guards a correctness promise, plus a docstring that misstates it.
- **Action:** fix
- **Solutions:**
  - **F2.1** Put the settlement rule on `CameraTaskResult` next to `_computeFrameTimes` (for example a `settledFrameCount(daqResult)` that shares one edge-detection helper and one "precise timing applies" predicate). `CameraTask` then only asks for it.
  - **F2.2** As a minimum: make `_preciseTimingApplies` the single predicate that `_computeFrameTimes` also calls, and rewrite the `_ExposureEdges` docstring to say what it actually shares with `frameTimes` (on-edges only).

### F3. `partialResult()` works out fixed-count mode by probing the future's type, while `settleSpecs()` reads the command

- **Where:** acq4/devices/Camera/Camera.py:809–811, 818–829
- **Scope:** in-diff
- **Problem:** `partialResult` uses `getattr(self._future, "peekAtResult", None)` to decide whether frames can show up mid-run. The comment says this is the fixed-count case. The method right below it, `settleSpecs`, makes the same decision from `self.fixedFrameCount`. Now the partial path depends on which methods the future happens to have, not on the task's own mode. If the fixed-count future (`asynch(driverSupportedFixedFrameAcquisition)`) ever gains a `peekAtResult`, or `FrameAcquisitionFuture` gets renamed or wrapped, partial frames will appear for a component that `settleSpecs` reports as never updating (`inf`), or will vanish, and nothing will complain.
- **Importance:** 2. Easy, obvious fix.
- **Action:** fix
- **Solutions:**
  - **F3.1** Branch on `self.fixedFrameCount is not None` (return no arrived frames) and call `self._future.peekAtResult()` directly otherwise.

### F4. The DAQ half of a camera task's result resets on re-configure, but the camera half doesn't

- **Where:** acq4/devices/Camera/Camera.py:629–632, 646 (`configure`), 793–816; compare acq4/devices/DAQGeneric/DAQGeneric.py `configure` → `self._resultAcc.reset()`
- **Scope:** in-diff
- **Problem:** `DAQGenericTask.configure` now resets its accumulator for a new run, and `Manager.Task.execute` resets per-run partial state. `CameraTask` keeps `resultObj`, `_resultComplete` and `_exposureEdges` for the life of the object. If a device task is ever configured and run again, `partialResult()`/`getResult()` would return the previous run's completed camera result alongside a fresh DAQ result, and `_ExposureEdges` would carry over its old scan position. The old code had the same stale `resultObj`. What is new is that the change makes reset a deliberate part of the DAQ design and leaves the camera out of it.
- **Importance:** 2. It only matters if tasks are re-executed, and `Manager.Task.__init__` describes device tasks as unique per run.
- **Action:** ask_human
- **Solutions:**
  - **F4.1** If re-execution is supported, reset `resultObj`, `_resultComplete` and `_exposureEdges` in `CameraTask.configure` next to `DAQGenericTask.configure`. Otherwise, write down that device tasks are single-run and drop the reset machinery's implication that they aren't.
