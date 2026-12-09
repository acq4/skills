# Architecture review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

Lens: architecture (responsibilities in the right place; assume it works). Scope: acq4/devices/Camera/Camera.py only; DAQ-side files were read for context.

### F1. "Which frames have final times" is decided by a second implementation of frameTimes()' rules, kept in sync only by convention

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 839–852 (`_settledFrameCount`), 865–909 (`_ExposureEdges`) versus 1028–1075 (`_computeFrameTimes`, in particular 1041–1048, 1057–1059)
- **Scope:** in-diff
- **Problem:** The branch's central guarantee is that a frame is published as settled only when `frameTimes()` can no longer change its time. That guarantee now depends on three pieces of code agreeing with `_computeFrameTimes()`, and none of them share code with it:
  - The "does exposure timing apply" predicate is written out twice. `CameraTask._preciseTimingApplies` tests `triggerMode != Normal or triggerProtocol` and `"exposure" in bufferedChannels`. `_computeFrameTimes` tests `triggerMode == Normal and not triggerProtocol` and `daqResult.hasColumn(...)`, and also requires `len(onTimes) > 0`.
  - The on-edge detector is re-implemented incrementally in `_ExposureEdges`, with the start-high special case copied.
  - `_ExposureEdges`' docstring says it "uses `frameTimes()`' edge rule", and that is wrong for off-edges. `_computeFrameTimes` uses `exd < 0.5` for off-edges, which also matches every flat sample. `_ExposureEdges` uses `exd < -0.5`. The off-edge rule happens not to affect the per-frame times today, since `offTimes` only feeds `txLen`/`expLen`. The new "complete pulse" notion is therefore new policy rather than a mirror of existing behaviour, and nothing ties the two together.
  - Someone changing the triggering modes or edge detection in `frameTimes()` will not see that `settleSpecs()` and `_settledFrameCount()` also have to change. The failure is a settled frame whose time later moves. The author flagged this failure mode as a loud failure elsewhere in the branch, but here it is only covered by the tests.
  - The result class also still reads the task's raw command (`self._task.camCmd`) to decide this, so "timing policy" lives in two classes that reach into each other.
- **Importance:** 4 — a settled-means-final invariant that rests on keeping two copies of signal-processing rules identical, with a visible divergence and a misleading docstring already present.
- **Action:** fix
- **Solutions:**
  - **F1.1** Make one place own the rule. `CameraTaskResult` (or a small helper beside it) exposes `usesExposureTiming()` and a single `exposureEdges(ex, startsHigh)` function. `_computeFrameTimes` builds its on-edge list from the same function that `_ExposureEdges` calls incrementally. `CameraTask._preciseTimingApplies` and the `Normal`/`triggerProtocol` test in `_computeFrameTimes` both call that predicate.
  - **F1.2** If the rules must stay separate, have `_computeFrameTimes` assert (or log) that every frame it times from the exposure channel was settled according to `_ExposureEdges`, and fix the docstring so it does not claim the off-edge rules match.

### F2. Declared settlement policy and actual partial-delivery policy are computed in separate code paths and disagree for fixed-count acquisitions

- **Where:** acq4/devices/Camera/Camera.py:808–813 (`partialResult`), 818–829 (`settleSpecs`); `FrameAcquisitionFuture.peekAtResult` at ~1368 and `_frames` growth in `_monitorAcquisition`
- **Scope:** in-diff
- **Problem:** `settleSpecs()` says that for `fixedFrameCount` the frames "arrive when acquisition ends" (`delay=inf`). `partialResult()` does not consult `fixedFrameCount`. It calls `getattr(self._future, "peekAtResult", None)`, with the comment "fixed-count acquisitions deliver their frames only at the end". In production `FrameAcquisitionFuture` always has `peekAtResult()` and appends frames as they arrive, even when `frameCount` is set. Frames of a fixed-count task will therefore be published as partials whenever precise timing does not apply, contradicting the declared spec the TaskRunner `!` report is built from. The `getattr` fallback exists to serve the test fake `FakeFixedFuture`, not the real future, so production code carries a branch shaped by a test double. A comment that describes the fake as if it were the real behaviour is also unsound. The settle spec and the settle behaviour also derive from the same three inputs (fixed count, triggering, exposure channel) in two different functions, which invites further drift.
- **Importance:** 3 — the UI's promise about what updates and the code's behaviour can differ, and the cause is policy duplicated across two methods plus a duck-typing probe for a fake.
- **Action:** fix
- **Solutions:**
  - **F2.1** Compute the policy once (for example a private `_frameSettlePolicy()` returning "none / camera timestamps / exposure-gated") and have both `settleSpecs()` and `partialResult()` branch on it. Gate on `self.fixedFrameCount` explicitly instead of probing for `peekAtResult`.
  - **F2.2** Give `FrameAcquisitionFuture` a deliberate accessor for frames arrived so far (fixed-count futures can return `[]`), and make the test fake implement the same interface.

