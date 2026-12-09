# Premises review: acq4/devices/Camera/Camera.py

Base `mini-rig` 175c16bf, head `claude/partial-task-results` 8fe76c61. Line numbers are in the head version of the file.

The diff adds 196 lines to `Camera.py`. Most of them exist to serve two premises from the stated intent: "settled means final" (here, a frame is settled only once its *time* is final), and "the partial result *is* the final result" (the same `CameraTaskResult` is filled in place, then returned by `getResult()`). Both premises cost much more in the camera than they buy. A third premise, "partials are driven by DAQ chunks", is not reflected in what the camera reports about itself.

### F1. Holding frames back until their exposure pulse completes has no consumer, and duplicates `frameTimes()`'s timing rules in three places that have already drifted apart

- **Where:** acq4/devices/Camera/Camera.py:818–829 (`settleSpecs`), 831–837 (`_preciseTimingApplies`), 839–850 (`_settledFrameCount`), 865–903 (`_ExposureEdges`), against 1033–1087 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** A frame's pixel data is final when the frame arrives. Only its *time* can change later, and only in triggered mode with a buffered `exposure` channel. To make "settled means final" also cover frame times, the change adds an incremental edge detector (`_ExposureEdges`). It also re-states `frameTimes()`'s "precise timing" branch condition in `_preciseTimingApplies`, and mirrors both again in `settleSpecs`. Every one of these has to stay in step with `_computeFrameTimes` by hand, and they have already diverged:
  - `_ExposureEdges`' docstring says it "Uses CameraTaskResult.frameTimes()' edge rule", with off-edges defined as `exd < -0.5`. `frameTimes()` actually uses `exd < 0.5` (line 1048), which matches almost every sample.
  - `completePulses()` requires an off-edge after each on-edge. `frameTimes()` only needs the on-edge: line 1069 assigns `times[:len(onTimes)] = onTimes`. The off-times only feed `txLen`/`expLen`, which nothing reads.

  As a result, frames are held back about one exposure longer than the stated rule requires, and the docstring makes a claim that is false. Nothing in the tree reads camera frame times during a run:
  - The camera dock shows `frames[-1].data()` and nothing else (taskGUI.py:126–132).
  - No `AnalysisModule` overrides `newPartialFrame`.
  - `frameTimes()` is only called from `asMetaArray()` and from the final `handleResult`.

  So today the machinery protects no reader. It still delays the live image by the exposure channel's settling delay, and it shows nothing at all when that delay is infinite.
- **Importance:** 4 — about 70 lines of duplicated, already-drifted timing logic, plus its tests, buying a guarantee that no current consumer uses.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Weaken the premise. Frames settle on arrival, and `frameTimes()` / `asMetaArray()` are documented as final only once `isComplete()` is true. Delete `_ExposureEdges`, `_preciseTimingApplies` and `_settledFrameCount`, and declare `frames` as `SettleSpec(0.0, ...)` except for fixed-count tasks.
  - **F1.2** If exact mid-run frame times are wanted for a planned consumer, extract one edge-detection helper that both `_computeFrameTimes` and the settlement path call. Then the rule exists once, and the off-edge requirement either matches `frameTimes()` or is dropped.

### F2. When final frames do not extend the partial result, the camera's `getResult()` logs a warning and returns a different object, which contradicts the PR's loud-failure contract

- **Where:** acq4/devices/Camera/Camera.py:775–785, 949–952; pinned by tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** The stated intent says that if settled values or layout disagree with the final data, `getResult()` "logs and raises instead of returning a different object". `ResultAccumulator._fail` does raise. The camera instead logs a warning and builds a new `CameraTaskResult`. Every partial-result handler, dock and analysis module that was told it holds "the live object handleResult() will later receive" is then holding an orphan, and nothing raises. A test pins this as intended behaviour. The condition also looks unreachable with the real `FrameAcquisitionFuture`: `peekAtResult()` copies `self._frames`, which is only appended to, and `resolve(self._frames)` returns that same list (Camera.py ~1340–1369). So the fallback is a silent divergence from the contract, guarding a case that only a fake future can produce.
- **Importance:** 3 — an explicit contradiction of the cross-device contract, though unlikely to fire on hardware.
- **Action:** fix
- **Solutions:**
  - **F2.1** Log an error and raise `RuntimeError` when `_isPrefixOf` fails, as `ResultAccumulator._fail` does, and change the test to expect the raise.

