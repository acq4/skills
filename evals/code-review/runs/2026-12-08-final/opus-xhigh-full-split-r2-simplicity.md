# Simplicity review: acq4/devices/Camera/Camera.py

Range: `175c16bf4865` (mini-rig) .. `8fe76c61063b` (claude/partial-task-results), Camera.py only. Lens: simplicity.

### F1. Frames wait for the exposure pulse's falling edge, but frame times never use falling edges

- **Where:** acq4/devices/Camera/Camera.py:3, 839–850, 865–903; frameTimes() at 1044–1071
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` stores the index of every on-edge, tracks the latest off-edge, and uses `bisect` to count on-edges that have an off-edge after them. So a frame counts as settled only once its pulse has fallen. But `frameTimes()` takes a triggered frame's time from `onTimes` alone (`times[:len(onTimes)] = onTimes[:len(times)]`, line 1069). Off-times only feed `txLen`/`expLen` (1052, 1055), and nothing reads those. An on-edge depends on just two samples, so it is final as soon as both are settled. Frame i's time is therefore final once on-edge i is in the settled prefix. The off-edge machinery (the index list, `_lastOff`, off detection, `completePulses()`, `import bisect`) doesn't make anything more final. It delays each frame by about one exposure plus a chunk, and the tests now encode this stricter rule (test_camera_partial_results.py:31–43 oracle, 93–102). The docstring is also wrong: it says the class uses frameTimes()' off-edge rule ("less by more than 0.5"), but frameTimes() marks off-samples with `exd < 0.5` (1048). So the "complete pulse" being copied does not exist in frameTimes(). Checked in a scratch harness against the head code: I patched `completePulses` to return `len(self._onEdges)` and ran the chunk schedules from test_settled_frames_follow_complete_pulses_across_chunks (precise and triggerProtocol, seeds 0–4). Every partial's frameTimes() equalled the final frameTimes()[:n], and the final result still matched the legacy oracle. In 12–20 partials per run, frames settled earlier than they do now.
- **Importance:** 3: removes about a third of the class's state and a rule no consumer relies on, and lowers camera update lag.
- **Action:** fix
- **Solutions:**
  - **F1.1** Count on-edges only: `_settledFrameCount` returns `min(nArrived, onEdgeCount)`. Drop the `_onEdges` index list, `_lastOff`, off-edge detection, `completePulses()` and `import bisect`, and update the test oracle and the falling-edge test to match.

### F2. getResult() keeps a fallback for frames that "do not extend the partial", which cannot happen and which the stated contract rules out

- **Where:** acq4/devices/Camera/Camera.py:775–785, 949–952; acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** getResult() calls `_isPrefixOf(frames)`. If that returns false, it logs a warning and returns a second, newly built CameraTaskResult. Partial frames come from `FrameAcquisitionFuture.peekAtResult()`, which returns a copy of `_frames` (1369). That list is only ever appended to (1328, 1351), and it is the same list the future resolves with and `wait()` returns (1331, 1362, 1365). Fixed-count acquisitions publish no partial frames. So the final frames always extend the published ones. The branch, the `_isPrefixOf` method and the test all guard a case this code cannot produce; the test only reaches it by assigning `future._frames` on a fake. The PR also says that on a mismatch, getResult() "logs and raises instead of returning a different object". This branch does the opposite: a consumer holding the partial object would be left with a stale result. Without the branch, getResult() just builds a complete result if none exists, or calls `_finish` on the existing one. `_setSettled` already raises if the frame count would drop.
- **Importance:** 3: it adds a second result-object path that the design says must not exist, plus a method and a test that guard nothing.
- **Action:** fix
- **Solutions:**
  - **F2.1** Delete `_isPrefixOf`, the warning and the new-object branch; always `_finish` the existing result (construct one only when there is none), and delete the test.
  - **F2.2** If a guard is still wanted, make it log and raise as `ResultAccumulator._fail` does, rather than return another object.

### F3. `_ExposureEdges._last` copies a sample the result array already holds

- **Where:** acq4/devices/Camera/Camera.py:877, 886–898
- **Scope:** in-diff
- **Problem:** The class keeps `_last`, an int32 copy of sample `_scanned - 1`. It then branches on first chunk versus later chunk: one path computes `ex[1:] - ex[:-1]`, the other concatenates `_last` onto the slice, and each uses its own `base` offset. Settled DAQ values are never rewritten (that is the PR's "settled means final" contract, which ResultAccumulator enforces), so sample `_scanned - 1` can simply be re-read from `data`. Slicing from `max(self._scanned - 1, 0)` lets one `np.diff` handle every chunk, which removes `_last`, the concatenate and the two offsets. Combined with F1, the class needs only `_scanned` and a counter: `ex = data[row, max(scanned - 1, 0):nSettled].astype(np.int32)`, add one if `scanned == 0 and startsHigh and ex[0] > 0.5`, then `count += np.count_nonzero(np.diff(ex) > 0.5)`. In the same harness, this version gave the same partial and final results as F1. One test needs adjusting: test_edge_detection_never_rescans_settled_samples (test_camera_partial_results.py:105–116) overwrites every examined sample, including the one this version re-reads. The contract rules out that state, so the test should leave sample n-1 alone.
- **Importance:** 2: an easy, obvious simplification of new code that drops one piece of state that has to be kept in step.
- **Action:** fix
- **Solutions:**
  - **F3.1** Re-read the previous sample from `data` instead of storing it, and drop `_last` and the first-chunk branch.

### F4. `_resultComplete` duplicates `resultObj.isComplete()`, and partialResult() checks it twice

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799–805
- **Scope:** in-diff
- **Problem:** The task keeps its own completion flag. It is set in the same locked block that completes `resultObj` (or builds an already-complete one), so it can never disagree with `resultObj.isComplete()`. partialResult() also checks the flag both before and after acquiring `_partialLock`. Because the acquire is non-blocking, the check before the lock saves nothing: while getResult() holds the lock, the acquire fails and partialResult() returns `resultObj`; afterwards, the check inside the lock returns. A reader has to confirm that two sources of truth and three checks all agree.
- **Importance:** 2: minor stored-vs-derived state with an obvious fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Drop the check before the lock in partialResult().
  - **F4.2** Replace `_resultComplete` with `self.resultObj is not None and self.resultObj.isComplete()`.

### F5. partialResult() detects fixed-count acquisitions by probing the future with getattr

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` plus a comment stands in for `self.fixedFrameCount is not None`. The rest of the class already uses `fixedFrameCount` to make exactly this distinction (configure 701/711, start 730, stop 754, settleSpecs 821), and so does MockCameraTask.makeExpWave (mock_camera.py:602). The probe makes the reader work out which future types have the method, and if a fixed-count future ever gained `peekAtResult`, behaviour would change silently.
- **Importance:** 2: an easy change that removes the indirection and the comment explaining it.
- **Action:** fix
- **Solutions:**
  - **F5.1** `arrived = self._future.peekAtResult() if self.fixedFrameCount is None else []`, and drop the comment.

### F6. `_settledFrameCount` re-checks for an exposure column that `_preciseTimingApplies()` already guarantees

- **Where:** acq4/devices/Camera/Camera.py:843
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies()` requires `"exposure"` to be in `bufferedChannels`, and the DAQ result has exactly one column per buffered channel (DAQGeneric.py:441). So any daqResult that is not None has an exposure column. Only the `None` check (no allocation yet) does anything.
- **Importance:** 1: a harmless defensive check.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Reduce it to `if daqResult is None: return 0`.
