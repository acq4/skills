# Architecture review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: architecture. Paths in scope: `acq4/devices/Camera/Camera.py`. Callers and callees I read for context: `acq4/util/partial_results.py`, `acq4/devices/DAQGeneric/resultAccumulator.py`, `acq4/devices/DAQGeneric/DAQGeneric.py`, `acq4/devices/NiDAQ/nidaq.py` (chunk dispatch), `acq4/Manager.py` (`Task.emitPartialResults`), `acq4/devices/Camera/taskGUI.py`, `acq4/devices/Camera/tests/test_camera_partial_results.py`.

### F1. Which frames have final times is worked out by a second copy of `frameTimes()`'s logic, in a different class, and the copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`CameraTask._preciseTimingApplies`), 839–862 (`_settledFrameCount`), 865–903 (`_ExposureEdges`), against 1012–1092 (`CameraTaskResult._computeFrameTimes`, especially 1041 and 1048)
- **Scope:** in-diff
- **Problem:** The rule that says when a frame is settled is meant to follow from how `CameraTaskResult._computeFrameTimes()` assigns frame times. Instead it is written again from scratch on `CameraTask`. `_preciseTimingApplies` re-states the trigger-mode/`triggerProtocol`/exposure-channel conditions that make `_computeFrameTimes` produce precise times. `_ExposureEdges` re-implements its pulse detection incrementally. Two docstrings hold the copies together: "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel" and "Uses CameraTaskResult.frameTimes()' edge rule". The second claim is already false. `_computeFrameTimes` finds off-edges with `exd < 0.5` (line 1048), but `_ExposureEdges` uses `exd < -0.5` (line 895). `_computeFrameTimes` also never uses off-edges for the times it returns: `txLen` and `expLen` are computed and then dropped, and frame *i* simply gets `onTimes[i]`. So `completePulses()` holds a frame back until its falling edge arrives, which adds one exposure length of lag. `settleSpecs()` then reports the exposure channel's delay alone, which understates that lag. The test helper `completePulses` in test_camera_partial_results.py is a third copy. Cost: anyone who changes how frame times are derived has to find and update copies in two classes plus a test. Examples of such changes: fixing the off-edge expression, changing the `triggerProtocol` first-edge rule, or adding the "Normal mode" guess that the `pass` branch hints at. If one copy is missed, a frame is published as settled with a time that later changes, and the `test_partial_frame_times_are_final_times` check covers only the PRECISE fixture.
- **Importance:** 3: settledness is the change's core promise, and here it depends on hand-synchronised duplicate logic split across two classes.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the settledness rule onto `CameraTaskResult` next to `_computeFrameTimes`, so both are derived from one place: a single helper that, given an exposure prefix and the trigger config, returns the on-edge indices, with `frameTimes` and the settled count both reading from it. Keep only the incremental-scan cache on the task.
  - **F1.2** At minimum, make `_ExposureEdges` match what `_computeFrameTimes` actually uses: on-edges only, no off-edge requirement. Then correct the docstring so it no longer claims to mirror a rule it doesn't.

### F2. The camera's partial-to-final hand-off fails differently from the DAQ path the PR describes, and repeats that path's machinery

- **Where:** acq4/devices/Camera/Camera.py:764–791 (`getResult`, warning and new object at 777–779), 793–816 (`partialResult`), 933–961 (`_updatePartial`, `_isPrefixOf`, `_finish`); compare acq4/devices/DAQGeneric/resultAccumulator.py `_finish` / `_fail`
- **Scope:** in-diff
- **Problem:** The stated intent says that when settled data disagrees with the final data, `getResult()` "logs and raises instead of returning a different object". `ResultAccumulator` does exactly that. `CameraTask.getResult` logs a warning and returns a *new* `CameraTaskResult` instead. A test pins this behaviour: `test_final_frames_that_do_not_extend_the_partial_give_a_new_object`. Consumers that kept the partial object, such as the dock keyed by `id(result)` and handlers told "the live object getResult() will return", are left with an object that never becomes complete. `CameraTask` also re-implements the lifecycle `ResultAccumulator` already owns: a complete flag, a partial lock taken non-blockingly on the reader thread, a lock-and-finish step in `getResult`, and an in-place `_finish`. Its failure policy is different, and it has no timeout (it uses `tryLock` skips instead of `_FINISH_LOCK_TIMEOUT`). Cost: the "same object, settled never rewritten, fail loudly" contract lives in two hand-written versions. Anyone changing the contract (for example, adding early stop, which the intent names as the next step) has to change both and keep their failure modes in step. Readers of the PR description are also told something the camera doesn't do.
- **Importance:** 3: a documented cross-device contract is enforced inconsistently, and the inconsistency is locked in by a test.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Make the camera follow the stated contract: log an error and raise when the final frames don't extend the published settled frames, and change the test to expect that.
  - **F2.2** If returning a new object is the intended policy for cameras, say so in the PR description and in `DeviceTask.partialResult`'s docstring, so consumers know the partial object may be abandoned.
  - **F2.3** Longer term, pull the complete-flag/finish-lock/consistency-check lifecycle into a small shared helper that both `ResultAccumulator` and `CameraTask` use, each supplying its own "fill" and "fits" steps.

