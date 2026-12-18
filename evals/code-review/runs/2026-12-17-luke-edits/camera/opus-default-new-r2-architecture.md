# Architecture review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: architecture. Scope: `acq4/devices/Camera/Camera.py`. To see how the camera code is called and what it calls, I read `Manager.Task` (emitPartialResults/stop), `NiDAQ` `_onChunk`, `SuperTask._joinReader`, `DAQGenericTask`/`ResultAccumulator`, `partial_results.py`, `Camera/taskGUI.py`, `MockCameraTask`, and AGENTS.md/CONTRIBUTING.md.

### F1. getResult() quietly returns a different object when the partial frames don't match, which contradicts the stated contract and the DAQ path

- **Where:** acq4/devices/Camera/Camera.py:775–785 (`getResult`), 949–952 (`CameraTaskResult._isPrefixOf`)
- **Scope:** in-diff
- **Problem:** The stated intent says: "If settled values, layout or dtype disagree with the final data … `getResult()` logs and raises instead of returning a different object". `ResultAccumulator._finish` does that (`_fail` → `logger.error` + `RuntimeError`). The camera does the opposite. It logs a *warning* and hands back a fresh `CameraTaskResult`. That is two policies for one contract in the same change. Consumers were told the partial object *is* the object `getResult()` returns (`Task.addPartialResultHandler`, `TaskGui.handlePartialResult` docstrings): analysis modules, programmatic handlers, and the camera dock keyed by `id(result)`. They would keep the stale object without any error, and frames already published as "settled" turn out not to be final. AGENTS.md also says not to swap a failure for a plausible-looking result. The case also looks unreachable. The partial frames are `arrived[:n]` taken from `FrameAcquisitionFuture.peekAtResult()`, a copy of an append-only `_frames` list. The final frames are `future.wait()`, which resolves with that same list (`resolve(self._frames)`). A fixed-count acquisition only ever publishes `[]`. The branch is therefore defensive code for a state that cannot occur, written so that it hides the contract violation if the state ever does occur.
- **Importance:** 4. It contradicts the stated "loud failures" contract and differs from the DAQ result path in the same change.
- **Action:** fix
- **Solutions:**
  - **F1.1** Delete `_isPrefixOf` and the fallback, and always `_finish()` the existing object. The future's list is append-only, so a mismatch cannot happen. Removing the check removes the second policy.
  - **F1.2** If the check stays, make it behave like `ResultAccumulator._fail`: log an error and raise `RuntimeError`. Don't return a new object. Keeping the warning is not an equal alternative, because consumers holding the partial object would never find out.

### F2. The frame-timing rule is split across CameraTask and CameraTaskResult, kept in step only by docstrings, and already disagrees

- **Where:** acq4/devices/Camera/Camera.py:831–850 (`_preciseTimingApplies`, `_settledFrameCount`), 865–903 (`_ExposureEdges`), 1012–1050 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** "Which frames have final times" is decided in `CameraTask`. It uses `_preciseTimingApplies`, which mirrors frameTimes' trigger condition but tests `"exposure" in self.bufferedChannels` where frameTimes tests `daqResult.hasColumn(...)`. It also uses `_ExposureEdges`, a second implementation of the exposure edge detection. The frame times themselves are computed in `CameraTaskResult._computeFrameTimes`. The two are tied together only by docstrings ("Uses CameraTaskResult.frameTimes()' edge rule", "True if CameraTaskResult.frameTimes() will …"). They have already drifted: frameTimes takes off-edges as `exd < 0.5` (line 1048), while `_ExposureEdges` uses `exd < -0.5` (line 895) and its docstring calls that the same rule. A further sign the responsibility sits in the wrong place: on a partial result, `_computeFrameTimes` reads the *whole* exposure row of the live DAQ result, unsettled zero-filled samples included. Only `CameraTask` knows where the settled prefix ends, so `CameraTaskResult` breaks the "read only the settled part" contract it publishes. It comes out right only because zeros contain no rising edges. Anyone who changes how frame times are derived has to know about, and match, a separate incremental copy in another class. If they miss it, settlement goes wrong without any error.
- **Importance:** 3. A duplicated rule split across two owners has already drifted, and the next person to edit frameTimes will not see the copy.
- **Action:** fix
- **Solutions:**
  - **F2.1** Give the rule one owner. Move settled-frame counting into `CameraTaskResult`, which already holds the frames and `daqResult` and already contains the timing rule. It can derive its settled count from `daqResult.settlement()['exposure']` with the same edge-extraction helper that `_computeFrameTimes` uses (one function, run incrementally or over a prefix). `CameraTask.partialResult` then only passes in the arrived frames, and frameTimes reads only the settled exposure prefix.
  - **F2.2** Keep the split but share one edge-extraction function and one "precise timing applies" predicate between `_ExposureEdges` and `_computeFrameTimes`. That removes the drift but leaves the responsibility in two classes.

### F3. The camera adds its own partial/final locking for a race that the task lifecycle mostly rules out, and guards it differently from ResultAccumulator

