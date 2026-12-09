# Premises review: acq4/devices/Camera/Camera.py (175c16bf..8fe76c61)

### F1. "The partial result IS the final result" (object identity) drives most of the camera complexity

- **Where:** Camera.py getResult (~765-790), partialResult (~793-815), CameraTaskResult._updatePartial/_isPrefixOf/_finish/_clearCaches (~925-960), frameTimes()/_computeFrameTimes lock restructure
- **Scope:** in-diff
- **Problem:** Consumers of partials need data that is final, not the same Python object. Keeping one mutable object shared between the reader thread and consumers forces: a second lock (_partialLock) with non-blocking acquire, tryLock-and-skip in _updatePartial (so an update can silently be dropped while a consumer holds the result lock), cache invalidation, an identity-based prefix check (`a is b` on Frame objects), a fallback branch that returns a *new* object anyway, and lock moves in asArray/frameTimes. The cheaper premise is "settled frame count only grows, and final frames extend the partials": publish an immutable snapshot (frame list copy + settled count) per partial, and let getResult build the final object once. Cost is one list copy per partial (frames are references, so tiny). Benefit lost: consumers cannot hold one live object. Nobody in the camera dock needs that: it shows the newest settled frame.
- **Importance:** 4 — a contract with little camera-side benefit pulls in lock-ordering and skipped-update hazards in hot paths.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Return immutable snapshots from partialResult(); keep identity only for DAQ arrays where it avoids a copy.
  - **F1.2** If identity stays, drop the "new object" fallback and raise, as the PR text promises for loud failures (see F2).

### F2. The camera path does not meet the stated "loud failure" premise

- **Where:** Camera.py getResult, `_isPrefixOf` branch
- **Scope:** in-diff
- **Problem:** The intent says that if settled values disagree with final data, getResult logs and raises rather than returning a different object. For cameras, a mismatch only logs a warning and returns a new CameraTaskResult, so consumers who kept the partial object silently hold stale/different data. The prefix check is also identity-only: it does not check that settled frame *times* equal final times, which is the actual "settled means final" claim.
- **Importance:** 4 — a stated guarantee is weaker in this device than documented.
- **Action:** fix
- **Solutions:**
  - **F2.1** Raise, matching the DAQ behaviour.
  - **F2.2** Weaken the documented premise for cameras.

### F3. "Settled means final" for frame times is bought by re-implementing the edge detector, and the two copies already disagree

- **Where:** Camera.py _ExposureEdges (~865-905) vs _computeFrameTimes (`inds = np.argwhere(exd < 0.5)` for off edges)
- **Scope:** in-diff
- **Problem:** The frame-held-back rule needs "number of complete exposure pulses" incrementally, so the edge rule is duplicated. The duplicate uses `exd < -0.5` for off-edges; the original uses `exd < 0.5` (which matches every non-rising sample). So the settled count is computed from different semantics than the times that will be reported. The premise "a frame is final once its pulse completes" is also only true for frames with a detected pulse: frames beyond the pulse count get extrapolated with the mean frame period, and `framePeriod`/`expLen` depend on later pulses. This is fine only because those frames are held back, which means the exposure-pulse-count contract carries correctness weight and is not covered on hardware (stated as unverified).
- **Importance:** 4 — a duplicated rule with differing semantics sits under the central correctness claim.
- **Action:** fix
- **Solutions:**
  - **F3.1** Have frameTimes() use _ExposureEdges (one edge rule), running it over the whole record.
  - **F3.2** Add a test that compares incremental pulse counts and final frameTimes on the same exposure trace.

### F4. Fixed-frame-count premise contradicts the code path

- **Where:** Camera.py partialResult ("fixed-count acquisitions deliver their frames only at the end", `getattr(self._future, "peekAtResult", None)`), settleSpecs (`math.inf` for fixedFrameCount)
- **Scope:** in-diff
- **Problem:** The real frame future (`peekAtResult` at ~1368) exists for fixed counts too and returns frames as they arrive, so partialResult would publish them while settleSpecs promises they arrive only at the end (and the TaskRunner `!` report will say they won't update). The `getattr` fallback exists to serve a test fake, not a real class, so the production code carries a branch (and a comment) for a premise the real object does not satisfy.
- **Importance:** 3 — report and behaviour disagree; the fix is small.
- **Action:** fix
- **Solutions:**
  - **F4.1** Skip peeking when fixedFrameCount is set, and drop the getattr.
  - **F4.2** Change the spec to match: fixed counts do update.

### F5. Settlement depends on the exposure channel only for triggered cameras; the reverse dependence (partials need buffered DAQ channels) is a hard premise

- **Where:** Camera.py partialResult docstring, settleSpecs, _preciseTimingApplies
- **Scope:** in-diff
- **Problem:** Partials are driven by DAQ chunks, so camera tasks without buffered DAQ channels get no partials, and the camera-dock "newest settled frame" is unavailable for the most common live-imaging case. That limitation is accepted in the PR, but it makes the camera feature conditional on rig wiring, while the machinery (locks, exposure edge scanning) is built in full. Also, `_preciseTimingApplies` re-derives the condition that frameTimes() uses ("triggered and exposure channel present") instead of sharing it, a third copy of the rule.
- **Importance:** 2 — acceptable limit, but the shared-rule duplication is worth a one-line factoring.
- **Action:** log_friction
- **Solutions:**
  - **F5.1** Have frameTimes() call _preciseTimingApplies() (or a shared helper).

### F6. The camera premise rests on mock and unit tests only

- **Where:** whole camera diff
- **Scope:** in-diff
- **Problem:** The PR says the camera path is unverified on hardware. The two highest-risk contracts (exposure-pulse completeness, frame arrival order versus DAQ chunk timing) are exactly the ones hardware would break, yet they drive the held-back-frame logic. A conservative premise ("frames settle when camera timestamps say so; triggered cameras publish nothing until the task ends") would cost little and remove the hardware-dependent code until it can be tested.
- **Importance:** 3 — complexity landed before the premise was checked.
- **Action:** ask_human
- **Solutions:**
  - **F6.1** Ship triggered cameras as non-updating (SettleSpec inf) first; add exposure-based settling after a hardware run.
