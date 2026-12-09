# Architecture review: acq4/devices/Camera/Camera.py (175c16bf..8fe76c61)

### F1. Exposure-edge detection is implemented twice, and the copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:_ExposureEdges (class, ~866-905); CameraTaskResult._computeFrameTimes (~1033-1070)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements the on/off-edge rule that `_computeFrameTimes` uses to assign frame times, so the settle gate (how many frames have final times) is a different piece of code from the thing it is meant to predict. The two differ: `_computeFrameTimes` finds off-edges with `exd < 0.5` (which also matches zero-difference samples), while `_ExposureEdges` uses `exd < -0.5` and its docstring claims to follow frameTimes' rule. Any future change to the timing rule must be made in both places, and nothing ties them together except a docstring. A mismatch means frames are declared settled whose times later change, or settled too late.
- **Importance:** 4 — a duplicated rule that already diverges guards the "settled means final" guarantee
- **Action:** fix
- **Solutions:**
  - **F1.1** Extract one edge-detection helper (on/off sample indices from an exposure row, with the `startsHigh` option) used by both `_computeFrameTimes` and `_ExposureEdges`, so the rule lives once.
  - **F1.2** Keep both, but add a test that runs both over the same exposure traces, chunked at several boundaries, and asserts that settled frame times equal the final ones.

### F2. Trigger-mode / "precise timing" condition is duplicated across the task and the result

- **Where:** acq4/devices/Camera/Camera.py:CameraTask._preciseTimingApplies (~820), CameraTaskResult._computeFrameTimes (~1057-1059, 1045)
- **Scope:** in-diff
- **Problem:** The condition for when exposure data drives frame times (`triggerMode != "Normal"` or `triggerProtocol`) is stated in the task and again, in negated form, in the result. `settleSpecs()` and `_settledFrameCount()` depend on the task's copy while the actual times come from the result's copy. A change to one silently breaks settlement. The task also reaches into the result's behaviour by describing it in a docstring ("True if CameraTaskResult.frameTimes() will take frame times from...").
- **Importance:** 3 — small today, but it is the same hazard as F1
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` call a single predicate (on the result, or a function both share) instead of repeating the inline condition.

### F3. Settlement logic for frames lives in the camera task and reads DAQ-result internals

- **Where:** acq4/devices/Camera/Camera.py:CameraTask.partialResult / _settledFrameCount / settleSpecs (~793-850)
- **Scope:** in-diff
- **Problem:** The camera task decides frame settlement by reaching into the DAQ result: `daqResult.settlement().get("exposure", 0)`, `listColumns("Channel")`, the row layout of `asarray()`, and `self.bufferedChannels`. It also keeps `_exposureEdges` state on the task rather than on the result whose frames it governs. Frame-time policy therefore sits in three places: task (settle gate), edge helper, and result (final times). Anyone changing the DAQ result layout or the exposure channel must also know about the camera task.
- **Importance:** 3 — moderate coupling, tolerable with F1/F2 fixed
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Move the exposure-edge state and the "how many frames are settled" decision onto `CameraTaskResult`, which already owns frame-time computation, and have the task only feed it the DAQ result.

### F4. Partial publication uses two locks plus a skip-on-contention try-lock, and optional-method probing

- **Where:** acq4/devices/Camera/Camera.py:CameraTask.partialResult (~797-820), CameraTaskResult._updatePartial (~930), CameraTask.getResult (~765-785)
- **Scope:** in-diff
- **Problem:** The task adds `_partialLock` (non-blocking acquire, returns stale object on contention) and the result's recursive `lock` is now try-locked in `_updatePartial`, which silently drops an update if a reader holds the lock. Synchronisation machinery now spans two objects with different contention policies, and `getResult` takes `_partialLock` around work that includes `_finish` (which takes the result lock), establishing a lock order that is not documented. Separately, `getattr(self._future, "peekAtResult", None)` probes the future for an optional method instead of the future types sharing an interface; the fixed-count case is encoded as a duck-typing check in addition to the `fixedFrameCount` check in `settleSpecs`.
- **Importance:** 3 — works by convention; hard to reason about when changing either object
- **Action:** log_friction
- **Solutions:**
  - **F4.1** Give the future types a common method (returning `[]` for fixed-count acquisitions) and branch on that, not on `getattr`.
  - **F4.2** Document the lock order (`_partialLock` then result `lock`) where the locks are declared, or fold settlement updates behind one lock.

### F5. `frames()`/`info()` now present different content depending on completion, via mutation of a shared object

- **Where:** acq4/devices/Camera/Camera.py:CameraTaskResult (~905-1000)
- **Scope:** in-diff
- **Problem:** The result is a single mutable object whose `_frames`, `_daqResult` and caches are swapped in place while consumers (docks, analysis modules) hold it. `info()` reads `self._frames` without the lock, whereas `asArray`/`frameTimes` take it, so consumers of the same object see different consistency guarantees depending on the method. Every accessor added in future must remember whether to lock and clear caches.
- **Importance:** 2 — consequence of the chosen "partial is the final object" design; inconsistency is minor
- **Action:** ignore
- **Solutions:**
  - **F5.1** Snapshot frames/daqResult under the lock in each accessor, as `info()` already does for frames only.