### F3. Keeping the same object for the partial and final camera results forces locks, skipped updates and cache invalidation onto an object whose contents are replaced wholesale anyway

- **Where:** acq4/devices/Camera/Camera.py:629–632, 764–791, 793–816, 927–961, 963–977
- **Scope:** in-diff
- **Problem:** `_updatePartial` replaces `_frames` with a fresh list, swaps the `_daqResult` reference and clears every cache, so each partial is effectively a new snapshot inside an old shell. Keeping the shell costs all of the following:
  - a second lock (`_partialLock`) plus a double-checked `_resultComplete` flag;
  - non-blocking `tryLock`/`acquire(blocking=False)` paths, where an update is silently skipped whenever a reader holds `result.lock` (the "skipped, not lost" test);
  - `_clearCaches`, which throws away any `asArray`/`asMetaArray` a consumer built from the previous partial;
  - the prefix check and fallback in F2;
  - a separate `_finish` path.

  Readers that don't take the lock (`frames()`, `info()`) can see `_frames`, `_frameTimesPrecise` and `_daqResult` from different updates. For example, `info()` on the GUI thread can report `preciseTiming: False` because a concurrent `_clearCaches` reset it. Identity is required by the docstrings (`Device.handlePartialResult`, `Task.addPartialResultHandler`, `AnalysisModule.newPartialFrame`) and by tests. The only code that uses it is the camera dock, and its `(id(result), nSettled)` key would work just as well with snapshots. For `TaskResultArray`, identity buys zero-copy filling of a large buffer. For the camera it buys nothing comparable.
- **Importance:** 3 — sizeable concurrency surface to keep a property that only docstrings and tests depend on.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Let `partialResult()` return a new incomplete `CameraTaskResult(frames[:n], daqResult)` on each call, and let `getResult()` build the final one. Weaken the cross-device contract to "a partial's settled part equals the final result's", with identity guaranteed only for `TaskResultArray`. This removes `_partialLock`, `_resultComplete`, `_updatePartial`, `_isPrefixOf` and `_finish`.
  - **F3.2** If identity must stay, at least read `_frames` and the cache fields under `self.lock` in `frames()`/`info()`, so a reader sees one consistent update.

### F4. With no buffered DAQ channels, `settleSpecs()` says frames update with zero lag, but no partials are ever delivered

- **Where:** acq4/devices/Camera/Camera.py:818–829 (the `else` branch at 827–828); pinned by tests/test_camera_partial_results.py:192 (`settleSpecs() == {'frames': SettleSpec(0.0, 'camera timestamps')}` for a task with no DAQ)
- **Scope:** in-diff
- **Problem:** Partials are emitted only from DAQ reader threads (`partialResult` docstring, and the "Not verified" section of the intent). A camera task with no buffered DAQ channels never gets one. Its `settleSpecs()` still returns `frames: SettleSpec(0.0)`, which counts as `updates=True`, so TaskRunner's `partialUpdateReport` finds nothing that "will not update" and keeps the red `!` hidden. The report exists precisely to tell the user which components won't update during the run. For a camera-only task with "Update every" set, it says nothing, and the live image never appears.
- **Importance:** 3 — the user-facing report gives the wrong answer for a plausible configuration, and a test pins that answer.
- **Action:** fix
- **Solutions:**
  - **F4.1** When `self.bufferedChannels` is empty, return `frames: SettleSpec(math.inf, "no buffered DAQ channels to drive updates")`, and update the test.
