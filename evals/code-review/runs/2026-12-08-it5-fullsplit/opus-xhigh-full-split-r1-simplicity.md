# Simplicity review: acq4/devices/Camera/Camera.py

Range: mini-rig 175c16bf4865ef90eb7ad8f97aedd5739e20091d .. claude/partial-task-results 8fe76c61063b6a874f7cd31ecf585bdf91723002. Paths in scope: acq4/devices/Camera/Camera.py. Lens: simplicity. Line numbers are at head.

### F1. getResult() falls back to a new object for a state the frame future cannot produce

- **Where:** acq4/devices/Camera/Camera.py:774–785, 949–952 (`_isPrefixOf`); compare Camera.py:1304, 1328, 1351, 1368–1369 (FrameAcquisitionFuture) and acq4/devices/DAQGeneric/resultAccumulator.py:173–175, 200–207
- **Scope:** in-diff
- **Problem:** Before it completes the partial object, getResult() checks that the partial frames are an identity-prefix of the final frames. If they are not, it logs a warning and builds and returns a different `CameraTaskResult`. The partial frames are always a prefix, though. `arrived[:n]` is a prefix of `peekAtResult()`, which copies `FrameAcquisitionFuture._frames`. That list is created once (1304), only ever appended to (1328, 1351), and is the very list `wait()` resolves with (1331, 1362, 1365). The fixed-count future never yields partial frames, so it is trivially a prefix too. The fallback therefore guards against a future that misbehaves, and only the test fake can produce one (test_camera_partial_results.py:310, which replaces `future._frames`). If it ever did fire, it would break the PR's own contract: the stated intent says getResult() "logs and raises instead of returning a different object", and the DAQ path does exactly that (`ResultAccumulator._fail`). It costs an O(n) scan on every completion, one method, a warning path, and the only remaining reason getResult() constructs a complete `CameraTaskResult` directly (see F2).
- **Importance:** 3 — a whole branch defends an impossible state, and the behaviour it chooses contradicts the PR's "loud failures" rule.
- **Action:** fix
- **Solutions:**
  - **F1.1** Delete `_isPrefixOf` and the fallback so getResult() always calls `result._finish(frames, daqResult)` on the partial object. Drop or rewrite test_final_frames_that_do_not_extend_the_partial_give_a_new_object.
  - **F1.2** If a guard is wanted, make it one line that logs and raises, as `ResultAccumulator._fail` does, rather than returning a second object.

### F2. Two lock layers and a duplicated completion flag guard one object

- **Where:** acq4/devices/Camera/Camera.py:629–631, 766, 775–785, 799–816, 913, 922–925, 933–947, 954–961
- **Scope:** in-diff
- **Problem:** Partial-result state is guarded twice. `CameraTask` adds `_partialLock`, acquired non-blocking in partialResult() and blocking in getResult(). It also adds `_resultComplete`, checked before and again after that acquire. Inside the lock, `CameraTaskResult` takes its own `lock` (tryLock in `_updatePartial`, blocking in `_finish`), and it also tracks completion through `SettlementMixin.isComplete()`. Only one producer exists. `Manager.Task.emitPartialResults` already serializes every `partialResult()` call (Manager.py:1025, 1394; "never concurrently", 1347). `Manager.Task.stop` stops every device task, and so joins the DAQ readers, before it calls any getResult(). `_partialLock` therefore exists only to settle a race between partialResult() and getResult() over who creates `resultObj`, and that race exists only because the result is created lazily in two places. The cost is a double-checked flag, a lazy-create branch in each method, the `complete=` constructor flag (needed so getResult() can build an already-complete object), and a second answer to "is it complete?" (`_resultComplete` versus `resultObj.isComplete()`) that has to be kept in step by hand.
- **Importance:** 3 — the synchronisation is harder to reason about than the problem needs, and it duplicates state the result object already holds.
- **Action:** fix
- **Solutions:**
  - **F2.1** Create the `CameraTaskResult` once, incomplete, in `__init__`/configure(). Derive completion from `self.resultObj.isComplete()` and drop `_resultComplete`. Have `_updatePartial` return early if the result is complete (checked under its lock) or the lock is busy. getResult() then always calls `_finish`. That removes `_partialLock`, the double check, both lazy-creation branches, and, together with F1.1, the only in-package use of `complete=True`. Keep that parameter only if direct construction outside acq4 must stay complete (test_camera_partial_results.py:330 asserts that it does).
  - **F2.2** Minimal version: keep the lazy creation but replace `_resultComplete` with `self.resultObj is not None and self.resultObj.isComplete()`.

### F3. Fixed-count mode is detected by duck-typing the future, though the task already knows it

- **Where:** acq4/devices/Camera/Camera.py:809–811; compare 719–721, 730–731, 821–822
- **Scope:** in-diff
- **Problem:** partialResult() probes `getattr(self._future, "peekAtResult", None)` to find out whether this is a fixed-count acquisition, i.e. the `asynch(driverSupportedFixedFrameAcquisition)` task, which has no `peekAtResult`. The task already holds that fact as `self.fixedFrameCount`, and settleSpecs() branches on it for the same decision (821–822). Inferring it from the shape of the future adds a second way to make the decision, which can drift: a fixed-count future that grows a `peekAtResult` would start publishing frames that settleSpecs() says never settle. A comment is also needed to explain the probe.
- **Importance:** 2 — easy, obvious fix that removes an indirect check and its comment.
- **Action:** fix
- **Solutions:**
  - **F3.1** `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`, and drop the comment.

