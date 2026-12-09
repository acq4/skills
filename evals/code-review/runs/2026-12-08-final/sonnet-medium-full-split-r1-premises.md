# Premises review: acq4/devices/Camera/Camera.py (base 175c16b..head 8fe76c6)

### F1. "The partial result is the final result" forces CameraTaskResult to be a mutable, lock-juggling, in-place-filled object with a prefix-check fallback
- **Where:** Camera.py getResult (~765-790), partialResult (~793-815), CameraTaskResult._updatePartial/_isPrefixOf/_finish (~935-965)
- **Scope:** in-diff
- **Problem:** The premise that the object returned by partialResult() must be the identical object getResult() returns drives most of the complexity: a second lock (_partialLock) plus the result's own lock, non-blocking acquire/tryLock paths that silently skip updates, a `_resultComplete` flag, `_clearCaches` invalidation, and a `_isPrefixOf` identity check with a "return a new object" fallback that contradicts the premise itself (the PR states a mismatch should raise loudly; here the camera path only logs a warning and substitutes a new object, so a consumer holding the partial object silently diverges). The identity-sharing buys consumers one stable handle, but the camera dock only needs "newest settled frame". Cost is concurrency subtleties: `_updatePartial` silently drops an update if a reader holds the lock, and `partialResult()` returns the stale object when the lock is busy. Both are tolerable only because later partials catch up; the final partial can be skipped without anyone knowing.
- **Importance:** 3 — contract is shared with DAQ devices so consistency has value, but the camera implementation of it is the most elaborate and its failure mode is inconsistent with the stated "loud failure" contract.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Make the fallback in getResult raise (or flag in info) like the DAQ path, so the contract is uniformly loud.
  - **F1.2** Weaken the camera contract: partials are snapshot objects (immutable copies of settled frames); getResult builds a fresh final object. Drops _isPrefixOf, tryLock skipping, and cache invalidation.

### F2. Frame "settled" premise couples camera frames to exposure-pulse detection that duplicates frameTimes() edge logic with a different off-edge rule
- **Where:** Camera.py _ExposureEdges (~865-905) vs _computeFrameTimes (~1030-1050); _settledFrameCount, _preciseTimingApplies
- **Scope:** in-diff
- **Problem:** To honour "frames settle only once the DAQ exposure data explaining their timing has settled", the change reimplements edge detection incrementally. The docstring claims it "uses frameTimes()' edge rule", but frameTimes computes off-times with `exd < 0.5` (every non-rising sample) whereas _ExposureEdges uses `exd < -0.5` (true falling edges). The two only agree in effect because completePulses merely needs the latest real falling edge; but any future change to one rule silently desynchronises settlement from the times actually computed, and the stated "same rule" is false for off-edges. `_preciseTimingApplies` likewise duplicates the branch condition inside frameTimes (Normal trigger and no triggerProtocol), a third copy of the precise-timing predicate. The settle-vs-time coupling is also fragile: frameTimes extrapolates times for frames without a pulse using the final mean period, which depends on pulses not yet seen, but those frames are held back by completePulses, so correctness rests on that invariant staying true.
- **Importance:** 3 — the premise (never publish frames whose time may change) is valuable, but the duplicated rule is an unverified, partly false comment and a drift hazard.
- **Action:** fix
- **Solutions:**
  - **F2.1** Correct the docstring to state the off-edge difference, and add a test asserting settled-frame times equal final times for the same record.
  - **F2.2** Extract one shared predicate/edge-extraction helper used by both frameTimes and _ExposureEdges, and expose a single precise-timing predicate used by frameTimes, settleSpecs and _settledFrameCount.

### F3. Fixed-count and untriggered cameras: settlement contract degrades to "no frames until the end" via getattr duck-typing on the future
- **Where:** Camera.py partialResult (~810), settleSpecs (~821-826)
- **Scope:** in-diff
- **Problem:** The contract that partials may only expose settled data means fixed-frame-count acquisitions publish nothing until finishing (`SettleSpec(math.inf, ...)`), implemented by `getattr(self._future, "peekAtResult", None)` fallback to []. The duck-typed optional method exists only because the real future type and fixed-count future differ; a future whose peekAtResult is added or removed changes behaviour silently, and test fakes (camera_fakes.py) carry the two variants. Low cost, but the getattr hides a type-level distinction.
- **Importance:** 2 — small, contained, minor drift hazard.
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Branch on `self.fixedFrameCount is not None` (already used in settleSpecs) rather than probing the future.

### F4. Premise that partials only occur on DAQ reader threads leaves camera tasks without buffered DAQ channels with no partials, undocumented at the task level
- **Where:** Camera.py partialResult docstring (~796-800)
- **Scope:** outside-diff
- **Problem:** Camera frames are driven by DAQ chunks, so a camera-only task (no buffered channels) never updates, even though camera timestamps (settle delay 0) would permit live frames. The PR lists this as a known limit; the camera dock "newest frame" feature therefore depends on an unrelated DAQ channel being recorded. Cost lies outside the diff (scheduler in Task/SuperTask).
- **Importance:** 2 — accepted, documented limitation; revisit if the camera dock is expected to be live for plain recordings.
- **Action:** log_friction
- **Solutions:**
  - **F4.1** Let the Task drive partialResult on a timer when no DAQ reader exists, so camera-only tasks also publish.

### F5. info()/frames() read-side contract: validFrames metadata and lock-free reads
- **Where:** Camera.py CameraTaskResult.info (~968-976), frames, asArray (indent fix)
- **Scope:** in-diff
- **Problem:** `info()` and `frames()` read `self._frames` without the lock while `_updatePartial` swaps the list under it; swapping a whole list reference is atomic in CPython so this works, but it relies on GIL semantics and on `_frames` never being mutated in place (the `all(a is b ...)` check also assumes frame identity is preserved across peeks). Not stated anywhere in code.
- **Importance:** 1 — works in practice; worth a one-line comment at most.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Add a brief comment stating `_frames` is replaced, never mutated.
