# Architecture review: acq4/devices/Camera/Camera.py (175c16bf..8fe76c61)

Lens: architecture. Scope: Camera.py only. I assumed the code works and looked at where responsibilities sit and what machinery the change adds.

### F1. The "which frames are settled" rule re-implements the frame-time rule in a second place, and the two already differ

- **Where:** acq4/devices/Camera/Camera.py:827-840 (`_preciseTimingApplies`), 842-851 (`_settledFrameCount`), 865-905 (`_ExposureEdges`); compare 1019-1063 (`CameraTaskResult._computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** Whether a frame's time is final is decided by `CameraTask` (`_preciseTimingApplies`, `_ExposureEdges`), but what the final time is lives in `CameraTaskResult._computeFrameTimes`. The edge detection and the "exposure timing applies" predicate (triggerMode != Normal or triggerProtocol, plus an exposure channel) are written twice. The `_ExposureEdges` docstring says it uses frameTimes' edge rule, but it does not. `_computeFrameTimes` finds off-times with `exd < 0.5`, which matches every sample that is not a rising edge. `_ExposureEdges` uses `exd < -0.5`, a true falling edge. So `completePulses()` counts a frame as settled by a different criterion than the one that later computes its time. Any future change to the exposure-timing rule (a new trigger mode, a different edge threshold) must be made in both places. If it is made in only one, partial frames are released at the wrong moment, and nothing but a test of that exact case catches it. The result also still reaches into `self._task.camCmd`, and `CameraTask` now reads the same keys independently.
- **Importance:** 4 — duplicated rule with an existing divergence; the "settled means final" guarantee rests on the two copies agreeing.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the edge-detection rule and the "exposure timing applies" predicate into one small helper module-level function or class (for example `exposureEdges(ex, startsHigh)` and `usesExposureTiming(camCmd, hasExposure)`). Have both `_computeFrameTimes` and `_ExposureEdges`/`_preciseTimingApplies` call it, so there is one definition of an on-edge and an off-edge.
  - **F1.2** If the `< 0.5` off rule in `_computeFrameTimes` is the actual bug (it likely is), fix it in the shared helper and add a test comparing `completePulses()` against the final `frameTimes()` on the same trace.

### F2. Result objects are now mutated in place across threads, which is why the change needs three layers of synchronisation

- **Where:** acq4/devices/Camera/Camera.py:631 (`_partialLock`), 793-812 (`partialResult`), 930-945 (`_updatePartial` with `lock.tryLock()`), 957-965 (`_finish`), 770-785 (`getResult`)
- **Scope:** in-diff
- **Problem:** `CameraTaskResult` is created during the run and then changed by the DAQ reader thread (`_updatePartial`), then completed by `getResult` on another thread (`_finish`). To make that safe the change adds a non-blocking `_partialLock` on the task and a `tryLock` on the result's own recursive `lock`. It also adds an unlocked `_resultComplete` flag that `partialResult` reads before and after taking the lock. When either lock is busy the partial is dropped silently, and `partialResult` returns whatever `self.resultObj` is, which may be `None`. Consumers hold a live object whose `frames()`, `asArray()` and `frameTimes()` change underneath them (a docked viewer that calls `frames()` then `frameTimes()` can see two different frame counts). The machinery is correct only as long as every future writer remembers to follow the same acquire order and skip-if-busy convention. Whoever adds the next mutation (for example a new cached derived value) has to know it. The cost falls on maintainers of `CameraTaskResult` and on consumers such as docks and analysis modules.
- **Importance:** 3 — contained and deliberate, but it is the part most likely to break under later change, and a dropped partial is invisible.
- **Action:** log_friction
- **Solutions:**
  - **F2.1** Keep one lock. Have `CameraTaskResult` own all mutation (a single `_advance(frames, daqResult)` entry point that takes its lock) and drop `_partialLock` plus the unlocked flag. The task would only call it, and `isComplete()` already carries the completion state.
  - **F2.2** Publish immutable snapshots for partials (a new result per partial, each with its own frames list) and keep only the final object as the one that `getResult` completes. This removes in-place mutation of frames, but it conflicts with the stated "partial is the final object" design, so raise it with the author first.

### F3. `partialResult` decides "fixed-count acquisition" by probing the future for a method

- **Where:** acq4/devices/Camera/Camera.py:808-811 (`getattr(self._future, "peekAtResult", None)`); compare 821 (`settleSpecs` branches on `self.fixedFrameCount`)
- **Scope:** in-diff
- **Problem:** The same fact, that frames only arrive at the end for fixed-count acquisitions, is expressed two ways. `settleSpecs` uses `fixedFrameCount`. `partialResult` infers it from whether the future happens to have `peekAtResult`. The fixed-count future (from `driverSupportedFixedFrameAcquisition`) and `FrameAcquisitionFuture` have no shared interface. `CameraTask` reaches around that gap with duck typing, and the test fake `FakeFixedFuture` is built to mimic the gap. A driver whose fixed-count future gains `peekAtResult` would silently begin delivering frames that `settleSpecs` still declares as never updating. The `TODO` on the existing `_future.stop()` line is the same missing interface.
- **Importance:** 2 — small, but the inconsistency is easy to remove.
- **Action:** fix
- **Solutions:**
  - **F3.1** Branch on `self.fixedFrameCount is not None` in `partialResult` (the same predicate as `settleSpecs`) and call `peekAtResult()` only otherwise.
  - **F3.2** Give both future types a common `peekAtResult()` (empty for fixed-count) so the task does not probe.

### F4. Settlement policy for frames sits in `CameraTask`, but the incremental scan state lives on the task and survives only by convention

- **Where:** acq4/devices/Camera/Camera.py:632 (`_exposureEdges`), 842-851 (`_settledFrameCount`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` is a cache of a scan over one specific `daqResult` array and row index. It is stored on the task and created lazily from `daqResult.listColumns("Channel").index("exposure")`. `CameraTask` therefore depends on the DAQ result's column layout and on the array being the same object, filled in place for the whole run. If `DAQGenericTask.partialResult` ever returns a different array (for example the "new object" path, as `LaserTask` does), the row index and `_scanned` offset go stale with no check. This is a hidden coupling to an invariant owned by another module, and the result and task cannot be tested without it.
- **Importance:** 2 — the invariant holds today and is covered by the "same object" design; flag it so it is written down or asserted.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Key the cached scanner on `id(daqResult)` (or reset it when `daqResult` changes), or assert the array identity in `_settledFrameCount`.
