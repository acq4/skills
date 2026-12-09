# Maintainability review: acq4/devices/Camera/Camera.py

Range reviewed: `175c16bf4865ef90eb7ad8f97aedd5739e20091d..8fe76c61063b6a874f7cd31ecf585bdf91723002`, limited to `acq4/devices/Camera/Camera.py`. The local `mini-rig` branch has moved on to `0aac326b`. I reviewed against the base commit given in the dispatch, which is also the merge-base with head.

### F1. settleSpecs() tells the TaskRunner report that frames update live even when nothing in the task produces partials

- **Where:** acq4/devices/Camera/Camera.py:818–829, 793–798
- **Scope:** in-diff
- **Problem:** Only NiDAQ chunk handlers drive partials (`nidaq.py` `_onChunk` → `parentTask().emitPartialResults()`). So a task where no device records buffered DAQ input never produces a camera partial. A camera-only task with no `channels` is one example. In that setup, settleSpecs() still returns `frames: SettleSpec(0.0, "camera timestamps")`. Because `spec.updates` is True, `partialUpdateReport` returns `''` and the red `!` button stays hidden. The user sets "Update every" and nothing happens. The one diagnostic built to list components that won't update says everything is fine, and nothing is logged for whoever debugs it later. The partialResult() docstring makes this worse. It says "there are no partials unless the task records buffered DAQ channels", and inside `CameraTask` "the task" reads as the camera's own channels. In fact it means the parent Manager task: a camera with no DAQ channels of its own does get partials when another device's DAQ reads drive them (`test_no_daq_channels_settles_every_arrived_frame`). A maintainer would wrongly assume the camera's own exposure channel is what enables partials.
- **Importance:** 3. In a plausible configuration, the in-product report contradicts the PR's own stated limit and gives no sign that anything is wrong.
- **Action:** ask_human. CameraTask alone cannot see whether the parent task has DAQ inputs, so the fix may belong in Manager/TaskRunner.
- **Solutions:**
  - **F1.1** When no device task has buffered DAQ input channels, have `Manager.Task.settleSpecs()` (or the TaskRunner report) mark every component `math.inf` with a reason such as "no DAQ input in this task drives updates".
  - **F1.2** Reword the partialResult() docstring to name the parent Task, e.g. "no partials unless some device in the parent Task records buffered DAQ input".

### F2. _ExposureEdges says it uses frameTimes()'s edge rule, but its off-edge rule (the part that decides settlement) is not frameTimes()'s

- **Where:** acq4/devices/Camera/Camera.py:865–903 (docstring 868–870, completePulses 901–903), 839–851 (`_settledFrameCount` docstring), 1046–1055 (frameTimes off-edges)
- **Scope:** in-diff
- **Problem:**
  - **The two rules differ.** The class docstring says it "Uses CameraTaskResult.frameTimes()' edge rule … (an off-edge, less by more than 0.5)". frameTimes() actually uses `exd < 0.5`, which matches every non-rising sample. Its `offTimes` only feed `txLen`/`expLen`, and those are never used.
  - **The extra wait has no stated reason.** frameTimes() derives frame times from on-edges only, so a frame's time is final once its on-edge has settled. Requiring the falling edge to settle as well (`completePulses`, tested by `test_pulse_straddling_chunk_boundary_settles_on_its_falling_edge`) is a separate, deliberate delay, and nothing says why. `_settledFrameCount` says it returns frames that "have final times", but what it computes is "frames whose exposure pulse has ended in settled data".
  - **How a maintainer goes wrong.** Someone comparing the two will either "fix" `_ExposureEdges` to frameTimes()'s `< 0.5`, or conclude that frame times depend on the falling edge. The first makes `_lastOff` the last non-rising sample, so frames settle on on-edges alone and the tested behaviour breaks. The second is false.
  - **The coupling only points one way.** `_ExposureEdges` and `_preciseTimingApplies` both say they mirror frameTimes(), but frameTimes() has no pointer back. getResult() checks frame identity only, not that settled frame times match the final ones. If someone later edits frameTimes()'s edge or trigger rule, only `test_partial_frame_times_are_final_times` stands between that edit and settled frames whose times disagree with the final ones.
