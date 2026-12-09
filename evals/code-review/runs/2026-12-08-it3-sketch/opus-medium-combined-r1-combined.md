# Review: claude/partial-task-results (8fe76c61) against mini-rig (175c16bf)

Lens: combined (correctness and code health). Scope: acq4/devices/Camera/Camera.py.

### F1. Camera getResult() quietly returns a different object when the final frames don't extend the partial

- **Where:** acq4/devices/Camera/Camera.py:775–785
- **Scope:** in-diff
- **Problem:** The stated intent says the partial result *is* the final result, and that when settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object". `ResultAccumulator._finish` does exactly that for DAQ data. When `_isPrefixOf(frames)` fails, the camera instead logs a warning, builds a new `CameraTaskResult` and returns it. Every consumer that kept the partial object (docks, analysis modules, programmatic handlers) now holds an object that never reaches `isComplete()`, and frames it already showed as settled may differ from what gets stored. This is the one silent-divergence path the design promises not to have.
- **Importance:** 4. It breaks a guarantee the PR names explicitly, and the failure is silent to consumers.
- **Action:** fix
- **Solutions:**
  - **F1.1** On a prefix mismatch, log an error and raise `RuntimeError`, as `ResultAccumulator._fail` does (still run the camera stop/restart; see F2).
  - **F1.2** If returning a fresh object is deliberate for cameras, say so in the PR and the docstring, and complete the stale partial object too (or mark it failed) so holders are not left waiting.

### F2. A raising DAQ getResult() leaves the frame future running and the camera not restarted

- **Where:** acq4/devices/Camera/Camera.py:766–790
- **Scope:** in-diff
- **Problem:** `DAQGenericTask.getResult()` is now designed to raise (layout or settled-value mismatch, or a chunk listener holding the lock for more than 2 s). It is the first statement in the `if not self._resultComplete` block, so when it raises: `_future.stop()` is never called, so an indefinite `FrameAcquisitionFuture` keeps adding frames for as long as the camera runs; the `_dev_needs_restart` / `_dev_was_running` stop-and-restart never runs, so a camera that `configure()` stopped stays stopped; and `_partialLock` handling is skipped, so a later `partialResult()` can still update the result. The block had this shape before, but the change adds new, intended ways for that first call to raise.
- **Importance:** 3. The device is left in a bad state on exactly the "loud failure" paths the PR adds.
- **Action:** fix
- **Solutions:**
  - **F2.1** Stop the future and do the camera stop/restart in a `try/finally` around the DAQ and frame collection, then re-raise.

### F3. _ExposureEdges is a second copy of frameTimes()' edge detection, and its docstring wrongly says the rules match

- **Where:** acq4/devices/Camera/Camera.py:865–903 (compare 1036–1049)
- **Scope:** in-diff
- **Problem:** Settled camera frames are only exact if `_settledFrameCount` and `_computeFrameTimes` agree on where the on-edges are. The change gets that by re-implementing the edge rule incrementally in a new class rather than sharing it. The docstring says it "Uses CameraTaskResult.frameTimes()' edge rule", including an off-edge rule of "less by more than 0.5". But frameTimes() finds off-edges with `exd < 0.5` (any sample that is not a rise), so the off-edge half already differs. The on-edge half does match today, but nothing ties the two together, so a later edit to either one quietly breaks "settled means final". Waiting for the off-edge isn't needed for exactness either: a settled frame's time in the precise branch is `onTimes[i]`, which is final once its on-edge sample is settled. Waiting for the off-edge just adds about one exposure of lag. The incremental scanning, with `_scanned`/`_last`/`bisect`, saves little: re-scanning the settled prefix of one int row every 50 ms costs microseconds to milliseconds.
- **Importance:** 3. Keeping two implementations in lockstep is what protects a core invariant, and one of the comments that describes them is wrong.
- **Action:** fix
- **Solutions:**
  - **F3.1** Extract one helper, `onEdgeIndices(ex, startsHigh)`, and use it from `_computeFrameTimes` and from `_settledFrameCount`, which runs it over `data[row, :nSettled]` and counts on-edges. Drop `_ExposureEdges` and the off-edge gate.
  - **F3.2** At least correct the docstring so it doesn't claim the off-edge rule matches frameTimes(), and add a test that runs both over the same chunked trace.

### F4. info() and frames() read partial state without the lock, so they can disagree with frameTimes()

- **Where:** acq4/devices/Camera/Camera.py:963–977, 927–931
- **Scope:** in-diff
- **Problem:** `_updatePartial` swaps `_frames` and calls `_clearCaches()`, which resets `_frameTimesPrecise` to False, under `self.lock`. `info()` and `frames()` read without the lock. During a run, `info()` can report `preciseTiming: False` for frames whose times are precise (until something calls frameTimes() again), and a caller that calls `frames()` and then `frameTimes()` can get lists of different lengths. `asMetaArray()` is safe because it holds the lock throughout. Final results are not affected.
- **Importance:** 2. It only shows up on partials, and only for callers that combine accessors.
- **Action:** fix
- **Solutions:**
  - **F4.1** Take `self.lock` in `info()` and `frames()` (it is recursive, and `_updatePartial` only uses tryLock, so the reader thread never blocks).

### F5. Fixed-count detection by duck-typing peekAtResult

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` stands in for "this is a fixed-count acquisition", which the task already knows from `self.fixedFrameCount` (and `settleSpecs()` already uses). The duck-typing is coupled to the future classes' method sets and needs a comment to explain it.
- **Importance:** 2. An easy, clearer alternative exists.
- **Action:** fix
- **Solutions:**
  - **F5.1** `arrived = self._future.peekAtResult() if self.fixedFrameCount is None else []`.
