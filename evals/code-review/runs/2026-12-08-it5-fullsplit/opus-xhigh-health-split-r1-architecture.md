# Architecture review: acq4/devices/Camera/Camera.py

- Change: `mini-rig` 175c16bf4865ef90eb7ad8f97aedd5739e20091d .. `claude/partial-task-results` 8fe76c61063b6a874f7cd31ecf585bdf91723002
- Scope: `acq4/devices/Camera/Camera.py` only. I read its callers and callees (`Manager.Task` partial emission, `DAQGenericTask`/`ResultAccumulator`, `partial_results.py`, the camera task GUI, `FrameAcquisitionFuture`, the camera tests) for context.
- Lens: architecture

### F1. The rule for which frames are settled is a hand-kept copy of `frameTimes()`'s timing rules, kept in a different class

- **Where:** acq4/devices/Camera/Camera.py:831–850, 865–903, 954–961, 1036–1063; acq4/devices/Camera/tests/test_camera_partial_results.py:31–43, 259–277
- **Scope:** in-diff
- **Problem:** Two classes now hold rules that have to agree. `CameraTaskResult._computeFrameTimes()` decides how each frame's time is computed. `CameraTask._preciseTimingApplies()`, `_settledFrameCount()` and the new `_ExposureEdges` decide when those times are final. The second set restates the first by hand:
  - the trigger-mode condition (`triggerMode != "Normal"` or `triggerProtocol`);
  - the int32-diff `> 0.5` rising-edge rule with its `+1` offset;
  - the `triggerProtocol` rule that counts sample 0 as an edge.

  The tests' `completePulses()` is a third copy. The two sets already disagree in one documented place. `_ExposureEdges`'s docstring says it "Uses CameraTaskResult.frameTimes()' edge rule", with an off-edge meaning a drop of more than 0.5 (`exd < -0.5`). But `frameTimes()` finds off-edges with `exd < 0.5` (line 1048). `frameTimes()` also has no notion of a "complete pulse": a frame's time depends only on its on-edge. So the settle rule is a separate model, not one derived from the timing code.

  This makes the next change to camera timing harder. Two changes are likely:
  - filling in the Normal-mode placeholder at lines 1057–1063 ("Can we make a good guess about frame times…");
  - fixing the off-edge threshold.

  Whoever makes either one has to know that a second implementation in `CameraTask` must change with it. If they miss it, frames get published as settled with times that later change, and nothing catches it. `_finish()` checks only that the frames are the same objects, not that their published times still hold. The only cross-check is one test with a synthetic trace in PRECISE mode. That breaks the PR's "settled means final" promise for cameras without anyone noticing.
- **Importance:** 3 — the camera's settled-means-final promise depends on two rule sets staying in step by hand, and a later timing change would let them drift without warning.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the settled-frame count onto `CameraTaskResult`, next to `_computeFrameTimes()`, and take `frameTimes()`'s on-edges from the same incremental `_ExposureEdges`. Then one edge rule decides both when a time is final and what the time is. The `exd < 0.5` off-edges only feed the unused `txLen`/`expLen`, so output stays identical.
  - **F1.2** As a minimum guard, have `_finish()` compare the times of the already-settled frames with the final times, and log and raise if they differ. This matches how `ResultAccumulator` checks settled values.
  - **F1.3** Correct `_ExposureEdges`'s docstring so it no longer claims to share `frameTimes()`'s off-edge rule.

### F2. The camera breaks the "partial result is the final result" promise differently from DAQ devices: it returns a new object instead of raising

- **Where:** acq4/devices/Camera/Camera.py:775–785, 949–952, 1323–1331, 1368–1369; acq4/devices/DAQGeneric/resultAccumulator.py:173–175, 190–207; acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** Each device enforces the same-object promise itself, and the camera's policy differs from the one the PR states. `ResultAccumulator` logs an error and raises when the final data does not extend what it published. `CameraTask.getResult()` instead logs a warning ("returning a new object") and swaps in a fresh `CameraTaskResult`. The stated intent says getResult() "logs and raises instead of returning a different object".

  Any consumer that kept the partial object is left holding one whose `isComplete()` stays False forever. `Device.partialResult` documents that object as the one "getResult() will return", and `addPartialResultHandler` gives it to programmatic handlers. Device authors can now pick their own failure policy, so consumers cannot rely on the promise across devices.

  The branch cannot be reached with the real future. `FrameAcquisitionFuture` only appends to one list and resolves with that same list, `peekAtResult()` copies it, and the fixed-count path publishes no frames. Only the test that mutates a fake's `_frames` reaches it, and that test locks the off-contract behaviour in.
