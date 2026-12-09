# Simplicity review: acq4/devices/Camera/Camera.py

Range: `mini-rig` 175c16bf4865 .. `claude/partial-task-results` 8fe76c61063b (merge-base = base). Lens: simplicity. Path in scope: `acq4/devices/Camera/Camera.py`. Line numbers are at head.

### F1. getResult() keeps a fallback for a case that cannot happen, and `_resultComplete` is a second copy of `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:629–632, 764–791 (775–785), 799–805, 913–925, 949–952
- **Scope:** in-diff
- **Problem:** `getResult()` has two ways to finish. It completes the partial object with `_finish()`. If `_isPrefixOf()` fails, it logs a warning and builds a different object instead. That check cannot fail in production:
  - `FrameAcquisitionFuture.peekAtResult()` returns `self._frames[:]`.
  - `_frames` is only ever appended to.
  - `wait()` resolves with that same list, both from the monitor thread and from `_resolveOnStop`.
  - The fixed-count path publishes `[]`.
  - `Camera.acquireFrames` is the only producer of these futures.

  The only test that reaches the branch rewrites `future._frames` by hand (tests/test_camera_partial_results.py:310). The branch also contradicts the PR's own rule that `getResult()` "logs and raises instead of returning a different object", which `ResultAccumulator._fail` implements on the DAQ side. Here it returns a new object, so a consumer that kept the partial is left holding one that never completes.

  The supporting state adds more for a reader to track:
  - `_resultComplete` is always equal to `self.resultObj is not None and self.resultObj.isComplete()`. It is written under `_partialLock` and read outside it at 766, 799 and 804.
  - `CameraTaskResult(..., complete=True)` exists so that getResult's no-partial path can build an already-complete object. Partials build an incomplete one.
- **Importance:** 3 — dead defensive branch with its own test, plus a duplicated flag. It also disagrees with the failure policy stated for the whole feature.
- **Action:** fix
- **Solutions:**
  - **F1.1** Use a single finishing path and drop `_isPrefixOf`, the warning and the hand-rigged test:
    ```python
    frames = self._future.wait(timeout=1)
    with self._partialLock:
        if self.resultObj is None:
            self.resultObj = CameraTaskResult(self, [], daqResult, complete=False)
        self.resultObj._finish(frames, daqResult)
    ```
  - **F1.2** Replace `_resultComplete` with a check of `self.resultObj is not None and self.resultObj.isComplete()`. A small helper or property works. The result already records this state.
  - **F1.3** After F1.1, `complete=` only serves tests that construct a `CameraTaskResult` directly (`test_directly_constructed_result_is_complete`, test_camera_task_gui.py:119). Consider making the constructor always start unsettled, so those tests call `_finish()`.
  - **F1.4** If a guard is still wanted, raise the way `ResultAccumulator._fail` does instead of returning a different object.

### F2. `_ExposureEdges` is a 40-line incremental scanner that recomputing would replace, and it waits for off-edges that frame times never use

- **Where:** acq4/devices/Camera/Camera.py:3, 632, 839–850, 865–903; compare frameTimes at 1036–1055
- **Scope:** in-diff
- **Problem:** The class exists to avoid rescanning settled exposure samples. To do that it keeps:
  - a scan position and the last sample value;
  - a list of on-edge indices and the latest off-edge index;
  - a first-chunk special case with base-offset juggling;
  - a `bisect` lookup;
  - a lazily created instance on the task, holding a cached row index.

  Recomputing from the settled prefix on each partial is what the test file's own oracle, `completePulses()` (tests/test_camera_partial_results.py:31), does in about 10 lines. It is cheap. I measured `np.diff` plus a count at 0.78 ms over 1M samples (10 s at 100 kHz) and 0.12 ms over 200k samples, against a 50 ms update cadence. The incremental property is pinned by `test_edge_detection_never_rescans_settled_samples`. That test writes garbage into settled samples, a state `ResultAccumulator` guarantees never to produce.

  Separately, the off-edge half is not needed for the stated goal:
  - `frameTimes()` takes frame times only from on-edges: `times[:len(onTimes)] = onTimes[:len(times)]`.
  - Its off-edges feed only `txLen` and `expLen`, which are computed and never used.
  - Its off-edge rule is `exd < 0.5`. The `_ExposureEdges` docstring says it shares frameTimes' rule but uses `< -0.5`.

  So a frame's time is final once its on-edge has settled. Waiting for the falling edge adds one exposure of lag, plus the `_lastOff`/`bisect` state. I checked this against the PR's fakes. I monkeypatched `completePulses` to return `len(self._onEdges)` and ran the PRECISE and triggerProtocol modes, with and without extra frames. Across 1124 partial snapshots at 7-sample steps, every partial `frameTimes()` equalled the final one.
