# Architecture review: acq4/devices/Camera/Camera.py (175c16bf..8fe76c61)

Lens: architecture. Scope: `acq4/devices/Camera/Camera.py` only. Line numbers refer to the head commit.

### F1. Camera keeps its own partial-to-final lifecycle, and its mismatch policy contradicts the DAQ contract

- **Where:** acq4/devices/Camera/Camera.py:764–791, 793–815, 933–962; compare acq4/devices/DAQGeneric/resultAccumulator.py:158–190
- **Scope:** in-diff
- **Problem:** The PR states two rules for every device: the partial result *is* the final result, and if they disagree `getResult()` "logs and raises instead of returning a different object". DAQGeneric meets both through `ResultAccumulator`, which owns the lock, the finish serialization, the listener timeout and the `_fail()` path. CameraTask writes a second copy of that machinery by hand: `_partialLock`, `_resultComplete`, `_updatePartial`, `_isPrefixOf`, `_finish`. In that copy, when the final frames do not extend the published ones, line 778 logs a warning and returns a **new** `CameraTaskResult`. A dock or analysis module that kept the partial object then holds an object that never completes (`isComplete()` stays False), while `getResult()` hands out a different one. So the one device that wraps a DAQ result follows a different contract from the DAQ result it wraps. Anyone changing the partial-result contract (timeouts, failure flags such as `partialsFailed`, verification) now has to change two state machines in two styles, and consumers cannot count on one guarantee across device types.
- **Importance:** 4: the PR's main guarantee does not hold for cameras, and the duplicated lifecycle will drift.
- **Action:** fix
- **Solutions:**
  - **F1.1** On a prefix mismatch, log and raise as `ResultAccumulator._fail` does, rather than returning a new object.
  - **F1.2** Move the shared lifecycle into `acq4/util/partial_results.py` (try-lock publish, serialized finish with a timeout, fail on mismatch) and use it from both `ResultAccumulator` and `CameraTask`, so cameras supply only frame-specific settlement.

### F2. The exposure-timing rule now lives in three places, and the copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:865–903 (`_ExposureEdges`), 831–837 (`_preciseTimingApplies`), 1012–1070 (`_computeFrameTimes`, especially 1048 and 1057–1060)
- **Scope:** in-diff
- **Problem:** Whether a frame counts as settled depends on knowing how `frameTimes()` will derive its time. The change does not ask `frameTimes()` for that. It restates the rule twice:
  - `_ExposureEdges`'s docstring says it "Uses CameraTaskResult.frameTimes()' edge rule", but its off-edge test is `exd < -0.5` (line 895). `_computeFrameTimes` uses `exd < 0.5` (line 1048), which counts every sample that is not a rising edge. The docstring's claim is false as written.
  - `_preciseTimingApplies` decides precise timing from `triggerMode`/`triggerProtocol` and `"exposure" in self.bufferedChannels`. `_computeFrameTimes` decides it from `daqResult.hasColumn("Channel", "exposure")` plus its own copy of the trigger test (1057–1060).

  The settledness logic is therefore a hand-kept mirror of the timing logic in another class. If someone fixes or changes how `frameTimes()` finds pulses (the off-edge test at 1048 looks like a candidate), the settled-frame count will quietly stop matching. Nothing ties the copies together, so the "frames count as settled only once the exposure data explaining their timing has settled" guarantee rests on reviewers noticing.
- **Importance:** 4: knowledge is duplicated across the producer/consumer boundary, it has already diverged, and its comment is false.
- **Action:** fix
- **Solutions:**
  - **F2.1** Pull the pulse detection into one helper, for example an incremental `_ExposureEdges` with a method that returns on/off indices. `_computeFrameTimes` uses it on the full trace and `_settledFrameCount` uses it incrementally.
  - **F2.2** Give `CameraTaskResult` one predicate, `usesExposureTiming()`, that both `frameTimes()` and `settleSpecs()`/`_settledFrameCount` call, in place of the two trigger tests.
  - **F2.3** At minimum, correct the `_ExposureEdges` docstring and add a test asserting that both paths find the same pulses on one trace.

### F3. Partial updates are dropped without a trace whenever a consumer holds the result's lock

- **Where:** acq4/devices/Camera/Camera.py:933–947 (`_updatePartial` try-lock), 1008–1010 (`frameTimes` now holds `self.lock` for the whole computation), 979–984
- **Scope:** in-diff
- **Problem:** The result's `lock` used to guard lazy caches only. It now also gates the producer: `_updatePartial` returns without doing anything if any reader holds it. The intended readers (the camera dock showing the newest frame, `AnalysisModule.newPartialFrame`) call `asArray`/`asMetaArray`/`frameTimes` on this same object from the GUI thread, and `frameTimes` now holds the lock across the whole exposure analysis. A slow or frequent reader therefore delays settlement for every other consumer, with nothing to show it happened. The DAQ side handles the same contention with a bounded wait and a loud failure (`_FINISH_LOCK_TIMEOUT`, `partialResultErrors`). The camera has two locks (`task._partialLock`, `result.lock`) with an ordering that is implied rather than documented, and two different contention policies (skip on partial, block forever in `_finish`). That makes the threading hard to reason about for whoever next adds a reader or a producer.
- **Importance:** 3: the synchronization added is ad hoc and differs from the DAQ path; for now the cost is lag and opacity, not wrong data.
- **Action:** fix
- **Solutions:**
  - **F3.1** Keep consumer cache locking separate from producer state: publish a new immutable frames list and settled count under a short internal lock, and let the reader-side caches use their own lock.
  - **F3.2** If the try-lock stays, record skipped updates (a counter or a `partialResultErrors` entry), state the `_partialLock` -> `result.lock` order in a comment, and give `_finish` the same bounded wait as `ResultAccumulator`.

### F4. Fixed-count mode is detected two different ways

- **Where:** acq4/devices/Camera/Camera.py:809–811 (`getattr(self._future, "peekAtResult", None)`), 820–822 (`self.fixedFrameCount is not None`)
- **Scope:** in-diff
- **Problem:** `settleSpecs()` reports that frames never settle when `fixedFrameCount` is set. `partialResult()` reaches the same answer only because the fixed-count future (`asynch(driverSupportedFixedFrameAcquisition)`, line 731) happens to lack `peekAtResult`. If that future gains `peekAtResult`, or the free-running path's future loses it, the declared spec and the actual behaviour diverge without warning. It also ties `partialResult` to the method set of concrete future classes when it should depend on the task's own mode.
- **Importance:** 2: an easy, obvious fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Branch on `self.fixedFrameCount is not None` in `partialResult()`, as `settleSpecs()` does, and call `self._future.peekAtResult()` directly otherwise.

### F5. Task and result drive each other through private members

- **Where:** acq4/devices/Camera/Camera.py:776–783, 813 (task calls `result._isPrefixOf`, `_finish`, `_updatePartial`), 1046, 1057–1060 (result reads `self._task.camCmd`)
- **Scope:** in-diff (the back-reference to the task predates this change)
- **Problem:** The change gives `CameraTaskResult` a producer-side protocol of underscore methods called by `CameraTask`. The result already reaches back into the task's command. The two classes are now coupled both ways, so neither can change its internals without editing the other. It stays inside one module, which limits the damage.
- **Importance:** 2: contained in one file, but it compounds F1 and F2.
- **Action:** log_friction
- **Solutions:**
  - **F5.1** Pass the timing configuration (trigger mode, triggerProtocol, exposure row) into `CameraTaskResult` at construction, and name the producer methods as a small documented interface.
