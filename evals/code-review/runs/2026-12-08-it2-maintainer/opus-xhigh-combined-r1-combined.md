# Review: claude/partial-task-results, `acq4/devices/Camera/Camera.py` (combined lens)

Range: `175c16bf4865..8fe76c61063b` (mini-rig..claude/partial-task-results), limited to `acq4/devices/Camera/Camera.py`.

**What the change is for.** It lets a camera task publish frames while the task runs. `CameraTask.partialResult()` returns the same `CameraTaskResult` that `getResult()` later completes, filled in place. A frame counts as settled only once its timing is final.

**The requirement that forces the most complexity.** Settled values must be final, and in precise-timing mode a frame's time comes from the DAQ exposure trace. So a frame cannot be published until the exposure pulse that sets its time has settled. To enforce that, the camera has to re-derive `frameTimes()`' edge rule and its "precise timing" condition incrementally (`_ExposureEdges`, `_preciseTimingApplies`, `_settledFrameCount`). Because the partial is the final object, it also needs a mutable result with try-lock updates, cache invalidation, and a prefix check at completion.

The timing gate itself is right. Partial frame k gets `onTimes[k]` from the settled prefix, and the final result gives frame k the same value. Frames with no complete pulse are held back, and fixed-count and timestamp modes are handled. The findings below are about contract consistency, duplicated logic, and failure paths.

---

### F1. If the final frames do not extend the partial, getResult() returns a different object, which breaks the PR's own contract

- **Where:** acq4/devices/Camera/Camera.py:776–785 (also codified by `test_final_frames_that_do_not_extend_the_partial_give_a_new_object`)
- **Scope:** in-diff
- **Problem:** The PR says that when settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object". `ResultAccumulator._fail` does exactly that for DAQ data. Here the camera instead logs a *warning* and returns a new `CameraTaskResult`, which causes three problems:
  - Every consumer that kept the partial object (TaskRunner docks, `addPartialResultHandler` users) holds an object whose `isComplete()` stays False forever.
  - Its `settlement()['frames']` promised frames that turned out not to be final.
  - The `getResult()` docstring ("the object partialResult() returned, if any") is wrong in this case.

  With the real `FrameAcquisitionFuture` the branch cannot run: `peekAtResult()` copies the same list that `wait()` resolves with, and frames are only appended. So this is a defensive branch that quietly applies the opposite policy to the rest of the design. A later future implementation (another driver, a refactored monitor) would hit it silently.
- **Importance:** 3 — contradicts the documented "partial is final / failures are loud" invariant in a way consumers cannot detect.
- **Action:** fix
- **Solutions:**
  - **F1.1** Log at error and raise `RuntimeError`, as `ResultAccumulator._fail` does, and change the test to expect the raise.
  - **F1.2** Drop the check. Replace it with a one-line comment that `FrameAcquisitionFuture` only appends, so `peekAtResult()` is always a prefix of `wait()`.

### F2. The exposure-edge rule and the precise-timing condition now exist twice, and nothing ties the copies together

- **Where:** acq4/devices/Camera/Camera.py:831–850 (`_preciseTimingApplies`, `_settledFrameCount`), 865–903 (`_ExposureEdges`), 1012–1085 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** "Settled frame times are final" holds only while three things agree with `_computeFrameTimes`:
  - `_ExposureEdges`' on-edge rule: `int32` diff `> 0.5`, index +1, sample 0 counted when the trace starts high under `triggerProtocol`.
  - The `startsHigh` condition.
  - `_preciseTimingApplies()`, which re-derives `frameTimes()`' `triggerMode != 'Normal' or triggerProtocol` branch from `camCmd`.

  Each is written out separately, in a different class, with no shared helper and no comment in `_computeFrameTimes` warning that the partial gate depends on it. `_computeFrameTimes` even carries an open TODO to guess frame times in Normal mode. Implementing that TODO, or fixing its off-edge rule, would silently make published frames non-final. Only the precise-mode test would catch it.

  The `_ExposureEdges` docstring also misdescribes the rule it claims to copy. It says frameTimes' off-edge is "less by more than 0.5", but `_computeFrameTimes` uses `exd < 0.5` (line 1048), which matches almost every sample. That is harmless today only because `offTimes` feeds nothing that is used (see F3).
- **Importance:** 3 — a correctness invariant held only by copy-paste discipline, with a docstring that is already wrong.
- **Action:** fix
- **Solutions:**
  - **F2.1** Extract one module-level helper that returns on-edge indices for an exposure slice, with `startsHigh` handling. Use it from both `_computeFrameTimes` and `_ExposureEdges.update`, and have `_computeFrameTimes` decide precision through the same predicate as `_preciseTimingApplies`.
  - **F2.2** Smaller: correct the `_ExposureEdges` docstring. Its off-edges are `< -0.5` and are used only to decide that a pulse is complete. Add a one-line note in `_computeFrameTimes` that `_ExposureEdges` and `_preciseTimingApplies` must change with it.