### F3. Mutating the camera result in place across threads needs three locks and silent skipped updates

- **Where:** acq4/devices/Camera/Camera.py:631, 793–816 (`_partialLock`, taken non-blockingly), 933–947 (`_updatePartial` uses `self.lock.tryLock()` and returns if busy), 1008–1010 (`frameTimes` now holds `self.lock`)
- **Scope:** in-diff
- **Problem:** The reader thread updates a `CameraTaskResult` that the GUI thread reads at the same time (`CameraTaskGui._showLiveImage`, analysis modules). To make that safe, the change layers `CameraTask._partialLock` (non-blocking), the result's own recursive `lock` (`tryLock`, skipping on contention), and the DAQ accumulator's `_lock`, which `DAQGenericTask.partialResult()` takes inside `_partialLock`. Any consumer that holds `result.lock` stops the result advancing, and nothing reports it, because `asMetaArray()` on a large stack holds that lock while it concatenates. Lock-free readers such as `frames()` and `info()` only work because `_updatePartial` swaps the `_frames` reference instead of appending. Nothing written down captures that constraint, and a later "optimisation" to append in place would break those readers. The camera's frames are a list of immutable `Frame` references, so publishing a fresh snapshot per partial would cost almost nothing. The only reason not to is the cross-device "partial object is the final object" identity rule.
- **Importance:** 2: it works as designed, but the synchronisation is a cost the identity requirement forces on the device least suited to it, and any future change to this class has to work around it.
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Add a line to `docs/architecture-friction.md` noting that the identity requirement forces in-place mutation and its locks onto `CameraTaskResult`. Add a one-line comment at `_updatePartial` stating that `_frames` must be replaced, never mutated, because `frames()`/`info()` read it without the lock.
  - **F3.2** If the identity rule is ever relaxed for cameras, publish an immutable per-partial snapshot that shares the `Frame` objects, and drop `_partialLock`/`tryLock`.

### F4. `partialResult()` learns about fixed-count acquisition by duck-typing the future, while `settleSpecs()` checks the config

- **Where:** acq4/devices/Camera/Camera.py:809–811 (`getattr(self._future, "peekAtResult", None)`), 818–822 (`settleSpecs` checks `self.fixedFrameCount`)
- **Scope:** in-diff
- **Problem:** Two methods of the same class decide "fixed-count mode delivers no partial frames" in two different ways. `partialResult` relies on the `asynch(...)` future not having `peekAtResult`, while `settleSpecs` reads `fixedFrameCount`. If `asynch` futures ever gain a `peekAtResult` (or `driverSupportedFixedFrameAcquisition` returns a `FrameAcquisitionFuture`), `partialResult` would start publishing frames that `settleSpecs` still reports as never settling. The coupling to the future's concrete type is implicit.
- **Importance:** 2: small, with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Branch on `self.fixedFrameCount is not None` in `partialResult`, as `settleSpecs` does, and call `self._future.peekAtResult()` directly otherwise.

### F5. The camera's per-run partial state isn't reset with the DAQ half it depends on

- **Where:** acq4/devices/Camera/Camera.py:629–632 (state set only in `__init__`), 646 (`configure` doesn't reset it); compare `DAQGenericTask.configure` calling `self._resultAcc.reset()`
- **Scope:** in-diff
- **Problem:** `Manager.Task.execute` resets per-run partial state, and `DAQGenericTask.configure()` resets its accumulator on every run. `CameraTask` keeps `resultObj`, `_resultComplete` and `_exposureEdges` (with its cached row index and scan position) for the lifetime of the task. Re-executing a `Manager.Task` would give a fresh DAQ result but return the first run's completed camera result from both `partialResult()` and `getResult()`. Caching `resultObj` across runs predates this change, and TaskRunner creates a new Task per run, so this rarely bites today. But the change adds more per-run state to the gap, and the base class it builds on now resets each run while this class doesn't.
- **Importance:** 2: the lifecycle is inconsistent and the fix is cheap, but nothing in-tree re-executes a camera task today.
- **Action:** fix
- **Solutions:**
  - **F5.1** Reset `resultObj`, `_resultComplete` and `_exposureEdges` at the start of `CameraTask.configure()`, under `_partialLock`.