### F3. Partial/final lifecycle is split across two classes, two locks and a flag, with private methods called across the class boundary and a silent skip policy

- **Where:** acq4/devices/Camera/Camera.py:629–632 (`resultObj`, `_resultComplete`, `_partialLock`), 764–791 (`getResult`), 793–816 (`partialResult`), 933–962 (`_updatePartial`, `_isPrefixOf`, `_finish`)
- **Scope:** in-diff
- **Problem:** The "same object during and after the run" contract is implemented by `CameraTask` driving the result's state through underscore-private methods (`_updatePartial`, `_finish`, `_isPrefixOf`). It also keeps its own `_resultComplete` flag, which duplicates `result.isComplete()`. Two synchronisation mechanisms guard the same transition: `CameraTask._partialLock`, taken non-blocking, and `CameraTaskResult.lock`, taken with `tryLock` in `_updatePartial`.
  - If a consumer is inside `frameTimes()` or `asMetaArray()` when a chunk arrives, `_updatePartial` returns without doing anything, so the frames and settled count lag. The skip is silent. The DAQ side of this branch has an explicit "loud failure" policy for a listener that holds the result too long, so the camera has a different and quieter policy for the same hazard.
  - The `_isPrefixOf` fallback ("returning a new object") means the in-place contract can silently break at the final step, with a warning. This is the branch's one escape hatch from "the partial is the final".
  - Anyone changing how the result is built (for example, adding another component) has to edit both classes and understand both lock disciplines.
- **Importance:** 3 — the machinery is the type of thing the branch exists to simplify, and it is spread over two classes in a way that makes it hard to change, though it appears contained within this file.
- **Action:** fix
- **Solutions:**
  - **F3.1** Make the result own its lifecycle with public methods (`advance(frames, daqResult)`, `complete(frames, daqResult)`), and let `CameraTask` drop `_resultComplete` in favour of `result.isComplete()`.
  - **F3.2** Choose one lock. For example, `CameraTaskResult.lock` alone, with `partialResult()` bailing out via `tryLock`, so that `_partialLock` is no longer needed.
  - **F3.3** Align the "consumer held the lock" behaviour with the DAQ side (log or count the skipped update so it reaches `Task.partialResultErrors`) instead of dropping it silently.

### F4. Camera hold-back logic reaches into the DAQ result's raw layout and settlement from a callback on the DAQ reader thread

- **Where:** acq4/devices/Camera/Camera.py:839–852 (`_settledFrameCount`), 867–909 (`_ExposureEdges`)
- **Scope:** in-diff
- **Problem:** The camera derives its settled frame count by reading the DAQ result's internals: `listColumns("Channel").index("exposure")` for a row number, `asarray()` for raw rows, and `settlement().get("exposure")` for the prefix length. Frame publishing is also driven only by DAQ chunks, so a camera task with no buffered DAQ channels never publishes (documented in the PR). So the camera's progress is coupled to the DAQ accumulator's layout and cadence, which are owned by another module. A change to `TaskResultArray` row order or to how settlement is reported breaks the camera without any interface signalling it.
- **Importance:** 2 — a real coupling, but a narrow and tested one, and the DAQ result API is new and the same author controls both sides.
- **Action:** log_friction
- **Solutions:**
  - **F4.1** Add a small accessor on the DAQ result or accumulator, such as `settledRow(name)`, which returns the settled prefix of one channel as a 1-D array, and use it here in place of the layout lookups.