- **Importance:** 3 — the cross-device promise has two policies, and the camera's is the one the PR says no device uses.
- **Action:** fix
- **Solutions:**
  - **F2.1** On a mismatch, log an error and raise `RuntimeError` as `ResultAccumulator._fail()` does, and change the test to expect the raise.
  - **F2.2** Or drop the branch, since `FrameAcquisitionFuture`'s list only grows, and keep an assertion.

### F3. `CameraTaskResult.lock` now guards both readers' caches and the producer's updates, so readers hold back settlement

- **Where:** acq4/devices/Camera/Camera.py:914, 927–947, 979–1010
- **Scope:** in-diff
- **Problem:** The lock used to guard only the lazy, cached whole-record views (`asArray`, `asMetaArray`, `frameTimes`) of a result that never changed after creation. It now also keeps the producer out. `_updatePartial()` uses `tryLock()` and skips the update when a reader holds the lock (`test_reader_does_not_wait_for_a_busy_result` locks this in). Every update that adds frames also clears all the caches.

  `AnalysisModule.newPartialFrame` invites reading a partial. A consumer that calls `asArray()`/`asMetaArray()` on each partial therefore stalls settlement while it reads. It also rebuilds every frame on each call, because the cache it just built is thrown away at the next update.

  Anyone who adds a cached view must remember to clear it in `_clearCaches()`, and must accept that reading it can hold back the producer. The DAQ side avoids this coupling, because its consumers never take `ResultAccumulator._lock`.
- **Importance:** 2 — the extra locking ties how fast consumers read to how fast the producer can update. No current consumer is hurt, since the dock reads only `frames()`.
- **Action:** ignore
- **Solutions:**
  - **F3.1** Have the producer swap in an immutable snapshot (frames tuple, daqResult) without the lock. Key the caches on frame count so they grow instead of being thrown away, and use the lock only to build the caches.

### F4. `partialResult()` checks for a `peekAtResult` method on the future instead of using the task's own `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:809–811, 821–822, 711–712, 730–731; acq4/devices/MockCamera/mock_camera.py:602–603
- **Scope:** in-diff
- **Problem:** `CameraTask` creates one of two future types, chosen by `fixedFrameCount` in `configure()`/`start()`, and `settleSpecs()` branches on `fixedFrameCount` too. `partialResult()` instead does `getattr(self._future, "peekAtResult", None)`, so "fixed-count frames arrive only at the end" is written down twice in two forms. If the fixed-count path ever gets a future with `peekAtResult` (a natural refactor), partials will start publishing frames while `settleSpecs()` still reports them as never updating. `MockCameraTask` already branches on `fixedFrameCount` before calling `peekAtResult()`.
- **Importance:** 2 — one fact encoded two ways, and the fix is easy.
- **Action:** fix
- **Solutions:**
  - **F4.1** Use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`.

### F5. The camera's `settleSpecs()` keys do not match its result's `settlement()` keys

- **Where:** acq4/devices/Camera/Camera.py:818–829, 922; acq4/util/partial_results.py:36; acq4/devices/Camera/taskGUI.py:117–124
- **Scope:** in-diff
- **Problem:** `settleSpecs()` returns the DAQ channel components (`exposure`, …) plus `frames`. `CameraTaskResult.settlement()` has only `frames`; the channels' counts live on the nested `daqResult()`. For every other device, the components in `settleSpecs()` appear in the result's `settlement()`. `SettlementMixin` also documents a camera's components as just `'frames'`.

  So a generic consumer cannot pair a spec with a settled count. An analysis module reading the camera's exposure channel has to know the camera-specific nesting, as the camera dock does.
- **Importance:** 2 — a mismatch no current consumer hits, but it stops consumers treating devices uniformly; easy to fix.
- **Action:** fix
- **Solutions:**
  - **F5.1** Override `CameraTaskResult.settlement()` to merge `self._daqResult.settlement()` (when there is one) with its own `frames` count, and update the `SettlementMixin` docstring.

### F6. The new per-run camera state is never reset, though the DAQ half of the same task now resets in `configure()`

- **Where:** acq4/devices/Camera/Camera.py:629–632, 646–717; acq4/devices/DAQGeneric/DAQGeneric.py:297
- **Scope:** in-diff
- **Problem:** `DAQGenericTask.configure()` now calls `self._resultAcc.reset()` for each run, but `CameraTask` never clears `resultObj`, `_resultComplete` or `_exposureEdges`. If a camera task is re-executed (some tasks are, e.g. TestPulse's), the two halves of one task object diverge. This only extends the existing behaviour, where `resultObj` was never cleared either, and no caller re-executes a camera task today.
- **Importance:** 1 — the inconsistency predates this change in substance, and nothing in the codebase reaches it.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Clear `resultObj`, `_resultComplete` and `_exposureEdges` at the top of `CameraTask.configure()`, matching `DAQGenericTask`.
