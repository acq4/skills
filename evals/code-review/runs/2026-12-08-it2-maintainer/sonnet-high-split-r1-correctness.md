# Correctness review: acq4/devices/Camera/Camera.py (175c16b..8fe76c6)

Lens: correctness. Scope: Camera.py only. I read the diff and the code it depends on: ResultAccumulator, SettlementMixin, FrameAcquisitionFuture.peekAtResult, pyqtgraph Mutex, the camera test fakes. I could not execute anything, because the review environment lacks `gentletask`. The findings below come from reading the code.

Summary: the central mechanism holds up under reading. The camera's `_ExposureEdges` reproduces `frameTimes()`' on-edge rule. A settled frame's time depends only on its own on-edge, which lies inside the settled prefix. `completePulses()` is conservative. `partialResult()` and `getResult()` take locks in a consistent order, with no inversion against the ResultAccumulator lock. The `asArray` change that moves `return self._arr` inside the lock is a correct fix. The remaining findings are one divergence from the stated "loud failure" contract and a few lesser costs.

### F1. Camera `getResult()` can return a different object than the partial, with only a warning

- **Where:** acq4/devices/Camera/Camera.py:775-783
- **Scope:** in-diff
- **Problem:** The stated contract is that when the final data disagrees with the published partial, `getResult()` logs and raises instead of returning a different object. The camera does not follow it. If the final frames are not an extension of the published frames (compared by object identity), it logs a warning and builds a fresh `CameraTaskResult`. Every handler or dock that holds the partial object keeps an object that is never completed, because `isComplete()` stays False and `settlement()['frames']` stays frozen. They never see the final frames, and nothing tells them. The camera also checks nothing about the settled frame times: whether the published `frameTimes()` of settled frames equal the final ones rests on an argument, not on a check as in the DAQ path. The mismatch path is probably unreachable today, since the future only appends, but it is the one place the "partial is the final object" invariant is broken quietly.
- **Importance:** 3: it contradicts the stated invariant and fails silently for partial holders. Reaching it is unlikely.
- **Action:** fix
- **Solutions:**
  - **F1.1** Log an error and raise RuntimeError, as ResultAccumulator._fail does, instead of replacing the object.
  - **F1.2** Keep the fallback, but mark the abandoned partial object so holders can tell (a failed or complete flag), and document the fallback in the PR.

### F2. The `frames` SettleSpec understates the lag the TaskRunner reports

- **Where:** acq4/devices/Camera/Camera.py:818-828 (settleSpecs), 846-857 (_settledFrameCount)
- **Scope:** in-diff
- **Problem:** With precise timing, `frames` takes the exposure channel's delay as its own. A frame counts as settled only when (a) the frame has reached the future from the camera thread and (b) its exposure pulse has both started and ended inside the settled exposure prefix. The real lag is the exposure channel delay plus the pulse length plus camera transfer and processing latency. For long exposures (hundreds of ms or more) that is far larger than the number shown. The `!` button's "expected lag" would be wrong for exactly the configurations where it matters. Settlement itself stays correct; only the declared lag is off. In the non-precise case, `SettleSpec(0.0, "camera timestamps")` has the same issue: frames settle only once a DAQ chunk drives a partial.
- **Importance:** 2: reporting only, no data effect.
- **Action:** fix
- **Solutions:**
  - **F2.1** Add the exposure duration (from `camCmd`/frame info, if known) to the delay and name it in the reason, or state in the reason text that it is a lower bound.

### F3. Partial result objects make consumers recompute full-stack arrays and warn on early frame times

- **Where:** acq4/devices/Camera/Camera.py:953-1000 (_updatePartial, _clearCaches, asArray, asMetaArray), 1012-1085 (_computeFrameTimes)
- **Scope:** in-diff
- **Problem:** Two small costs of reusing the final object for partials.
  1. Every new settled frame clears `_arr` and `_marr`. A consumer that calls `asArray()` or `asMetaArray()` on each partial re-concatenates every settled frame each time. That is O(n²) copying over a run, and it runs under `self.lock`.
  2. `_updatePartial` uses `tryLock` and silently skips the update if a consumer holds the lock, which a long concatenation does. That partial is published with a stale settled count and the frames catch up on the next one, which weakens "every partial reaches every dock" for the camera.
  3. `_computeFrameTimes` was written for a finished record. On the first partial, where the settled frame count is 1 and the exposure channel shows one on-edge, `expLen` takes the mean of an empty slice and `framePeriod` divides by `len(times) - 1 == 0`. numpy emits RuntimeWarnings. Neither value is used, and only the warnings escape. These warnings were rare before; they now appear on every early partial of a triggered camera task that a consumer asks for frame times on, and noisy output is a problem under the project's test-output rules.
- **Importance:** 2: no wrong values, but resource cost and noise grow with record length. The camera dock only needs the newest frame and is unaffected.
- **Action:** ignore
- **Solutions:**
  - **F3.1** Remove the unused `txLen`/`expLen` computations and guard `framePeriod` for a single frame. This is small and improves the final path too.
  - **F3.2** Document that `asArray()` on a partial is O(settled frames), and steer consumers to `frames()[-1]`.

### F4. `_ExposureEdges` docstring says it follows `frameTimes()`' off-edge rule, but it does not

- **Where:** acq4/devices/Camera/Camera.py:866-871 (class docstring), 902-905 (off-edge detection) versus 1056 (`exd < 0.5` for offTimes)
- **Scope:** in-diff
- **Problem:** The docstring says it "uses `frameTimes()`' edge rule" and gives the off-edge as "less by more than 0.5". `frameTimes()` actually takes off-times from `exd < 0.5`, which includes every non-rising sample. The on-edge rule is identical, and frame times use only on-edges, so settled times are unaffected. `completePulses()` is simply a stricter, intentionally conservative criterion. The comment overstates the equivalence and a later reader may trust it.
- **Importance:** 1: the code is correct. The comment is slightly wrong.
- **Action:** fix
- **Solutions:**
  - **F4.1** Reword the docstring: the on-edge rule matches, and the off-edge rule is deliberately stricter, so a pulse counts as complete only after a real falling edge.