### F3. frameTimes() on a short partial emits RuntimeWarnings from dead code, and the tests hide it with a blanket filter

- **Where:** acq4/devices/Camera/Camera.py:1046–1056 (`offTimes`, `txLen`, `expLen`), 1073–1077 (`framePeriod` when `len(times) == 1`)
- **Scope:** in-diff (the block was re-indented by this change)
- **Problem:** `txLen` and `expLen` are computed and never used, and they take `.mean()` of empty slices when there are few pulses. When there is exactly one on-edge and one frame, `framePeriod` evaluates 0/0. Before this change that needed a one-frame record. With partials it is the normal first update: one settled frame, one complete pulse.

  I checked this with the PR's fakes (a precise task, DAQ settled to sample 120). The first `partialResult().frameTimes()` emits "Mean of empty slice", then "invalid value encountered in scalar divide" twice. Any programmatic consumer that calls `frameTimes()`/`asMetaArray()` on partials will see this. The test module silences it with an autouse `warnings.simplefilter('ignore', RuntimeWarning)`, which would also hide real warnings in those tests.
- **Importance:** 2 — noisy rather than wrong, but the fix is deletion.
- **Action:** fix
- **Solutions:**
  - **F3.1** Delete the unused `offTimes`/`txLen`/`expLen` lines, which also removes the `exd < 0.5` oddity behind F2. Compute the fallback `framePeriod` only when `len(times) > 1`. Then remove the `_quietMeans` fixture.

### F4. Fixed-count mode is detected by the absence of a method on another class

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` treats "the `asynch` future has no `peekAtResult`" as the signal that this is a fixed-count acquisition. If anyone adds a `peekAtResult` to the generic task future, fixed-count frames would start being published as settled. Those frames all carry the same post-hoc timestamp (`driverSupportedFixedFrameAcquisition` stamps them with `now`), while `settleSpecs()` would still declare `inf` for them. `settleSpecs()` already uses the explicit condition.
- **Importance:** 2 — latent, with an obvious one-line fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** `arrived = self._future.peekAtResult() if self.fixedFrameCount is None else []`

### F5. If the DAQ result raises, the camera is left in the wrong run state

- **Where:** acq4/devices/Camera/Camera.py:764–791
- **Scope:** in-diff
- **Problem:** `getResult()` calls `DAQGenericTask.getResult()` first. Its camera clean-up (`_future.stop()`, then stopping or restarting the camera at lines 786–790) runs only if that call returns. This change adds new designed raise paths to that call: settled values disagree with the final data, or a listener holds the lock longer than 2 s. If one fires:
  - A camera that was idle before the task is left streaming.
  - A camera that `stop()` halted for a restart is never restarted.
  - The frame future is never stopped.

  `Manager.Task.stop()` catches the exception, and the later `storeResult()` call re-enters `getResult()` and fails the same way, so the camera is never restored.
- **Importance:** 2 — reachable only through an already-failing run, but it leaves hardware state wrong after a loud failure, and the fix is mechanical.
- **Action:** fix
- **Solutions:**
  - **F5.1** Move the camera restore block (and `_future.stop()`) into a `try/finally` around the DAQ-result and frame-collection part.

### F6. Frame lag is understated in the TaskRunner report

- **Where:** acq4/devices/Camera/Camera.py:818–829
- **Scope:** in-diff
- **Problem:** TaskRunner shows `updateInterval + delay` as the expected lag. In precise mode a frame settles only after its pulse's *falling* edge has settled, so its real lag also includes the exposure duration (and frame-arrival latency). The declared delay is only the exposure channel's delay, often 0 for a DI line. With a 100 ms exposure and 50 ms updates, the dock says about 50 ms while frames actually trail by about 150 ms or more. The `0.0` delay in timestamp mode likewise ignores transfer latency.
- **Importance:** 2 — informational display only.
- **Action:** fix
- **Solutions:**
  - **F6.1** Add the commanded exposure time (`camCmd['params'].get('exposure')`, when given) to the precise-mode delay, and reword the reason to "waits for each exposure pulse to end".

### F7. Per-run partial state is not reset when a task is re-executed

- **Where:** acq4/devices/Camera/Camera.py:629–632, 646 (`configure`)
- **Scope:** in-diff
- **Problem:** `resultObj`, `_resultComplete` and `_exposureEdges` are set only in `__init__`. `Manager.Task.execute()` supports re-running a Task: it resets its own per-run state and reconfigures every device task. This PR's own DAQ pieces reset per run (`ResultAccumulator.reset()`, NiDAQ `configure`). On a second run of the same CameraTask, `partialResult()` returns the previous run's completed result on every chunk. `getResult()` also returns it, which was already true of the old `resultObj` cache. No in-tree caller re-executes a camera task today.
- **Importance:** 2 — not reached in production, easy to make consistent with the DAQ side.
- **Action:** fix
- **Solutions:**
  - **F7.1** In `configure()`, before creating the frame future, reset `resultObj = None`, `_resultComplete = False` and `_exposureEdges = None`.
