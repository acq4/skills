# Architecture review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: architecture. Scope: `acq4/devices/Camera/Camera.py` only. I read the camera diff, plus the code it calls and the code it has to match: `acq4/util/partial_results.py` (`SettlementMixin`, `SettleSpec`), `DAQGenericTask.getResult/partialResult/settleSpecs` and `ResultAccumulator.getResult/_finish` (`acq4/devices/DAQGeneric/resultAccumulator.py`), and `FrameAcquisitionFuture.peekAtResult`.

### F1. Two copies of the frame-timing rules: `CameraTask` re-derives what `CameraTaskResult.frameTimes()` decides, and the copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:831–851 (`_preciseTimingApplies`, `_settledFrameCount`), 865–903 (`_ExposureEdges`), 1033–1086 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** Which frames count as settled depends on two facts that `CameraTaskResult._computeFrameTimes()` owns: whether exposure-channel timing applies, and where the exposure pulses are. The change does not ask the result for either. Instead it adds a second copy of each to `CameraTask`. (a) `_preciseTimingApplies()` restates the trigger-mode / `triggerProtocol` condition, and its docstring says it is "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". (b) `_ExposureEdges` re-implements the edge detection, and its docstring says it uses "frameTimes()' edge rule". Nothing ties the copies together except those docstrings, and they already differ. `_computeFrameTimes` finds off-edges with `exd < 0.5` (line 1048: every sample that does not rise). `_ExposureEdges` uses `exd < -0.5` (line 895). The `startsHigh` handling also lives in both places. So anyone who changes how frame times are derived, for example to fix that `< 0.5` line or to add the "Normal trigger mode" guess its `pass` branch leaves for later, has to know that a separate class in a separate object decides settledness and must change with it. If they miss it, frames get published as settled with times that the final computation then rewrites. That breaks "settled means final" without any error. The cost falls on whoever next touches camera timing.
- **Importance:** 4. The contract "settled frames have final times" rests on two hand-synchronised implementations that already diverge.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the rules into one place that owns frame timing, for example a small `_FrameTiming` helper used by both `_computeFrameTimes` and the settledness count. It would hold the "precise timing applies" predicate and an incremental edge scanner that `_computeFrameTimes` also uses for its on/off edges. Then `CameraTask._settledFrameCount` becomes a query on it.
  - **F1.2** At minimum, have `_computeFrameTimes` call `_preciseTimingApplies()` and a shared edge-finding function. Add a test that runs both over the same exposure trace and checks that their pulse counts match.

### F2. On mismatch the camera swaps in a different result object instead of failing, which breaks the cross-device "same object" contract

- **Where:** acq4/devices/Camera/Camera.py:775–785
- **Scope:** in-diff
- **Problem:** The PR's contract, which `ResultAccumulator._finish` enforces for DAQ devices, is this: the object a device publishes as a partial is the object `getResult()` returns, and if the final data disagree with published settled values, `getResult()` logs and raises "instead of returning a different object". `CameraTask.getResult` breaks this. When `_isPrefixOf` fails, it logs a warning and builds a fresh `CameraTaskResult`. The partial object that docks, analysis modules and handlers already hold never becomes `isComplete()`. Its published frames were not final, yet no failure was raised. So one device type has its own failure policy, and consumers cannot rely on the identity/completion invariant in general. They have to handle "partial object abandoned" for cameras only, and nothing marks it beyond a log line. Anyone writing a generic partial-result consumer, or changing the failure policy later, now has two behaviours to keep track of.
- **Importance:** 4. It contradicts the stated architecture of the feature in the one device that diverges from it.
- **Action:** fix
- **Solutions:**
  - **F2.1** Do what `ResultAccumulator._fail` does: log an error and raise `RuntimeError` when the final frames do not extend the settled frames.
  - **F2.2** If keeping the new-object fallback is deliberate, put it in the shared contract (`SettlementMixin` / `DeviceTask.partialResult` docs, and something consumers can detect, such as marking the abandoned partial). Also correct the PR description's "Loud failures" claim.

### F3. Capability sniffing of the future duplicates the `fixedFrameCount` decision

- **Where:** acq4/devices/Camera/Camera.py:809–811, 820–821
- **Scope:** in-diff
- **Problem:** `partialResult()` decides whether frames can be read mid-run with `getattr(self._future, "peekAtResult", None)`, which works only because the fixed-count path stores a different future type (an `asynch(...)` task) in `self._future`. `settleSpecs()` makes the same decision from `self.fixedFrameCount`. The fact "fixed-count acquisitions deliver frames only at the end" is therefore spread across two signals, one of which depends on which methods the future class happens to have. If someone adds `peekAtResult` to the generic task class, or switches fixed-count acquisition to a `FrameAcquisitionFuture`, `partialResult` and `settleSpecs` will disagree without any error.
- **Importance:** 2. Small and local, but easy to fix.
- **Action:** fix
- **Solutions:**
  - **F3.1** Branch on `self.fixedFrameCount is None` in `partialResult()` and call `self._future.peekAtResult()` directly.

### F4. Partial updates depend on two non-blocking locks, so consumer reads can silently hold back settlement

- **Where:** acq4/devices/Camera/Camera.py:631, 798–816, 933–947, 1008–1010
- **Scope:** in-diff
- **Problem:** Two non-blocking locks serialise the camera's partial path. `CameraTask._partialLock` is taken with `acquire(blocking=False)`. `CameraTaskResult.lock` is taken with `tryLock()`, and `_updatePartial` is "Skipped while the lock is held". The change also makes `frameTimes()` (and so `asMetaArray()`) hold `result.lock` for the whole timing computation. So any consumer that reads the partial on the GUI thread, which is what the camera dock does, makes the reader thread skip that update with no record. Settlement for that chunk is lost until the next partial. The DAQ side handles the same problem differently: `ResultAccumulator` has a single lock with a timeout and fails loudly. As a result, the camera result's lock now has two jobs, protecting its caches for readers and gating the producer. Anyone who later makes a reader method take the lock for longer (or adds one) slows partial delivery without knowing it.
- **Importance:** 3. A reviewer should notice it. It is defensible as "never block the reader thread", but the skip is invisible.
- **Action:** log_friction
- **Solutions:**
  - **F4.1** Split the producer state (settled frame list, settled count) from the reader caches. Guard the producer state with its own short lock, so readers computing `frameTimes()` never block an update.
  - **F4.2** If the skip stays, record it (a counter or a debug log) so a stalled frame count during a run can be diagnosed.

### F5. `CameraTask` drives `CameraTaskResult` through its private methods and lock

- **Where:** acq4/devices/Camera/Camera.py:775–785, 805–813, 933–959
- **Scope:** in-diff
- **Problem:** The task decides settledness (F1) and pushes it into the result through `_updatePartial`, `_isPrefixOf` and `_finish`. Those methods each take the result's lock in a different way: none, `tryLock`, or blocking. The task also holds its own `_partialLock` around them. This splits the result's lifecycle between the two classes: the result does not know why its frames are settled, and the task does not own the frames it publishes. It is tolerable inside one module. But it makes F1 and F4 harder to fix, because any change to the settlement policy touches both classes and both locks.
- **Importance:** 2. Minor on its own; it mainly amplifies F1 and F4.
- **Action:** ignore
- **Solutions:**
  - **F5.1** If F1.1 is done, let the result compute its own settled count from the frames and DAQ result it is given. Then the task's `partialResult()` only feeds it inputs.
