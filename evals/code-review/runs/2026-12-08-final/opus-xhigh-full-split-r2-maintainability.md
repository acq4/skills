# Maintainability review: acq4/devices/Camera/Camera.py

Change: `mini-rig` (175c16bf4) .. `claude/partial-task-results` (8fe76c610), limited to `acq4/devices/Camera/Camera.py`. Line numbers are from the head.

### F1. Camera `getResult()` can return a different object from the partial, which the docstrings and the PR's "loud failures" rule both say cannot happen

- **Where:** acq4/devices/Camera/Camera.py:765, 774–785, 906–911, 949–952
- **Scope:** in-diff
- **Problem:** The `getResult()` docstring says it returns "the object partialResult() returned, if any". The class docstring says "getResult() completes the same object". If the final frames do not extend the partial frames, though, the code logs one warning and builds a new `CameraTaskResult`. The partial object it already handed out is never completed: `isComplete()` stays False on it, while `_resultComplete` is True on the task. The DAQ side handles the same situation the opposite way. `ResultAccumulator._finish` logs an error and raises (`_fail`, resultAccumulator.py:173–207), and the PR description says that is the rule for every device ("logs and raises instead of returning a different object"). Someone reading the docstrings or the PR will assume the same-object guarantee holds for cameras. If a programmatic consumer keeps the partial and waits for `isComplete()`, it waits forever, and the only clue is a warning that gives no frame counts. The branch also cannot fire with the real `FrameAcquisitionFuture`: its `_frames` list only ever grows, `peekAtResult()` copies the same `Frame` objects, and fixed-count runs publish no partial frames. Only `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` reaches it, by swapping the fake future's list. So the code carries a deliberate exception to the headline contract, documented nowhere except a test name, to guard a state that production code cannot reach.
- **Importance:** 3. The docstrings are wrong on a path the change adds on purpose, and that path breaks the PR's core contract without saying so.
- **Action:** fix
- **Solutions:**
  - **F1.1** Match the DAQ rule: log an error that gives both frame counts and raise. Then the docstrings are true as written.
  - **F1.2** If keeping the camera data matters more than consistency, keep the fallback. Say so in `getResult()` and in the class docstring ("…or a new object, logged as an error, if the final frames do not extend the partial ones"), and put the counts in the log message.
  - **F1.3** Drop `_isPrefixOf` and the fallback, and state the append-only invariant of `FrameAcquisitionFuture` that makes the partial always a prefix.

### F2. The `_ExposureEdges` docstring says it uses `frameTimes()`'s edge rule, but its off-edge rule is different

- **Where:** acq4/devices/Camera/Camera.py:865–871, 893–897 (vs 1048–1049); 831–837
- **Scope:** in-diff
- **Problem:** The docstring says "Uses CameraTaskResult.frameTimes()' edge rule … (an off-edge, less by more than 0.5)". `_ExposureEdges` does detect off-edges with `exd < -0.5`. But `frameTimes()` detects them with `np.argwhere(exd < 0.5)`, which matches every sample that is not a rising edge, flat ones included. The on-edge rule matches; the off-edge rule does not. Settled-frame counts rest entirely on this incremental scan agreeing with the final computation. A maintainer debugging a mismatch would trust the docstring and skip the off-edge path. A maintainer who later "fixes" `frameTimes()`'s `< 0.5` (it looks like a bug, and its `offTimes` only feed the unused `txLen`/`expLen`) would believe the two still agree by construction. The test helper `completePulses` makes the same claim ("Pulses … that frameTimes() would see as complete"), and `frameTimes()` has no notion of complete pulses. `_preciseTimingApplies()` (831–837) is a second hand-made copy of a `frameTimes()` rule, the trigger predicate. Its docstring at least names the coupling, but nothing enforces it.
- **Importance:** 3. A false equivalence claim sits exactly where the two computations must agree, and it hides a divergence that already exists.
- **Action:** fix
- **Solutions:**
  - **F2.1** Reword the docstring. Say that on-edges follow `frameTimes()`, that only on-edges determine frame times, and that the off-edge test (`< -0.5`) is this class's own rule for when a pulse is complete. Fix the test helper's docstring the same way.
  - **F2.2** Put the rising-edge rule (and the `startsHigh` sample-0 rule) in one helper that both `frameTimes()` and `_ExposureEdges` call, so the agreement holds in code and not just in a comment.

### F3. `settleSpecs()` declares a frame lag that leaves out the exposure and readout time every frame waits for

- **Where:** acq4/devices/Camera/Camera.py:818–829, 839–850, 901–903
- **Scope:** in-diff
- **Problem:** `SettleSpec.delay` is documented as "seconds behind the acquisition edge at which values become final". TaskRunner's `!` report prints it as "updateInterval + delay expected lag". For frames, the declared delay is the exposure channel's delay in precise mode, usually 0 without downsampling, and `0.0` in camera-timestamp mode. A frame can only settle once it arrives, which is after its exposure ends plus camera readout. In precise mode it also waits until its pulse's falling edge has settled (`completePulses`, 901–903). Nothing in `settleSpecs()` or the reason strings mentions either wait, and nothing explains why settlement needs the falling edge when frame times depend only on on-edges. Take a 500 ms exposure with 50 ms updates: the report says about 50 ms lag "(waits for the exposure channel)", while frames really appear 0.5 s or more behind. A maintainer has no written reason for the falling-edge rule, so cannot tell whether it is safe to relax.
- **Importance:** 2. A user-facing number understates the real lag, and the rule behind it is undocumented. The fix is a reason string and a one-line comment.
- **Action:** fix
- **Solutions:**
  - **F3.1** Make the reason strings name the wait, e.g. "after each exposure ends and its frame arrives", and say in `_settledFrameCount` why a pulse must be complete before its frame counts as settled.
  - **F3.2** If the exposure time is known from the camera parameters, add it to `delay` so the reported lag is close to real.

### F4. `partialResult()` detects fixed-count acquisitions by probing for `peekAtResult`, not by `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:809–811, 821–822
- **Scope:** in-diff
- **Problem:** `settleSpecs()` decides that frames never update during the run with `self.fixedFrameCount is not None`. `partialResult()` decides the same thing with `getattr(self._future, "peekAtResult", None)`, depending on which future class happens to be in `_future`. The comment explains the intent, but the code ties behavior to an incidental difference between `FrameAcquisitionFuture` and the gentletask future that `asynch(...)` returns. If the latter ever gains a method of that name, or a fake has one (`FakeFixedFuture` is written to lack it), fixed-count tasks would publish settled frames while `settleSpecs()` still reports "no updates until the task ends". Nothing would flag the disagreement.
- **Importance:** 2. One fact is decided two different ways, and the fix is a one-line condition.
- **Action:** fix
- **Solutions:**
  - **F4.1** Write `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()` and drop the `getattr`.