- **Importance:** 3. This docstring is the only written explanation of the camera settlement rule, and it is wrong about the half that decides settlement.
- **Action:** fix
- **Solutions:**
  - **F2.1** Describe what the class actually does: on-edges follow frameTimes()'s rule, and a pulse counts as complete once a drop of more than 0.5 follows it in settled data. State why the falling edge is required, or drop that requirement if on-edges alone are enough.
  - **F2.2** Add a one-line comment in `_computeFrameTimes` that names `_ExposureEdges` and `_preciseTimingApplies` as the partial-settlement mirror of its edge and trigger rules.

### F3. getResult()'s docstring promises the partial object, but one branch returns a different object with only a warning

- **Where:** acq4/devices/Camera/Camera.py:764–790 (docstring 765, branch 775–782)
- **Scope:** in-diff
- **Problem:** The docstring says: "Return the completed CameraTaskResult: the object partialResult() returned, if any." But if the final frames do not extend the partial ones, getResult() logs a warning and returns a new object. The published partial is never completed: `isComplete()` stays False and its settlement is frozen. The rest of the change does the opposite: `ResultAccumulator.getResult()` logs an error and raises `RuntimeError` rather than return a different object, and the PR text says getResult() "logs and raises instead of returning a different object". A consumer holding the partial (an analysis module or a programmatic handler) that waits for `isComplete()` would wait forever. A maintainer who goes by the docstring or by the DAQ policy would not expect this. With `FrameAcquisitionFuture` (whose `_frames` is append-only) the branch is effectively unreachable today, so the cost is mostly to the reader's mental model rather than to runtime behaviour.
- **Importance:** 3. The written contract and the project-wide failure policy both disagree with this branch.
- **Action:** fix
- **Solutions:**
  - **F3.1** Log an error and raise in this branch, as `ResultAccumulator._fail` does. Update `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` to match.
  - **F3.2** Keep the fallback, but say in the docstring that this case returns a new object, and why the camera departs from the DAQ policy.

### F4. info()['preciseTiming'] reads False until frameTimes() has run, and the change now resets it on every partial update and in _finish()

- **Where:** acq4/devices/Camera/Camera.py:967–977, 927–931
- **Scope:** in-diff
- **Problem:** info() reports `self._frameTimesPrecise`, which only frameTimes() sets. `_clearCaches()` resets it to False, and that now runs on every partial update that adds frames and in `_finish()`. So in precise mode, calling `info()` on a partial or final result before `asMetaArray()`/`frameTimes()` returns `preciseTiming: False`. `storeResult()` and `asMetaArray()` happen to call frameTimes() first, so stored data is correct. Still, the updated docstring lists `preciseTiming` as a plain fact and gives no warning that it depends on call order. Someone reading `info()` from a partial handler would conclude timing is imprecise. The hazard existed before; this change makes it happen more often.
- **Importance:** 2. It is minor, and the fix is easy.
- **Action:** fix
- **Solutions:**
  - **F4.1** Have info() call `self.frameTimes()` under `self.lock` before it reads `_frameTimesPrecise`.

### F5. __init__ repeats _clearCaches()'s field list

- **Where:** acq4/devices/Camera/Camera.py:913–925, 927–931
- **Scope:** in-diff
- **Problem:** The same four cache fields are reset in both `__init__` and `_clearCaches()`. Suppose someone later adds a cache only in `__init__`. It would survive partial updates and `_finish()`, and the final result would serve partial-era data. The "settled equals final" claim makes that kind of bug hard to suspect.
- **Importance:** 2. It is minor, and the fix is obvious.
- **Action:** fix
- **Solutions:**
  - **F5.1** Replace the four assignments in `__init__` with `self._clearCaches()`.
