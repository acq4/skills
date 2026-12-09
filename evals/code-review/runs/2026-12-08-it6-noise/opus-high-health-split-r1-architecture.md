# Architecture review: acq4/devices/Camera/Camera.py

Range: mini-rig 175c16bf..claude/partial-task-results 8fe76c61. Lens: architecture.

### F1. The rule for which frames are settled lives in CameraTask, as a second copy of CameraTaskResult.frameTimes()' timing logic

- **Where:** acq4/devices/Camera/Camera.py:831–852 (`_preciseTimingApplies`, `_settledFrameCount`), 865–903 (`_ExposureEdges`), 1012–1090 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** A frame counts as settled only if its time will not change. That depends on how `CameraTaskResult._computeFrameTimes()` works out times: when it uses the exposure channel, how it finds on-edges, and how it numbers them against frames. The change does not make that rule part of `CameraTaskResult`. It writes a second copy in `CameraTask` (`_preciseTimingApplies`, whose docstring says "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel") plus a separate incremental edge detector (`_ExposureEdges`, whose docstring says it "Uses CameraTaskResult.frameTimes()' edge rule"). The two copies already disagree: `_ExposureEdges` counts an off-edge where the value drops by more than 0.5 (`exd < -0.5`, line 895), but `frameTimes()` uses `exd < 0.5` (line 1048). Today that does no harm, because `frameTimes()` only feeds off-edges into `txLen`/`expLen`, which it never uses. The coupling is the problem. Someone who later changes `frameTimes()` will not know `CameraTask` has to change too, and nothing will tell them. Two examples: filling in the `triggerMode == "Normal"` guess its `pass` branch leaves open, or changing how on-edges are paired with frames. If that happens, partial results will mark frames settled whose times then change in the final result. That breaks "settled means final", and `getResult()` cannot catch it because it compares frame identity, not times. The cost lands on whoever next works on camera frame timing.
- **Importance:** 3. Two copies of one rule, one of which documents the other by name, have already drifted. Nothing breaks today, but the guarantee now depends on someone remembering both.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the settled-frame calculation into `CameraTaskResult`, next to `_computeFrameTimes()`: for example a `settledFrameCount(nArrived)` that owns `_ExposureEdges`. Build both off of one shared helper for edge detection and for deciding whether precise timing applies, so only one place encodes the rule. `CameraTask.partialResult()` then just asks the result.
  - **F1.2** At minimum, make the edge rule a single module-level function used by both `_ExposureEdges.update` and `_computeFrameTimes`, and drop the docstring claim that the two match.

### F2. The camera implements the finish-the-same-object contract separately from ResultAccumulator, with a weaker, different failure policy

- **Where:** acq4/devices/Camera/Camera.py:764–791 (`getResult`), 793–816 (`partialResult`), 949–961 (`_isPrefixOf`, `_finish`); compare acq4/devices/DAQGeneric/resultAccumulator.py:158–200
- **Scope:** in-diff
- **Problem:** DAQ device tasks hand their result lifecycle to `ResultAccumulator`. It allocates the result once, fills it under a lock that is never held while calling into the DAQ, completes the same object, and logs and raises (`_fail`) when settled values or layout disagree or a listener holds the lock too long. The stated intent describes this as the task-wide contract ("getResult() logs and raises instead of returning a different object"). `CameraTask` re-implements the lifecycle inline, using `resultObj`, `_resultComplete`, `_partialLock` and `_exposureEdges`, and handles a mismatch the other way. If the final frames do not extend the published ones, it logs a warning and returns a *new* `CameraTaskResult` (line 778). It also checks only that frames are the same objects, not that the settled frames' times are unchanged. Consumers written against the documented contract, such as AnalysisModule ("the object the final frame will carry") and TaskRunner partial handlers, get a guarantee for DAQ devices that cameras quietly break. Anyone who changes the contract (failure policy, lock timeouts, the `partialsFailed` flag) has to find and update two separate implementations, and each new device kind writes a third.
- **Importance:** 3. Same contract, two implementations, and they already differ in the one behaviour the PR singles out as "loud".
- **Action:** fix
- **Solutions:**
  - **F2.1** Make the camera follow the shared policy: on a frame mismatch, log an error and raise, as `ResultAccumulator._fail` does, instead of returning a new object.
  - **F2.2** If a second device kind needs the same lifecycle, factor out a small generic piece (allocate once, try-lock update, finish under lock or fail) that both `ResultAccumulator` and `CameraTask` use. Otherwise, log it as friction.

