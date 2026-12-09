# Architecture review: acq4/devices/Camera/Camera.py

Change: `mini-rig` (175c16bf) .. `claude/partial-task-results` (8fe76c61), limited to `acq4/devices/Camera/Camera.py`. Lens: architecture. I read how the camera's partial-result code is called (`Manager.Task._emitPartialResults`, `DeviceTask.partialResult`, `CameraTaskGui.handlePartialResult`) and what it calls (`DAQGenericTask.partialResult`/`ResultAccumulator`, `FrameAcquisitionFuture.peekAtResult`, `SettlementMixin`).

### F1. The rule for frame timing now lives in two classes, and nothing keeps the copies in step

- **Where:** acq4/devices/Camera/Camera.py:831–851 (`_preciseTimingApplies`, `_settledFrameCount`), 865–903 (`_ExposureEdges`), 1012–1090 (`CameraTaskResult._computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `CameraTaskResult._computeFrameTimes` decides how each frame's time is worked out: when the exposure channel is used, how on-edges are found, and the `triggerProtocol` first-sample rule. Separately, `CameraTask._preciseTimingApplies` and `_ExposureEdges` re-implement the same decision so they can say how many frames are "settled". The camera's claim that "settled means final" holds only while the two copies agree, and the only link between them is a docstring. That docstring ("Uses CameraTaskResult.frameTimes()' edge rule") is already wrong about off-edges: `frameTimes` uses `exd < 0.5` (line 1048), while `_ExposureEdges` uses `exd < -0.5` (line 895). Today this does no harm, because precise times come only from on-edges and the off-edge times feed only unused averages. But anyone who edits `frameTimes` has to know to update a second class in a different place. That includes filling in the stubbed `Normal`-mode guess branch, or using off-edges or `expLen` to place frames. If they don't, the published "settled" frame times will quietly stop matching the final ones. `CameraTaskResult` also reads the whole exposure row of a partial DAQ result and ignores its `settlement()`. It is correct only because `CameraTask` limited the frames beforehand, so the invariant belongs to neither class.
- **Importance:** 3. Hidden coupling around the PR's main guarantee, and its documentation is already inaccurate; there is no live bug.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the edge detection into one helper, used both by `_computeFrameTimes` (on the full row) and by the incremental settled count (on the settled prefix), so the thresholds and the first-sample rule are written once.
  - **F1.2** Make "how many of these frames have final times, given this much settled exposure data" a method of `CameraTaskResult`, next to `frameTimes`, and have `CameraTask` call it. The class that owns the timing rule then also owns the settledness rule.
  - **F1.3** At the very least, correct the `_ExposureEdges` docstring so it does not claim to share the off-edge rule with `frameTimes`.

### F2. The camera hand-rolls the "finish the partial object" protocol, with a weaker failure rule than the DAQ code

- **Where:** acq4/devices/Camera/Camera.py:764–791 (`getResult`), 793–816 (`partialResult`), 933–961 (`_updatePartial`, `_isPrefixOf`, `_finish`); compare acq4/devices/DAQGeneric/resultAccumulator.py:158–217
- **Scope:** in-diff
- **Problem:** The PR's contract is that `getResult()` returns the same object `partialResult()` published, or logs and raises. `ResultAccumulator` does this: it raises `RuntimeError` on any mismatch, and it gives up on the partial lock after a timeout. `CameraTask` re-implements the same lifecycle by hand: a non-blocking partial lock, a completion flag, then finishing in place. When the final frames do not extend the published ones, it logs a warning and returns a new `CameraTaskResult` (line 778). A consumer that kept the partial object would then be showing a result that is not the stored one. The TaskRunner camera dock keys its repaints on `id(result)`. Its `_finish` also blocks on `self.lock` with no timeout. Because the protocol is copied rather than shared, every device that adds partials re-decides these rules, and anyone checking the PR's "loud failures" claim has to read every device. As far as I can see the mismatch branch can't be reached today: `peekAtResult` returns a prefix of the list that later becomes the final result. So this is a contract inconsistency, not a live bug.
- **Importance:** 3. A guarantee stated in the PR is implemented differently per device, and the camera's version is the weaker one.
- **Action:** fix
- **Solutions:**
  - **F2.1** Make the camera's mismatch path log an error and raise, like `ResultAccumulator._fail`, and take `result.lock` with a timeout in `_finish`.
  - **F2.2** If more devices are expected to publish partials, move the shared part (lock-or-timeout, mismatch means raise, mark complete once) into a small helper next to `SettlementMixin`, so devices supply only "build" and "verify prefix".

### F3. Fixed-count acquisition is detected two different ways

- **Where:** acq4/devices/Camera/Camera.py:809–811 (`getattr(self._future, "peekAtResult", None)`), 818–829 (`settleSpecs` checks `self.fixedFrameCount`)
- **Scope:** in-diff
- **Problem:** `settleSpecs()` reports frames as never settling when `self.fixedFrameCount is not None`. `partialResult()` decides whether frames can be published by checking whether the future happens to have a `peekAtResult` method. The two give the same answer only because fixed-count runs currently use an `asynch(...)` future rather than `FrameAcquisitionFuture`. If someone switches fixed-count runs to `acquireFrames(n=...)` (which supports a fixed count and has `peekAtResult`), partials will start publishing frames while the TaskRunner `!` report still says they won't update.
- **Importance:** 2. An easy, obvious fix that removes a hidden dependency on the future's type.
- **Action:** fix
- **Solutions:**
  - **F3.1** Use `self.fixedFrameCount is None` in `partialResult()`, the same test `settleSpecs()` uses, and call `self._future.peekAtResult()` directly.

### F4. Per-run partial state is reset in a different place from the DAQ half of the same task

- **Where:** acq4/devices/Camera/Camera.py:629–632 (`resultObj`, `_resultComplete`, `_exposureEdges` set in `__init__`), 646 (`configure`); compare acq4/devices/DAQGeneric/DAQGeneric.py `configure()` calling `self._resultAcc.reset()`
- **Scope:** in-diff
- **Problem:** `DAQGenericTask` throws away its partial and final result in `configure()`, ready for a new run. `Manager.Task.execute()` calls `configure()` on every run and resets the task's own partial-result state there. `CameraTask` sets its matching state only in `__init__`. If a task object is executed again, the DAQ result starts fresh, but the camera keeps returning the old completed `CameraTaskResult`, and `_ExposureEdges` keeps a cached row and scan position from the previous run. The stale `resultObj` was already there before this change. The change makes it worse by adding more per-run state and splitting its lifecycle across two hooks of one object.
- **Importance:** 2. Matters only if task objects are reused, but the fix is a few lines in `configure()`.
- **Action:** fix
- **Solutions:**
  - **F4.1** Reset `resultObj`, `_resultComplete` and `_exposureEdges` at the start of `CameraTask.configure()`, under `_partialLock`, next to the DAQ reset.
