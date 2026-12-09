# Premises review: acq4/devices/Camera/Camera.py (175c16b..8fe76c6)

### F1. "A partial result is the final object, and a settled frame is final" forces a second, hand-synchronised copy of the frame-timing algorithm

- **Where:** acq4/devices/Camera/Camera.py:_ExposureEdges (class), CameraTask._settledFrameCount, CameraTask._preciseTimingApplies, CameraTaskResult._computeFrameTimes
- **Scope:** in-diff
- **Problem:** The premise "frames count as settled only once the exposure data explaining their timing has settled" means the camera must know, before frameTimes() runs, how many frames have final times. The change answers this by re-implementing frameTimes()' edge detection incrementally (_ExposureEdges), plus a separate predicate (_preciseTimingApplies) that restates the trigger-mode condition buried in _computeFrameTimes. The two copies already disagree. frameTimes() finds off-edges with `exd < 0.5` (which also matches flat samples), whereas _ExposureEdges uses `< -0.5`. The settle gate is therefore not derived from the code that decides timing, and a later change to either side will silently break "settled means final". The loud-failure check can only catch that after the fact. Without the premise (partial frames published right away with camera timestamps, flagged as provisional), none of this is needed. A weaker version would be to gate only on "frames whose time came from an exposure pulse", which still needs the same duplication.
- **Importance:** 4 — a correctness invariant is held up by two copies of an algorithm that have already drifted.
- **Action:** fix
- **Solutions:**
  - **F1.1** Factor the edge rule into one shared helper (onset and offset indices from a settled prefix), and have both frameTimes() and _ExposureEdges call it, so the rule has a single definition.
  - **F1.2** Make `_preciseTimingApplies` the one place for the trigger condition, and have `_computeFrameTimes` call it instead of repeating the test inline.
  - **F1.3** Question the premise: publish frames immediately with camera timestamps and document that their `frameTimes()` may be refined at completion. This is a requirements change, so raise it with the author (ask_human).

### F2. Object identity between partial and final result adds locking, skip-on-contention and a fallback that defeats the identity

- **Where:** Camera.py CameraTask.getResult, partialResult, CameraTaskResult._updatePartial, _isPrefixOf, _finish
- **Scope:** in-diff
- **Problem:** Consumers rely on getting the same object from partialResult() and getResult(). That premise forces:
  - a second lock (`_partialLock`), taken non-blocking, with partials silently skipped when it is contended;
  - `_updatePartial` using `tryLock` and silently returning when the result lock is held, so a partial can lag arbitrarily behind the data;
  - cache invalidation on every update;
  - a `_isPrefixOf` check in getResult() that, when it fails, logs a warning and returns a *new* object. That breaks the very identity the design promises, and the author's "loud failure" claim is only a log warning on this path.

  The frame list is only ever appended to, so a consumer holding the object during the run sees a mutating `frames()`/`asArray()`/`frameTimes()` whose caches are cleared under it. A weaker contract would be to publish immutable snapshots and let getResult() return a final one. That would remove the tryLock paths, the prefix check and the fallback. The benefit of identity (a TaskRunner dock keeps one reference) looks small next to this.
- **Importance:** 3 — complexity is high for a benefit that could be had with snapshots, and the fallback quietly contradicts the stated guarantee.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Keep identity, but make the prefix mismatch raise (as the intent says for disagreements) instead of warning and replacing the object.
  - **F2.2** Publish copy-on-write snapshots (cheap: the frame list is references), dropping tryLock skipping and `_isPrefixOf`.

### F3. Partial frames exist only when the task has buffered DAQ channels, so the camera's partial-result path depends on an unrelated device's reader thread

- **Where:** Camera.py CameraTask.partialResult (docstring and `DAQGenericTask.partialResult` call), settleSpecs
- **Scope:** outside-diff (the driver is the DAQ chunk loop; the Camera consumes it)
- **Problem:** The premise that partials are driven by DAQ chunks forces the camera to poll `peekAtResult()` from a foreign thread, hence the non-blocking lock, "never waits on the camera", and `frames` settle specs of `inf` for fixed-count acquisitions. A camera-only task (very common) gets no live preview at all, even though frames arrive continuously and "newest settled frame" is exactly what the camera dock wants. The cost is both the threading care here and a feature gap.
- **Importance:** 3 — an accepted limit, but it dictates much of the shape of this file's change.
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Record the limit in docs/architecture-friction.md; a camera-side frame callback would drive partials independently of DAQ chunks.

### F4. Two clock sources for "settled": `settleSpecs()` delay claims are not derived from the actual gating logic

- **Where:** Camera.py CameraTask.settleSpecs vs _settledFrameCount
- **Scope:** in-diff
- **Problem:** `settleSpecs()` reports the frames delay as the exposure channel's delay, which is what TaskRunner shows users as expected lag. The real gate is "next complete pulse", which depends on pulse spacing and whether an off-edge has been seen. For a slow trigger, frames lag by about one frame period beyond the exposure channel's delay. That makes the user-facing "expected lag" promise stronger than the code keeps.
- **Importance:** 2 — a cosmetic misstatement of lag, with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Add the nominal frame period to the reported delay, or word the reason as a lower bound.
