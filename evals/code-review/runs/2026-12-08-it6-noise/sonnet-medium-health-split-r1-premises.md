# Premises review: acq4/devices/Camera/Camera.py (175c16b..8fe76c6)

Lens: premises. Each finding names the requirement that forces the complexity, who relies on it, and what a weaker version would look like.

### F1. "Settled means final" for camera frames forces a second, hand-copied exposure-edge detector that is not the same rule as frameTimes()

- **Where:** acq4/devices/Camera/Camera.py:`_ExposureEdges` (new class, ~865-905), `_settledFrameCount`, `_computeFrameTimes` (off-edge branch, `exd < 0.5`)
- **Scope:** in-diff
- **Problem:** The premise is that a frame is published only once its final time cannot change. In the triggered/precise-timing case frame times come from the exposure channel, so the change adds an incremental re-implementation of the edge scan (`_ExposureEdges`, ~45 lines, with `_last`/`_scanned`/`_lastOff` carry-over state) beside the batch scan in `_computeFrameTimes`. The docstring claims it "uses CameraTaskResult.frameTimes()' edge rule", but it does not. frameTimes finds off-edges with `exd < 0.5` (any non-rising step), while `_ExposureEdges` uses `exd < -0.5` (true falling edges). On-edges match, so the settled count is still safe, but nothing ties the two scans together except the comment, and the comment is untrue. The next person to change the edge rule in one place will not know the other exists. Also, frame i only needs on-edge i to have its final time (`times[:len(onTimes)] = onTimes`), yet frames are held until the pulse's off-edge, an extra exposure-length lag bought with more state (`_lastOff`, `completePulses`) and no test-visible benefit. Who relies on it: the camera dock (newest settled frame) and any partial consumer; the guarantee that a published frame's time never changes is what the whole "settled" API is built on, so the premise is reasonable. The cost is the duplication and the divergence.
- **Importance:** 4 — a documented-as-identical rule that is not identical, in the one place correctness of "settled" depends on it.
- **Action:** fix
- **Solutions:**
  - **F1.1** Correct the docstring now to state the real off-edge rule and why the difference is safe, and add a test that feeds the same exposure trace through `_ExposureEdges` (in arbitrary chunkings) and `_computeFrameTimes` and asserts the settled frames' times agree.
  - **F1.2** Extract one shared edge-finding helper used by both the incremental and batch paths so the rule exists once.
  - **F1.3** Settle a frame as soon as its on-edge is seen (drop `_lastOff` / `completePulses`), if the off-edge wait is not needed.

### F2. "The partial result is the final result" makes CameraTaskResult a mutable object with a fallback that contradicts the premise

- **Where:** Camera.py:`CameraTask.getResult` (~765-790), `CameraTaskResult._updatePartial`, `_isPrefixOf`, `_finish`, `_clearCaches`
- **Scope:** in-diff
- **Problem:** The requirement that consumers receive the same object during and after the run turns an immutable-after-construction result into one mutated in place by a reader thread while consumers read it: `_updatePartial` swaps `_frames`/`_daqResult` and clears four caches, and silently skips the update when a consumer holds `lock` (`tryLock`), so a slow consumer (for example one running `frameTimes()` or `asArray()`) quietly stalls settlement with no signal. `getResult` then needs `_isPrefixOf` (O(n) identity scan) and a branch that logs "returning a new object" and breaks the single-object promise anyway, so the premise cannot actually be guaranteed for cameras, and the stated "loud failure" contract is a warning here, not the raise described in the intent. Who relies on it: TaskRunner docks and analysis modules that hold the object across updates; later callers will assume identity holds. A weaker version would give cameras a new snapshot object per partial (frames are already shared by reference, so snapshots are cheap) and keep only `settlement()` semantics, removing the lock-skip, the cache clearing and the prefix check. If identity is kept, the fallback should raise like the other devices, per the stated contract.
- **Importance:** 3 — complexity is real and the camera path diverges from the DAQ path's stated loudness, but it is contained to one class and tested with fakes.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Decide whether identity is required for camera results; if not, return a fresh lightweight CameraTaskResult per partial and delete `_isPrefixOf`, `tryLock` skipping and cache clearing.
  - **F2.2** If identity stays, make the prefix-mismatch path raise (matching the intent's loud-failure contract) and surface a skipped `_updatePartial` (count or log) instead of dropping it silently.

### F3. Camera partials exist only as a side effect of buffered DAQ channels, so camera-only tasks get none and `settleSpecs` can promise a lag it cannot bound

- **Where:** Camera.py:`CameraTask.partialResult` (docstring), `settleSpecs`, `_preciseTimingApplies`
- **Scope:** in-diff
- **Problem:** The premise "partials are driven by DAQ chunks" is inherited from the DAQ design and is documented as a known limit, but for a camera it means `updateInterval` on a camera-only protocol is accepted and does nothing; `settleSpecs` reports `frames` as `SettleSpec(0.0, "camera timestamps")` for the untriggered case even though no update will ever be delivered unless a buffered DAQ channel exists. The `!` report built from these specs therefore states a lag of zero for a component that will not update at all. `_preciseTimingApplies` also re-derives, from `camCmd`, the condition `_computeFrameTimes` tests inline (`triggerMode != "Normal" or triggerProtocol`), a third copy of the same predicate (the inline one is untouched), with the same drift risk as F1. The premise is probably worth keeping (camera frames have no timer of their own), but its cost should be surfaced: the settle spec should say "never, without a buffered DAQ channel" in that case, and `_computeFrameTimes` should call `_preciseTimingApplies`.
- **Importance:** 2 — misleading report text for a niche configuration, plus a small duplicated predicate.
- **Action:** fix
- **Solutions:**
  - **F3.1** In `settleSpecs`, return `SettleSpec(math.inf, "no buffered DAQ channel: no partial updates")` when `self.bufferedChannels` is empty.
  - **F3.2** Have `_computeFrameTimes` use `_preciseTimingApplies()` for its triggered-mode check.
