# Review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: combined (correctness + code health). Scope: `acq4/devices/Camera/Camera.py` only; surrounding code (ResultAccumulator, Manager.Task partial emission, FrameAcquisitionFuture, Camera tests) was read for context. The test suite could not be run here: pytest-qt fails at configure time (`module 'PyQt5' has no attribute 'QtCore'`), so I reviewed it statically, with one numpy check for F5.

Overall: the camera settlement logic is correct for the cases traced. Settled frame times equal the final times because on-edges in the settled prefix never change, the unsettled tail of the DAQ buffer is zero-filled, which cannot create a rising edge, and partial frames are capped at complete pulses, so they never reach the extrapolation branch. The tests cover this well (`test_partial_frame_times_are_final_times`, the chunk-straddling and no-rescan tests). The findings below are mostly about how the guarantee is maintained, not about current wrong output.

### F1. The "frame times come from the exposure channel" rule now exists in two hand-synced copies

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 1057–1065 (`_computeFrameTimes` trigger-mode branch), 839–850 (`_settledFrameCount`), 818–829 (`settleSpecs`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies()` restates the condition `_computeFrameTimes()` uses to decide whether it overwrites camera timestamps with exposure on-times (`triggerMode != "Normal" or triggerProtocol`, plus an exposure column). Its docstring says it is "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel", but nothing ties the two together. If the condition in `_computeFrameTimes` changes, for example someone fills in the `pass` placeholder at 1060–1063 that guesses Normal-mode times from exposure, then `_settledFrameCount` keeps settling every arrived frame on camera timestamps while the final result rewrites those times. Published settled values would then differ from the final ones. That is exactly the "settled means final" promise, and the camera `getResult()` does not check times, so the break would be silent. Whoever next touches frame timing pays for this.
- **Importance:** 3 — the correctness of partial camera results depends on a coincidence between two distant conditions.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the predicate into one function (e.g. a module-level `_usesExposureTiming(camCmd, hasExposure)`). Call it from both `_computeFrameTimes` and `_preciseTimingApplies`.
  - **F1.2** Or add a test that changes `triggerMode`/`triggerProtocol` and asserts `_preciseTimingApplies()` agrees with the `precise` flag `frameTimes()` returns on the final result.

### F2. `_ExposureEdges` reimplements frameTimes' edge detection, and its docstring misstates the rule it claims to copy

- **Where:** acq4/devices/Camera/Camera.py:865–903 (esp. docstring 868–870), 1036–1049
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` is a second, incremental implementation of the on-edge detection in `_computeFrameTimes`: the int32 cast, the `> 0.5` rise, the `+1` index offset, and the `triggerProtocol`/sample-0 special case. Its docstring says it "Uses CameraTaskResult.frameTimes()' edge rule", with off-edges defined as "less by more than 0.5". But frameTimes uses `exd < 0.5` (line 1048), which matches almost every sample. That is a pre-existing bug, harmless only because `offTimes` feeds the unused `txLen`/`expLen`. So the docstring states something false about distant code. A maintainer who "aligns" the two will either break `completePulses()` or start trusting garbage `offTimes`. Because there are two copies, any change to on-edge detection must be made identically in both places, or settled frame times diverge from final ones (see F1 for the same failure mode).
- **Importance:** 3 — duplicated core logic with a misleading claim about its twin, on the path the PR's main guarantee depends on.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` get its on-edge indices from `_ExposureEdges` too. Run one instance over the whole exposure row, or reuse the task's instance once the row is fully settled. That leaves one edge rule.
  - **F2.2** At minimum, fix the docstring to say that only the on-edge rule is shared and that off-edges here are true falling edges.

### F3. Premise: bundling frame times into frame settlement forces frames to wait on exposure data

- **Where:** acq4/devices/Camera/Camera.py:818–850, 865–903, 906–911
- **Scope:** in-diff
- **Problem:** A frame's pixel data is final as soon as it arrives. Only its time can change, and only in triggered/precise mode. Because `'frames'` is a single settlement component that covers both pixels and times, the camera has to hold frames back until the DAQ exposure channel has settled past each pulse's falling edge. That requirement accounts for most of the new machinery here: `_ExposureEdges`, `_preciseTimingApplies` (F1), `_settledFrameCount`, and the exposure-delay passthrough in `settleSpecs`. The only in-tree consumer, the camera dock, shows the newest frame's image and never reads its time, yet it still lags by the exposure channel's settle delay plus one chunk. Splitting the components, e.g. `'frames'` settled on arrival and `'frameTimes'` settled by exposure, would let the dock show frames immediately. Only time-sensitive consumers would wait. The duplication in F1/F2 would shrink to the times path alone.
- **Importance:** 3 — this premise drives most of the complexity in this file's change and adds avoidable display latency. Changing it is a design decision.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Split settlement into `'frames'` (on arrival) and `'frameTimes'` (exposure-gated), and have `frameTimes()` return only settled times while running.
  - **F3.2** Keep the current contract, and document in `CameraTaskResult`'s docstring that frames are held back for timing finality, so dock lag is not mistaken for a bug.

### F4. A final frame list that does not extend the partial silently swaps the result object, unlike the DAQ path

- **Where:** acq4/devices/Camera/Camera.py:775–785, 949–961
- **Scope:** in-diff
- **Problem:** The stated intent says that if settled data disagrees with the final data, `getResult()` "logs and raises instead of returning a different object". `ResultAccumulator._finish` does exactly that, and it also bounds its wait for the result lock with `_FINISH_LOCK_TIMEOUT`. The camera path instead logs a warning and returns a new `CameraTaskResult`. Any programmatic consumer that kept the partial object then holds one that never becomes `isComplete()`, and nothing fails loudly. `_finish` also takes `self.lock` with no timeout, so a consumer holding the result lock blocks `getResult()` indefinitely, where the DAQ path would raise. With the current `FrameAcquisitionFuture`, frames are append-only and fixed-count partials are empty, so the branch is effectively unreachable. That makes it defensive code whose policy contradicts the PR's own rule, and a test locks that policy in (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`).
- **Importance:** 3 — inconsistent failure policy across devices on the PR's central invariant, which surprises anyone relying on "the partial result is the final result".
- **Action:** ask_human
- **Solutions:**
  - **F4.1** Match the DAQ policy: log and raise `RuntimeError` when the frames are not a prefix, and acquire `self.lock` in `_finish` with a timeout.
  - **F4.2** Or, since the case cannot occur with the current future, drop the branch and its test and call `_finish` unconditionally.

### F5. Early partials routinely hit numpy RuntimeWarnings in `frameTimes()`

- **Where:** acq4/devices/Camera/Camera.py:1052–1055, 1074–1077
- **Scope:** outside-diff (pre-existing lines, made routine by this change)
- **Problem:** In precise mode, a partial whose settled exposure prefix holds exactly one on-edge does two things. `expLen` takes the mean of an empty slice, and with one frame `framePeriod = (times[-1]-times[0])/(len(times)-1)` divides 0 by 0. Both emit RuntimeWarnings (checked: "Mean of empty slice", "invalid value encountered in scalar divide"). Before this change, only a single-frame final acquisition reached these lines. Now the first partial of any slow triggered acquisition does, whenever an analysis module or test calls `frameTimes()`/`asMetaArray()` on it. The results are unaffected because neither value is used for settled frames, but logs and test output get noisy. `txLen`/`expLen` are dead computations.
- **Importance:** 2 — noise rather than wrong data, but it breaks pristine test/log output and has an easy fix.
- **Action:** fix
- **Solutions:**
  - **F5.1** Delete the unused `txLen`/`expLen` lines, and compute `framePeriod` only when `len(onTimes) < len(times)` (the only case where it is used).

### F6. `partialResult()` docstring is wrong about when camera partials happen

- **Where:** acq4/devices/Camera/Camera.py:794–798
- **Scope:** in-diff
- **Problem:** The docstring says "there are no partials unless the task records buffered DAQ channels". `Manager.Task._emitPartialResults` calls every device task's `partialResult()` whenever any DAQ device in the Task emits a chunk. So a camera with no DAQ channels of its own still gets partials, which `test_no_daq_channels_settles_every_arrived_frame` exercises. A reader would wrongly conclude that the no-DAQ branch of `_settledFrameCount` is dead.
- **Importance:** 2 — a misleading comment about cross-module behaviour, easy fix.
- **Action:** fix
- **Solutions:**
  - **F6.1** Reword: "Called on a DAQ reader thread whenever any DAQ device in the task delivers a chunk."

### F7. Fixed-count mode is detected by duck-typing the future instead of `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:809–811 (vs 821)
- **Scope:** in-diff
- **Problem:** `partialResult()` decides "no frames until the end" with `getattr(self._future, "peekAtResult", None)`, while `settleSpecs()` makes the same decision with `self.fixedFrameCount is not None`. These are two encodings of one fact. If the fixed-count path ever returns a `FrameAcquisitionFuture` (which has `peekAtResult`), partials start publishing fixed-count frames while `settleSpecs` still reports them as never settling. Swapping in any other future type changes behaviour silently.
- **Importance:** 2 — minor drift risk; the fix is a one-liner.
- **Action:** fix
- **Solutions:**
  - **F7.1** Use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`.

### F8. Per-run partial state is not reset when a task is re-executed

- **Where:** acq4/devices/Camera/Camera.py:629–632, 646–717
- **Scope:** outside-diff (`configure` unchanged; `resultObj` caching is pre-existing)
- **Problem:** `Manager.Task.execute()` can run a task again: it reconfigures devices and resets `self.result`, and `DAQGenericTask.configure()` calls `self._resultAcc.reset()` for that reason. `CameraTask` never resets `resultObj`, `_resultComplete` or the new `_exposureEdges`. On a second run, `partialResult()` and `getResult()` return run 1's completed object, and `_exposureEdges` has already scanned the whole row. The stale `resultObj` was already there before this change. The change adds two more fields with the same problem and diverges from the DAQ sibling. No in-tree caller re-executes a camera task, as far as I found.
- **Importance:** 2 — latent, and mostly pre-existing.
- **Action:** log_friction
- **Solutions:**
  - **F8.1** Reset `resultObj`, `_resultComplete` and `_exposureEdges` at the top of `CameraTask.configure()`, alongside the DAQ accumulator reset.