- **Where:** acq4/devices/Camera/Camera.py:630–632, 766–786, 799–816 (`_partialLock` with non-blocking acquire, double-checked `_resultComplete`), 933–947 (`_updatePartial` `lock.tryLock()` skip)
- **Scope:** in-diff
- **Problem:** `partialResult()` is only ever called from `Task.emitPartialResults`, which `_partialEmitLock` already serializes across all DAQ readers. `getResult()` runs after `Task.stop()`, which has the NiDAQ `SuperTask` join its reader. The only overlap left is a reader that outlives `_READER_JOIN_TIMEOUT` ("continuing without it"). To cover that, the camera adds a second lock with try-acquire, a completion flag checked both before and under the lock, and a try-lock on the result object that silently skips updates. `ResultAccumulator` guards the same handoff a third way: a blocking `_lock.acquire(timeout=2.0)` that raises, plus `_complete`. So every device that publishes partials has to reinvent "no partial writes after the final result" with its own semantics: skip, block, or raise. Each of these mechanisms is concurrency code that is hard to test, and each new device task (or a change to the emission lifecycle) has to reason about all of them. The `result.lock.tryLock()` skip exists for a different reason. The GUI thread reads the live object (`asArray`/`asMetaArray` hold `lock`) while the reader thread changes `_frames` and clears caches. That is a mutable buffer shared across threads, which is exactly what the snapshot alternative avoids.
- **Importance:** 3. It adds intermittent-failure surface, and the camera and DAQ paths behave differently for the same handoff.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Remove the sharing at its source. Make "no emission after stop" a guarantee that `Task`/NiDAQ provides once. For example, `Task.stop()` closes partial emission under `_partialEmitLock` before it calls any `getResult()`, and NiDAQ `_onChunk` drops chunks once its task is stopped. The reader thread then owns the camera's partial state until stop, and `_partialLock`, the double-checked flag, and `ResultAccumulator`'s timeout path can all go. Guarding in each device is worse because every new device has to repeat it and get it right.
  - **F3.2** For the GUI-thread side: publish an immutable snapshot per partial (for the camera, a frames tuple plus the settled count, which is cheap) instead of changing the live object, and drop the `tryLock` skip on `result.lock`. This weakens the author's "the partial result *is* the final result" contract, so it needs a human decision.
  - **F3.3** If both stay, at least make the camera's after-stop behaviour match `ResultAccumulator` (same guard, same failure mode). This is worse than F3.1 because the mechanism stays duplicated.

### F4. Fixed-frame-count acquisitions are detected by duck-typing the future instead of the existing flag

- **Where:** acq4/devices/Camera/Camera.py:809–811 (`getattr(self._future, "peekAtResult", None)`), compared with 821 (`settleSpecs` uses `self.fixedFrameCount`)
- **Scope:** in-diff
- **Problem:** `partialResult()` decides "frames only arrive at the end" by whether the future object happens to have a `peekAtResult` method. That reaches into the type of `asynch(...)`'s generic Future, while `settleSpecs()` makes the same decision from `self.fixedFrameCount`. If the generic Future ever gains `peekAtResult` (or the fixed-count path switches to `FrameAcquisitionFuture`), partials would silently start publishing frames that `settleSpecs` says don't update.
- **Importance:** 2. It is an implicit coupling to another class's attribute set, and the explicit flag already exists.
- **Action:** fix
- **Solutions:**
  - **F4.1** Branch on `self.fixedFrameCount is not None` (no frames) and call `self._future.peekAtResult()` directly otherwise.

### F5. Per-run partial state is set up in `__init__` instead of `configure()`, unlike the DAQ base class

- **Where:** acq4/devices/Camera/Camera.py:629–632
- **Scope:** in-diff
- **Problem:** `DAQGenericTask.configure()` calls `self._resultAcc.reset()` every run, and `LaserTask.configure()` resets `_laserResult`. `CameraTask` sets `resultObj`, `_resultComplete` and `_exposureEdges` only in `__init__`. `Manager.Task` objects are re-executed in places (for example `testpulse.py` reuses `_lastTask`, and `Task.execute()` now calls `_resetPartialResults()`). A reused camera task would return run 1's completed object from `partialResult()` and `getResult()` while its DAQ part resets. Never resetting `getResult()`'s cache is pre-existing (`resultObj` was never reset), but the new state continues that pattern where the rest of this change puts per-run reset in `configure()`.
- **Importance:** 2. The lifecycle is placed inconsistently, and it only matters for re-executed camera tasks.
- **Action:** fix
- **Solutions:**
  - **F5.1** Reset `resultObj`, `_resultComplete` and `_exposureEdges` at the start of `CameraTask.configure()`, as `DAQGenericTask` does.

### F6. The frames SettleSpec claims updates that only another device's DAQ chunks can deliver

- **Where:** acq4/devices/Camera/Camera.py:818–829 (`SettleSpec(0.0, "camera timestamps")`)
- **Scope:** in-diff
- **Problem:** Camera partials are pulled only from DAQ reader threads. The camera has no event source of its own in this design, a known limit the intent states. Its spec still says frames update with zero delay. In a task with no buffered DAQ channels, TaskRunner's `!` report (which shows `updateInterval + delay`) promises an update cadence that never happens. The camera cannot see the delivery mechanism, so this decision sits with the wrong party.
- **Importance:** 2. It misreports in a known, narrow configuration.
- **Action:** fix
- **Solutions:**
  - **F6.1** Have `Task.settleSpecs()` (which knows whether any device emits chunks) mark every component non-updating when no device does, so per-device specs describe only their own delay.
