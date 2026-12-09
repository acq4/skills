# Premises review: acq4/devices/Camera/Camera.py (175c16bf..8fe76c61)

Lens: premises. Line numbers are in the head version of the file. I read the full head Camera.py, `acq4/util/partial_results.py`, `acq4/devices/DAQGeneric/resultAccumulator.py`, `DAQGenericTask`, `Manager.emitPartialResults`, and the camera dock (`taskGUI.py`). I did not run anything.

### F1. Image frames are held back until their timing is final, though the only live consumer never uses timing

- **Where:** Camera.py:831–862 (`_preciseTimingApplies`, `_settledFrameCount`), 865–903 (`_ExposureEdges`), 818–829 (`settleSpecs`), 793–816 (`partialResult`)
- **Scope:** in-diff
- **Problem:** The premise is "the frames component settles only when `frameTimes()` for those frames is final". A frame's image data is final the moment it arrives. Only its time in triggered or exposure-synced mode depends on the exposure trace. Keeping the two in one component costs about 70 lines. Those lines are an incremental edge detector, a second copy of the timing-mode condition, the hold-back logic, and an exposure-derived `SettleSpec`. In triggered mode the live image also lags by however long the exposure channel takes to settle. The built-in consumer is the camera dock, and `Camera/taskGUI.py:117–137` uses only `result.frames()[-1].data()`. It never calls `frameTimes()` during the run. `frameTimes()` is consumed only at the end (`handleResult`, Imaging analysis). A future analysis module that wants frames and exact times mid-run is the only caller that needs the coupling. A weaker version would settle frames at arrival and add a separate settled component for times (for example `'frameTimes'`). Or it would document that `frameTimes()` on a partial is provisional. Either version removes most of the code above. The cost is also that triggered-mode camera partials depend entirely on an exposure channel being buffered. Without one, `settleSpecs` gives `delay=inf` and the camera never updates live.
- **Importance:** 3: a real requirement from the stated intent, but its price is high and the one shipped consumer doesn't need it.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Ask whether provisional `frameTimes()` on partials is acceptable. If so, settle frames at arrival and delete `_ExposureEdges`, `_settledFrameCount` and the exposure branch of `settleSpecs`.
  - **F1.2** Keep the contract, but add a separate `'frameTimes'` settlement component so image delivery is not gated on it.
  - **F1.3** Keep as is, and log the coupling in `docs/architecture-friction.md`.

### F2. The settled-frame rule is a second implementation of the frame-timing logic, held in step only by tests

- **Where:** Camera.py:831–862, 865–903 versus 1012–1090 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** The intent says "one incremental computation produces both the partial and the final result". The camera does not follow this. The settled count comes from `_ExposureEdges` and `_preciseTimingApplies`. The final times come from the untouched from-scratch edge scan in `_computeFrameTimes`. The two have to agree, or a "settled" frame's time changes at the end. Today they agree only by construction and by tests, and they are visibly not the same code. The `_ExposureEdges` docstring says it "uses `frameTimes()`' edge rule". That rule is `exd < -0.5` for off-edges, while `_computeFrameTimes` uses `exd < 0.5` (line 1048). `_preciseTimingApplies` re-states the Normal-mode and `triggerProtocol` condition from the `if/elif` at about line 1065. `_computeFrameTimes` also checks `onTimes > 0`, and `_preciseTimingApplies` does not. The incremental state (`_scanned`, `_last`, `_onEdges`, `_lastOff`, bisect) buys little. Re-scanning the settled prefix per partial is an int32 diff over `nSettled` samples. By my estimate (not measured) that is on the order of a millisecond or less per partial at plausible sample rates, and it runs on the reader thread. Separately, `completePulses` requires an off-edge after each on-edge. `onTimes[i]` is already final at the on-edge, and `nArrived` already caps the count, so waiting for the off-edge only delays a frame by one exposure. I could not find a reason for it in the code. The pulse tests may assume it.
- **Importance:** 3: drift risk between two edge detectors on a path whose purpose is exactness.
- **Action:** fix
- **Solutions:**
  - **F2.1** Extract one pure function, `(exposureRow, startsHigh) -> onEdge indices`, and use it in both `_computeFrameTimes` and `_settledFrameCount` (over the settled prefix). Drop the incremental state.
  - **F2.2** Make the settled count `min(nArrived, number of on-edges in the settled prefix)`, unless there is a documented reason to require the off-edge.
  - **F2.3** Derive `_preciseTimingApplies` from the same predicate that `_computeFrameTimes` branches on.

### F3. The "partial is the final object" contract has a silent escape hatch that does the opposite of the DAQ side