### F4. `_ExposureEdges` stores the boundary sample instead of reading it back from data that never changes

- **Where:** acq4/devices/Camera/Camera.py:873–899; contract at acq4/devices/DAQGeneric/resultAccumulator.py:35–36, 161
- **Scope:** in-diff
- **Problem:** The incremental scan keeps `_last`, the int32 value of the previous chunk's final sample. It uses that to branch between a first-chunk path (`ex[1:] - ex[:-1]`, `base = scanned + 1`) and a later-chunk path (`np.concatenate([[last], ex])`, `base = scanned`). Settled DAQ samples are never rewritten (ResultAccumulator docstring), so the value is always available at `data[row, _scanned - 1]`. Starting each slice one sample early, at `max(_scanned - 1, 0)`, needs a single `np.diff` and one base offset, and the `startsHigh` check runs only when `_scanned == 0`. Incremental scanning itself is justified. Measured here, a full-prefix recompute (astype + diff + flatnonzero) costs 0.4 ms at 100 k samples, 3.4 ms at 1 M and 15 ms at 6 M, per partial, on the DAQ reader thread, so a stateless recompute would be too slow for long, high-rate records. Only the stored copy of data that can be derived is unneeded. test_edge_detection_never_rescans_settled_samples (test_camera_partial_results.py:105) writes garbage into settled samples, so it pins down this stored state rather than the settled-data contract.
- **Importance:** 2 — removes one state field, a branch and a concatenate, with no change in behaviour.
- **Action:** fix
- **Solutions:**
  - **F4.1** Drop `_last`. Scan `data[row, max(_scanned - 1, 0):nSettled]` with one `np.diff`, offset by `start + 1`, and add the `startsHigh` on-edge only when `_scanned == 0`. Relax the "never rescans" test to rely on the never-rewritten contract.
  - **F4.2** For short records only, a stateless helper over the settled prefix, shareable with `_computeFrameTimes`, would remove the class. That trades O(record) work per partial for simplicity (see the timings above), so it is not recommended as the default.

### F5. Frames wait for their pulse's falling edge, which frameTimes() never uses

- **Where:** acq4/devices/Camera/Camera.py:879, 894–897, 901–903 (`_lastOff`, off-edge detection, `bisect`), 850; compare 1041–1046, 1065–1071 (frame times come only from on-edges), 1048–1055 (off-times feed only `txLen`/`expLen`, which are never used)
- **Scope:** in-diff
- **Problem:** A frame counts as settled only once an on-edge is followed by a settled off-edge (`bisect_left(onEdges, lastOff)`). In precise mode, `_computeFrameTimes` sets `times[:len(onTimes)] = onTimes`, so frame *i*'s final time is known as soon as on-edge *i* has settled. Off-times feed only `txLen` and `expLen`, which are computed and never read. The `_ExposureEdges` docstring says it follows frameTimes()' off-edge rule ("less by more than 0.5"), but frameTimes() actually uses `exd < 0.5` (1048), so the "same rule" claim is not true either. Unless the falling-edge wait has a reason the code does not show, it holds frames back about one exposure longer than necessary. It also costs `_lastOff`, off-edge scanning, the `bisect` import, and test_pulse_straddling_chunk_boundary_settles_on_its_falling_edge.
- **Importance:** 2 — removing it simplifies the detector to a scanned-count plus an on-edge count, but it changes when frames settle, so the intent needs confirming.
- **Action:** ask_human
- **Solutions:**
  - **F5.1** If no hardware reason requires the falling edge, count settled on-edges only (`settled = min(nArrived, nOnEdges)`). Combined with F4.1, `_ExposureEdges` reduces to two integers and a few lines, and the docstring's claim about frameTimes() goes away.
  - **F5.2** If the falling edge is required (for example, for a camera that latches its timestamp at readout), say why in one line in `_ExposureEdges` and drop the inaccurate "frameTimes() rule" wording.

### F6. `_settledFrameCount` re-checks facts that `_preciseTimingApplies()` already guarantees

- **Where:** acq4/devices/Camera/Camera.py:843, 849
- **Scope:** in-diff
- **Problem:** Once `_preciseTimingApplies()` has confirmed that `'exposure'` is in `bufferedChannels`, a non-None DAQ partial result always has an `exposure` column and an `exposure` settlement key. ResultAccumulator allocates one column per buffered channel and `_initSettlement`s every column name, or else returns None. So `daqResult.hasColumn("Channel", "exposure")` and the `.get("exposure", 0)` default can never matter. The `daqResult is None` check is still needed.
- **Importance:** 1 — harmless defensive checks; fine to notice.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Reduce the guard to `if daqResult is None: return 0` and index `settlement()["exposure"]` directly.
