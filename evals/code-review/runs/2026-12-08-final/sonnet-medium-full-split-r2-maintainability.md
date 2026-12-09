### F1. `_ExposureEdges` docstring claims it uses `frameTimes()`' edge rule, but the off-edge rule differs

- **Where:** acq4/devices/Camera/Camera.py:865-873 (`_ExposureEdges` docstring, `update`), acq4/devices/Camera/Camera.py:1040-1043 (`_computeFrameTimes`: `np.argwhere(exd < 0.5)`)
- **Scope:** in-diff
- **Problem:** The docstring says it uses the same edge rule as `frameTimes()`: an off-edge is a drop of more than 0.5. `_computeFrameTimes` actually computes offTimes with `exd < 0.5`, which matches almost every non-rising sample, not just falling edges. `_ExposureEdges.update` uses `exd < -0.5`. The claim is false, and nothing checks it. A maintainer who changes one edge rule will assume the two stay in sync. The settled-frame count (`completePulses`) and the final frame times can then quietly disagree, and `_settledFrameCount` exists to guarantee exactly that they agree. The edge rule is also written twice, so the two copies can drift apart.
- **Importance:** 4 — a false equivalence claim guards the "settled means final" invariant for camera frames
- **Action:** fix
- **Solutions:**
  - **F1.1** Share one edge-detection helper between `_ExposureEdges` and `_computeFrameTimes`, or add a test that asserts equal pulse counts on recorded exposure traces. Then correct or drop the docstring claim.
  - **F1.2** If the `< 0.5` in `_computeFrameTimes` is a pre-existing bug, log it separately and reword the docstring to say what `_ExposureEdges` actually does.

### F2. `_updatePartial` silently skips updates when the lock is contended

- **Where:** acq4/devices/Camera/Camera.py:~935-950 (`CameraTaskResult._updatePartial`), ~808-815 (`partialResult`)
- **Scope:** in-diff
- **Problem:** If a consumer holds `result.lock`, for example inside `frameTimes()` or `asArray()`, `tryLock()` fails and the update is dropped. Nothing is logged or counted. The next partial recovers, so only the final partial can go missing. Someone debugging "the last frames never showed up" or "the camera dock stalls" would find no trace of the skip. `partialResult()` likewise returns a stale `resultObj` with no record when the non-blocking `_partialLock` acquire fails. `_ExposureEdges` state advances independently of whether the update landed, which makes the interplay harder to follow.
- **Importance:** 3 — a deliberate non-blocking design, but the silent skip leaves nothing to debug from
- **Action:** fix
- **Solutions:**
  - **F2.1** Count the skipped updates and log at debug level, or record them in the task's partial-result diagnostics.

### F3. Duck-typed `peekAtResult` probe with a comment standing in for the contract

- **Where:** acq4/devices/Camera/Camera.py:~810-812
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` with the comment "fixed-count acquisitions deliver their frames only at the end" encodes an implicit interface. A future that lacks the method yields no frames, silently. The reader must infer which futures have it. The comment does not name the future types. The `settleSpecs()` branch that tells fixed-count acquisitions apart is a separate, parallel check on `fixedFrameCount`. The two checks, which must agree, are not linked.
- **Importance:** 2 — works today; two parallel conditions can drift apart
- **Action:** ignore
- **Solutions:**
  - **F3.1** Define `peekAtResult` on the fixed-count future so it returns `[]`, or branch on `self.fixedFrameCount` in `partialResult` to match `settleSpecs`.

### F4. `getResult` name and comment on `resultObj` hide a two-phase lifecycle

- **Where:** acq4/devices/Camera/Camera.py:629-632, 765-790
- **Scope:** in-diff
- **Problem:** `resultObj` is now either partial or complete, and `_resultComplete` is the real flag. Readers who check `resultObj is None` (the old idiom) get a partial object. The `_partialLock` comment says it is "never held while waiting on the camera". That is true only because `getResult` does the waits before taking the lock, and nothing enforces it. The "returning a new object" fallback is the only visible trace when the final frames fail to extend the partial result. The warning does not say how many frames differed.
- **Importance:** 2 — the state is documented, but it is easy to misread
- **Action:** ignore
- **Solutions:**
  - **F4.1** Include the partial and final frame counts in the warning message.
