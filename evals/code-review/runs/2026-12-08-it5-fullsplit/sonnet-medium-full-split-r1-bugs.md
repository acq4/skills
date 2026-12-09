# Bugs lens review: acq4/devices/Camera/Camera.py (mini-rig..claude/partial-task-results)

I traced the partial-result path through CameraTask, _ExposureEdges and CameraTaskResult. I checked the edge indexing across chunk boundaries, the frame-time cache, lock ordering, the prefix check in getResult, and the fixed-count and no-DAQ-result cases. No defect rated 4 or above turned up, so the findings below are minor.

### F1. The "frameTimes() edge rule" in the _ExposureEdges docstring does not match frameTimes() for off-edges

- **Where:** acq4/devices/Camera/Camera.py:_ExposureEdges (docstring, update), CameraTaskResult._computeFrameTimes
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` detects off-edges with `exd < -0.5`. `_computeFrameTimes` still uses `exd < 0.5` for offTimes, which matches every non-rising sample. This is existing behaviour. The docstring says the rule is the same, but it is not. Settlement stays safe, because frame times come only from on-edges, which both paths detect identically. The completePulses() gate is deliberately stricter than the final code. A future edit that makes frameTimes() use offTimes for the frame times themselves would break the equivalence silently, because the docstring claims it already holds.
- **Importance:** 2 — a misleading comment, with no wrong behaviour today.
- **Action:** fix
- **Solutions:**
  - **F1.1** Reword the docstring so it says on-edges match frameTimes() and off-edges are detected strictly.

### F2. A result with zero frames omits `validFrames`

- **Where:** acq4/devices/Camera/Camera.py:CameraTaskResult.info
- **Scope:** in-diff
- **Problem:** The intent says every camera result records `validFrames`. `info()` returns `{}` when there are no frames, and that covers an early partial and a final result with no frames. A consumer reading `info()['validFrames']` gets a KeyError in that case. Only `{}` is returned, with no 'preciseTiming' either, which was already the case before this change.
- **Importance:** 2 — a narrow edge case that breaks the stated invariant.
- **Action:** fix
- **Solutions:**
  - **F2.1** Return `{"validFrames": 0}` when there are no frames, or document that `{}` means 0.

### F3. info() reads `_frameTimesPrecise` and `_frames` without the lock

- **Where:** acq4/devices/Camera/Camera.py:CameraTaskResult.info
- **Scope:** in-diff
- **Problem:** `info()` reads `_frameTimesPrecise` without the lock, so it can be stale if frameTimes() has not been called yet. Partial updates also clear the flag. A consumer can see `preciseTiming: False` alongside frames whose times were settled from the exposure channel. The frame list itself is read once, so it is safe.
- **Importance:** 1 — a cosmetic inconsistency in the metadata.
- **Action:** ignore
- **Solutions:**
  - **F3.1** Call frameTimes() under the lock inside info() so the flag is current.

### F4. A partial skipped on tryLock failure is silent and unbounded

- **Where:** acq4/devices/Camera/Camera.py:CameraTaskResult._updatePartial
- **Scope:** in-diff
- **Problem:** If a consumer holds `result.lock` for a long time (for example, an asMetaArray on a large stack), every partial update is silently dropped. The settled count and frame list stop advancing. Nothing is lost, because the next update or `_finish` catches up. A dock showing the "newest settled frame" can lag for as long as the consumer holds the lock, with no entry in `partialResultErrors`.
- **Importance:** 2 — visible only as a UI lag, and no data is wrong.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Count the skips and report them in the partial-result report.