- **Where:** Camera.py:773–785, 949–952 (`_isPrefixOf`)
- **Scope:** in-diff
- **Problem:** The intent says that when settled values or layout disagree with the final data, `getResult()` "logs and raises instead of returning a different object". `ResultAccumulator` does this (`_fail` raises `RuntimeError`). `CameraTask.getResult` instead logs a warning and returns a brand-new `CameraTaskResult`. Anyone who already holds the partial object, such as docks and analysis modules, keeps a stale object that will never complete. Nothing flags it on `Task.partialResultErrors`. The branch is also hard to reach. `peekAtResult()` copies the same list of `Frame` objects that `_future.wait()` returns, and frames are only appended. So the code costs lock-held complexity (an O(n) identity scan per `getResult`) for a case that should not occur. When it does occur, it breaks the contract the rest of the PR advertises. Identity is the premise that justifies the in-place mutation, the `_resultComplete` flag and `tryLock` skipping. Without it the whole design degrades silently.
- **Importance:** 3: contract inconsistency on a safety net; the cost is small, but a reader of the intent will expect a raise.
- **Action:** fix
- **Solutions:**
  - **F3.1** Raise (and log) like `ResultAccumulator._fail`, so the failure is visible and the object is never replaced.
  - **F3.2** Or delete the branch and rely on frames being append-only. If kept, record the divergence in `partialResultErrors` and in the docstring.

### F4. `settleSpecs` reports live frame updates for a camera task that can never produce partials

- **Where:** Camera.py:818–829 (and the docstring at 793–798)
- **Scope:** in-diff
- **Problem:** The premise is that partials are driven only by DAQ chunks. `partialResult()` says so ("no partials unless the task records buffered DAQ channels"). But in `settleSpecs`, when the command is non-triggered, `frames` gets `SettleSpec(0.0, "camera timestamps")` whether or not any DAQ channel is buffered. A camera-only task therefore tells the TaskRunner's `!` report that frames update live with no lag, when no partial will ever arrive. That is the exact thing the report exists to warn about, and the camera case is the most likely one to hit it. `DAQGenericTask.settleSpecs` already depends on `bufferedChannels`, but the camera branch does not. The `0.0` also ignores that a frame appears only after exposure, transfer and queueing. It is an optimistic "lag" for an estimate the user will read.
- **Importance:** 3: a documented limit is advertised wrongly by the very mechanism meant to surface it.
- **Action:** fix
- **Solutions:**
  - **F4.1** When `self.bufferedChannels` is empty, return `SettleSpec(math.inf, "no buffered DAQ channels: partial results are driven by DAQ chunks")` for `frames`.
  - **F4.2** Use a cadence-based or arrival-latency-based delay instead of a literal 0.0.

### F5. The never-block-the-reader premise produces silent skips and an asymmetric, untimed finish lock

- **Where:** Camera.py:801 (`acquire(blocking=False)`), 935 (`tryLock`), 773–785 (`getResult` blocking acquire)
- **Scope:** in-diff
- **Problem:** The reader thread must never wait on the camera or on a GUI consumer, which is a sound premise. It is met with three locks (`_partialLock`, `result.lock`, the task `lock`). A busy lock gives a silent no-update, or `partialResult()` returns whatever `self.resultObj` was (which can be `None`). The finishing side has no matching bound. `getResult()` takes `_partialLock` and then `result.lock` with no timeout. `ResultAccumulator` uses a 2 s timeout and a loud failure. `result.lock` is a public attribute, and `frameTimes()` now holds it for the whole computation, including a Python loop over all frames. A consumer that holds it (a dock calling `frameTimes()` on the GUI thread, or a handler that wraps its work in `with result.lock`) can therefore stall task completion without any signal. Skipped partial updates are harmless because the next one catches up. The unbounded finish is what costs something.
- **Importance:** 2: unlikely in practice, and the fix is small.
- **Action:** fix
- **Solutions:**
  - **F5.1** Acquire `result.lock` in `_finish` with a timeout and fail loudly, as the DAQ accumulator does.
  - **F5.2** Document that consumers must not hold `result.lock` across slow work.

### F6. Redundant result metadata and state flags

- **Where:** Camera.py:630, 766, 799, 804 (`_resultComplete`); 967–977 (`info()` / `validFrames`)
- **Scope:** in-diff
- **Problem:** `_resultComplete` duplicates what `self.resultObj.isComplete()` already says, so there are two sources of truth to keep consistent. `validFrames` is always `len(frames())`, and `settlement()['frames']` equals it by construction, since the result holds only settled frames. It is also missing from `info()` when there are no frames, because `info()` returns `{}` early. The intent says "every result records … `validFrames`". For the empty case this is false, and a consumer cannot tell "zero valid frames" from "no metadata". The `getattr(self._future, "peekAtResult", None)` duck-typing at line 810 detects fixed-count futures a second way. `settleSpecs` uses `fixedFrameCount` for the same fact.
- **Importance:** 2: small inconsistencies with the stated contract.
- **Action:** fix
- **Solutions:**
  - **F6.1** Replace `_resultComplete` with `self.resultObj is not None and self.resultObj.isComplete()`.
  - **F6.2** Always include `validFrames` (including 0) in `info()`, or drop it and point to `settlement()['frames']`.
  - **F6.3** Branch on `self.fixedFrameCount is not None` in `partialResult` instead of `getattr`.
