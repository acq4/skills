# Premises review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

Lens: the premises that force the most complexity into the camera change. All line numbers refer to the head tree.

### F1. "The partial result IS the final result" forces in-place mutation of a camera result that gains nothing from it

- **Where:** acq4/devices/Camera/Camera.py:628-632, 765-790, 793-816, 940-962 (`_updatePartial`, `_isPrefixOf`, `_finish`, `_clearCaches`, `_resultComplete`, `_partialLock`)
- **Scope:** in-diff
- **Problem:** The premise (same object during and after the run) pays off for DAQ results because they are large `(nPts, nChans)` buffers filled in place without a copy. A camera result is a list of `Frame` references, so a fresh snapshot per partial would be nearly free. Keeping one identity costs a lot here:
  - a recursive result lock;
  - `tryLock` in `_updatePartial`, which silently skips an update whenever a reader holds the lock, so the settled count lags for no visible reason;
  - cache invalidation (`_clearCaches`) while consumers may be reading `frames()`, `frameTimes()` and `asArray()`;
  - a non-blocking `_partialLock` in the task that can make `partialResult()` return None or a stale object;
  - `_isPrefixOf`, `_finish` and the `_resultComplete` flag.

  The prefix check also undermines the premise. If the final frames do not extend the partial ones, `getResult()` logs a warning and returns a different object. The stated intent says disagreement raises loudly instead. Consumers who held the partial object therefore keep a result that differs from the final one, and nothing tells them. `frameTimes()` on a partial result also reads the full-length DAQ buffer including unsettled samples, so it is only correct because of the separate gating in F2.
- **Importance:** 3 — complexity out of proportion to the benefit for a list of references, and the fallback path breaks the premise and the loud-failure contract.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Have `CameraTask.partialResult()` return a fresh `CameraTaskResult` snapshot with its own frame list and a DAQ view; drop `_updatePartial`, `_isPrefixOf` and `_finish`, and let `getResult()` build the final object. Document that camera results are not identity-stable.
  - **F1.2** If identity must stay, make the prefix-mismatch branch raise as the intent describes, and make `_updatePartial` take the lock instead of silently skipping.

### F2. "Settled frames have final times" is met by a second implementation of the exposure-edge rule that does not match the first

- **Where:** acq4/devices/Camera/Camera.py:834-867 (`_preciseTimingApplies`, `_settledFrameCount`), 868-905 (`_ExposureEdges`), 1020-1060 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** To count frames as settled only once their exposure pulse is complete, the change re-derives `frameTimes()`' pulse detection incrementally. The `_ExposureEdges` docstring says it "uses `frameTimes()`' edge rule", but the rules differ. `_ExposureEdges` takes an off-edge as a drop of more than 0.5 (`exd < -0.5`). `_computeFrameTimes` still derives `offTimes` from `exd < 0.5`, which is every non-rising sample. The two agree on on-edges only. Maintainers now have two copies of the edge logic, and a comment that makes a false equivalence claim. The trigger predicate (`triggerMode != Normal or triggerProtocol`) is also duplicated in `_preciseTimingApplies` and in `_computeFrameTimes`. The predicate in `_preciseTimingApplies` also tests `"exposure" in bufferedChannels`, while `_computeFrameTimes` tests `hasColumn`, so the two can drift. The settlement gate and the final timing computation can then disagree with no test or assertion tying them together.
- **Importance:** 3 — the "settled means final" guarantee for frames rests on two hand-synchronised copies of timing logic, and the docstring is inaccurate.
- **Action:** fix
- **Solutions:**
  - **F2.1** Extract one edge-detection helper (on-edge indices, off-edge indices, startsHigh handling) that `_computeFrameTimes` and `_ExposureEdges` share, and make `_computeFrameTimes` use the same off-edge rule or correct the docstring.
  - **F2.2** Make `_preciseTimingApplies` the single predicate and call it from `_computeFrameTimes`.
  - **F2.3** Add a test that, for a recorded exposure trace, checks that every frame counted settled has the same time in a partial and in the final `frameTimes()`.

### F3. Camera partials exist only as a side effect of DAQ chunks, and the declared lag understates the real one

- **Where:** acq4/devices/Camera/Camera.py:793-816 (`partialResult`), 818-831 (`settleSpecs`)
- **Scope:** in-diff
- **Problem:** The premise that partials are driven by DAQ reader chunks, and must never block on the camera, means a camera task with no buffered DAQ channels never delivers a frame update. Its `settleSpecs` still advertise `SettleSpec(0.0, "camera timestamps")`, which promises updates. In the precise-timing case the frame delay is set equal to `exposure.delay`. A frame settles only after the exposure pulse has completed (an off-edge) and the frame has arrived from the camera, so the real lag is exposure length plus transfer. The TaskRunner report ("expected lag") is therefore optimistic. Fixed-frame-count handling is also split: `settleSpecs` checks `fixedFrameCount`, while `partialResult` relies on `getattr(self._future, "peekAtResult", None)` returning a future without that method. Only test fakes and the asynch wrapper keep these in step.
- **Importance:** 2 — a misleading report for a documented limitation, plus an implicit contract between two methods.
- **Action:** fix
- **Solutions:**
  - **F3.1** Report `math.inf` (reason "no buffered DAQ channel drives updates") from `settleSpecs` when `bufferedChannels` is empty.
  - **F3.2** Add the exposure pulse width and a camera-latency allowance to the 'frames' delay.
  - **F3.3** Branch on `fixedFrameCount` in `partialResult` instead of `getattr`.