- **Importance:** 3 — two copies of one edge rule, kept in step by hand. A from-scratch version already exists as the test oracle.
- **Action:** fix
- **Solutions:**
  - **F2.1** Replace `_ExposureEdges` and `_exposureEdges` with a computation from the settled prefix. This also removes `import bisect` and the rescan test:
    ```python
    nSettled = daqResult.settlement().get("exposure", 0)
    ex = daqResult["Channel":"exposure"].view(np.ndarray)[:nSettled].astype(np.int32)
    nOn = np.count_nonzero(np.diff(ex) > 0.5)
    if nSettled and self.camCmd.get("triggerProtocol", False) and ex[0] > 0.5:
        nOn += 1
    return min(nArrived, nOn)
    ```
  - **F2.2** F2.1 counts on-edges only. The falling-edge rule is pinned on purpose by `test_pulse_straddling_chunk_boundary_settles_on_its_falling_edge`, so confirm with the author that nothing besides `frameTimes()` needs it. If the rule must stay, recompute complete pulses the same from-scratch way.
  - **F2.3** Optionally have `frameTimes()` and `_settledFrameCount()` share one on-edge helper. "Same rule as frameTimes" would then hold by construction instead of by docstring.

### F3. Fixed-count acquisition is detected by probing the future with `getattr` instead of using `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:809–811; compare 711, 730, 821 and acq4/devices/MockCamera/mock_camera.py:601–602
- **Scope:** in-diff
- **Problem:** `partialResult()` asks whether the future has a `peekAtResult` attribute, and a comment explains that this means "fixed-count". Everywhere else the distinction is made explicitly with `self.fixedFrameCount is not None`: in `configure()`, `start()`, `settleSpecs()` (three lines further down), and in `MockCameraTask`, which makes this same choice before calling `peekAtResult()`. To follow this one place, a reader has to know which future types define the method. If one gains or loses it, behaviour changes silently.
- **Importance:** 2 — small, with an obvious one-line fix.
- **Action:** fix
- **Solutions:**
  - **F3.1** `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`, and drop the comment. The fixed-count test already sets `minFrames`.

### F4. `validFrames` stores `len(frames)` again in every camera result and file

- **Where:** acq4/devices/Camera/Camera.py:967–977
- **Scope:** in-diff
- **Problem:** `info()` adds `validFrames = len(self._frames)`, which is always the length of the first axis of `asMetaArray()`, for partial and final results alike. `storeResult()` writes it into stored data twice: in the MetaArray info and as file info. That makes it a permanent format field that carries nothing the array does not. Nothing in the repo reads it apart from the tests. The stated reason, room for a future early stop, does not apply to cameras. A camera record cut short simply has fewer frames, and unlike a DAQ row there is no preallocated tail for a count to describe.
- **Importance:** 2 — easy to drop now, and harder to drop once it is in saved data.
- **Action:** ask_human
- **Solutions:**
  - **F4.1** Drop `validFrames` from `info()` and its four test assertions. Keep `validSamples` for the DAQ, where it may describe a preallocated tail.

### F5. The exposure-timing hold-back serves a guarantee that no in-repo consumer of camera partials reads

- **Where:** acq4/devices/Camera/Camera.py:818–850, 865–903
- **Scope:** in-diff
- **Problem:** Frames are held back until the exposure data that times them has settled. This exists so that a partial's `frameTimes()` and `asMetaArray()` time axis equal the final ones. Frame data, though, is final on arrival, and the only in-repo readers of camera partials don't look at times:
  - The camera dock reads only `frames()[-1].data()`.
  - `AnalysisModule.newPartialFrame` is a no-op by default.

  The alternative is to settle frames on arrival and document that a partial's `frameTimes()` gives camera timestamps until the result is complete. That would delete the precise branch of `settleSpecs()`, `_preciseTimingApplies()`, `_settledFrameCount()` and `_ExposureEdges` (about 75 lines), plus their tests, and the live image would no longer wait for DAQ settling. The cost is an exception to the PR's uniform rule that settled values are final, which is why this is a question rather than a recommendation.
- **Importance:** 2 — worth doing only if the author agrees that mid-run frame times need not be final.
- **Action:** ask_human
- **Solutions:**
  - **F5.1** Settle `'frames'` on arrival, with `SettleSpec(0.0, ...)`, and document partial frame times as provisional.
  - **F5.2** Keep the guarantee and apply F2 to make it cheaper to carry.