### F3. The camera's settleSpecs() keys do not match its result's settlement() keys

- **Where:** acq4/devices/Camera/Camera.py:818–829 (`settleSpecs`), 906–925 (`CameraTaskResult.__init__` / `_initSettlement(["frames"])`)
- **Scope:** in-diff
- **Problem:** `SettlementMixin` and `DeviceTask.settleSpecs` use "component" to mean the components of that device's result. For DAQ devices, the keys of `settleSpecs()` are the keys of `result.settlement()`. `CameraTask.settleSpecs()` merges the DAQ channel names (e.g. `exposure`) with `frames`, but `CameraTaskResult.settlement()` only holds `frames`. The DAQ channels' settlement lives on the nested `result.daqResult().settlement()`. A generic consumer that pairs specs with settlement, which is what the TaskRunner lag/"won't update" report and `Manager.Task.settleSpecs()` invite, finds camera specs naming components the camera result does not have. Each consumer then needs to know about cameras.
- **Importance:** 2. No consumer pairs them today, but the namespace is inconsistent right at the point where generic code would join them.
- **Action:** fix
- **Solutions:**
  - **F3.1** Either nest the DAQ channel specs, or have `CameraTaskResult.settlement()` report its daqResult's components next to `frames`, so the two dicts share keys.

### F4. partialResult() picks the fixed-count mode by probing the future's type, while settleSpecs() uses fixedFrameCount

- **Where:** acq4/devices/Camera/Camera.py:809–811, 820–821
- **Scope:** in-diff
- **Problem:** `partialResult()` decides whether frames can be peeked with `getattr(self._future, "peekAtResult", None)`. That bets on which future class `configure()`/`start()` happened to create. `settleSpecs()` makes the same decision from `self.fixedFrameCount`. If the fixed-count path ever returns a future that has `peekAtResult` (for instance, if it moves to `FrameAcquisitionFuture`), frames would start publishing as settled while `settleSpecs()` still reports them as never updating. The tests' fake future, which deliberately lacks `peekAtResult`, encodes the duck-typing too.
- **Importance:** 2. Easy to make explicit, and keeps one signal for one mode.
- **Action:** fix
- **Solutions:**
  - **F4.1** Branch on `self.fixedFrameCount is not None` in `partialResult()` and call `self._future.peekAtResult()` directly otherwise.

### F5. Producer and consumers share CameraTaskResult.lock, so a consumer's read silently holds back settlement

- **Where:** acq4/devices/Camera/Camera.py:933–947 (`_updatePartial` with `lock.tryLock()`), 979–1010 (`asArray`/`asMetaArray`/`frameTimes` holding the same lock)
- **Scope:** in-diff
- **Problem:** The live result is updated in place, and the producer's update is skipped whenever `result.lock` is held. That lock is the same recursive lock consumers take in `asArray()`, `asMetaArray()` and `frameTimes()`. An analysis module or dock that calls `asMetaArray()` during a partial (it concatenates every frame) causes the reader-thread update to be dropped without a trace. Every update also clears those caches, so the next consumer read rebuilds the whole array. This adds a second layer of try-lock machinery on top of `_partialLock`, and it makes how fast the producer progresses depend on how consumers read, which nobody can see from either side. DAQ results do not have this coupling, because consumers never take the accumulator's lock.
- **Importance:** 2. It degrades rather than corrupts, but it is a hidden dependency between independent consumers and the reader thread.
- **Action:** log_friction
- **Solutions:**
  - **F5.1** Give producer state its own lock, separate from the consumer-facing cache lock, or publish an immutable snapshot of the settled frames for each update so consumers never contend with the producer.
