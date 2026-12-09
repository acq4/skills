# Code-health review: acq4/devices/Camera/Camera.py

Change: `mini-rig` (175c16bf) .. `claude/partial-task-results` (8fe76c61), limited to `acq4/devices/Camera/Camera.py`. Lens: code health.

## What the change is for

A running camera task can now publish its result on DAQ reader threads. The published object is the same `CameraTaskResult` that `getResult()` later returns. While the task runs it holds only frames whose times are already final: every arrived frame when timing comes from camera timestamps, and when timing comes from the exposure channel, only frames whose exposure pulse has fully settled in the DAQ record. `getResult()` then completes that object in place.

## Requirement that forces the most complexity

**"The partial result is the final result"**: one object, filled in place, read at the same time from GUI and analysis threads. Before this change `CameraTaskResult` was built once with all of its frames, so its lazy caches were safe. Now it is a mutable object that several threads read. That needs a task-level `_partialLock` (acquired non-blocking on the reader thread), the result's recursive `lock` (`tryLock`, skipped when busy), a `_resultComplete` flag read without a lock, a `complete=` constructor mode, `_updatePartial` / `_finish` / `_isPrefixOf`, and cache invalidation (`_clearCaches`). The runner-up is **"settled means final" for frame timing**. It forces a second, incremental copy of `frameTimes()`'s decision about when it uses exposure timing and how it finds edges (`_preciseTimingApplies`, `_ExposureEdges`).

---

### F1. The settled-frame rule is a second copy of `frameTimes()`'s timing logic, kept in sync only by docstrings, and nothing checks that the copies agree

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 839–850 (`_settledFrameCount`), 865–903 (`_ExposureEdges`), versus 1037–1046 (on-edge detection and the triggerProtocol first-edge rule) and 1057–1065 (trigger-mode predicate) in `_computeFrameTimes`. Finish path: 775–785.
- **Scope:** in-diff
- **Problem:** For camera frames, the claim that settled values are final holds only if three things in `CameraTask` stay identical to their counterparts in `CameraTaskResult._computeFrameTimes`:
  - the "triggered and exposure recorded" predicate,
  - the int32 `diff > 0.5` on-edge rule,
  - the rule that sample 0 counts as an on-edge under triggerProtocol.

  The code ties them together only through docstrings ("True if CameraTaskResult.frameTimes() will take frame times from the exposure channel", "Uses CameraTaskResult.frameTimes()' edge rule"). A future edit to `frameTimes()` would make published frame times differ from the stored ones without any error. Examples: a threshold for an analog exposure line, debouncing, or handling a missed first edge. Unlike the DAQ path (`ResultAccumulator._finish` compares settled values bit for bit and raises, resultAccumulator.py:206), `CameraTask.getResult()` only checks that the frame objects are a prefix. It never checks that the times consumers already read from a partial match the final `frameTimes()`, so a disagreement would not fail loudly. The only safeguard is `test_partial_frame_times_are_final_times` (tests/test_camera_partial_results.py:259), and it uses clean synthetic square pulses.
- **Importance:** 4. This duplication is the camera's whole correctness guarantee, and nothing in production code fails if the two copies drift apart.
- **Action:** fix
- **Solutions:**
  - **F1.1** Give the rule one home. Use one predicate for "uses exposure timing", e.g. a function of `camCmd`, in both `_preciseTimingApplies` and `_computeFrameTimes`. Use one on-edge scanner: `_computeFrameTimes` can run `_ExposureEdges` over the whole row and read its on-edge indices instead of its own `argwhere(exd > 0.5)` and first-sample rule.
  - **F1.2** If the code stays duplicated, make drift fail loudly. In `getResult()`, check that the final `frameTimes()[:n]` equals the on-edge times that `_exposureEdges` saw for the last published settled count `n`, and log and raise as `ResultAccumulator._fail` does.

### F2. `_ExposureEdges` misstates what `frameTimes()` does, and its falling-edge requirement has no stated reason

- **Where:** acq4/devices/Camera/Camera.py:866–871 (class docstring), 879, 895–897, 901–903 (`_lastOff`, `completePulses`), 1048–1055 (frameTimes' actual off rule). The same claim appears in the test oracle docstring at acq4/devices/Camera/tests/test_camera_partial_results.py:31–32.
- **Scope:** in-diff
- **Problem:** The docstring says it uses frameTimes' edge rule, "an off-edge, less by more than 0.5". `frameTimes()` actually uses `np.argwhere(exd < 0.5)`, which matches every sample that did not rise, and feeds the result only to `txLen` / `expLen`, which are never used. `frameTimes()` has no idea of a "complete pulse". The rule that a frame settles only after its falling edge belongs to this class alone. It is also stricter than finality needs. Lines 1065–1071 set `times[i] = onTimes[i]` for every frame that has an on-edge, so a frame's time is final as soon as its on-edge has settled. I derived this by reading the code: I could not run it, because the available Python envs lack `gentletask`. The falling-edge wait adds `_lastOff` state and about one exposure of extra lag. That extra lag is missing from the `SettleSpec` the task declares for frames (line 826 uses only the exposure channel's delay), so TaskRunner's "expected lag" report understates it. Under this repo's own rule, an unsound comment is worse than none: the next maintainer will either keep the falling-edge wait as if `frameTimes()` needed it, or "fix" `frameTimes()` to match the docstring.
- **Importance:** 3. The docstring is wrong today, and it describes the very rule F1 says must stay in sync.
- **Action:** fix
- **Solutions:**
  - **F2.1** Rewrite the docstrings. Only the on-edge rule (and the sample-0 rule) is shared with `frameTimes()`. Waiting for the falling edge is an extra margin, and the docstring should give its reason. Fold that margin into the frames `SettleSpec` delay.
  - **F2.2** If there is no reason for the margin, settle on on-edges alone (`completePulses` → `len(self._onEdges)`), drop `_lastOff`, and update the oracle in the test.

### F3. `getResult()`'s "frames do not extend the partial" fallback cannot happen, and it contradicts the loud-failure contract

- **Where:** acq4/devices/Camera/Camera.py:775–785 (warning, then a new object), 949–952 (`_isPrefixOf`), 765 (getResult docstring). Compare acq4/devices/DAQGeneric/resultAccumulator.py:173–175 (`_fail`). Test: acq4/devices/Camera/tests/test_camera_partial_results.py:310–317.
- **Scope:** in-diff
- **Problem:**
  - The branch can't be reached with the real futures. `FrameAcquisitionFuture` only appends to `_frames`, `peekAtResult()` returns a copy of that list's current prefix, and every `resolve` passes the same list (Camera.py:1323–1368). Fixed-count tasks publish no frames. The only test of the branch reaches it by overwriting `future._frames`.
  - If it ever ran, it would do the opposite of what the PR promises ("logs and raises instead of returning a different object") and of what the sibling DAQ path does (`_fail` raises `RuntimeError`).
  - Consumers that kept the published object would hold a result that never completes (`isComplete()` stays False).
  - The `getResult` docstring ("the object partialResult() returned, if any") would also be false.
  - The net effect is a third failure policy for maintainers to learn, plus code and a test that exist only to support it.
- **Importance:** 3. The inconsistency sits in a contract the PR advertises, even though today it is dead code.
- **Action:** fix
- **Solutions:**
  - **F3.1** Delete the branch, `_isPrefixOf` and its test, and rely on the future's append-only construction. Say so in one line at `peekAtResult()` if that guarantee is worth recording.
  - **F3.2** Or keep the guard but make it fail the way the DAQ path does (log an error and raise).

### F4. For the camera, the identity contract costs a mutable, two-lock result object and buys nothing technically

- **Where:** acq4/devices/Camera/Camera.py:629–632, 764–816, 913–961 (`complete=` flag, `_clearCaches`, `_updatePartial` with `tryLock`, `_finish`), 967–977 (`info()` reads without the lock)
- **Scope:** in-diff
- **Problem:**
  - Identity pays off for the DAQ result, which shares one big preallocated buffer. The camera has no such buffer: a frame list is a list of references, and every growth clears and rebuilds `asArray` / `asMetaArray` / `frameTimes` anyway. So the camera gets no incremental reuse from keeping one object.
  - What it gets instead is a threading protocol spread over two classes. `_partialLock` is a task-level lock acquired non-blocking. `result.lock` is recursive, and `_updatePartial` skips the update when it is busy. `_resultComplete` is read without a lock. `frames()` / `info()` / `daqResult()` don't lock at all, so a GUI-thread `info()` on a growing partial can report `preciseTiming: False` just because the cache was cleared.
  - No single place states which thread touches which field under which lock. The DAQ side puts the same job in one owner class (`ResultAccumulator`); the camera spreads it through `CameraTask`, which already juggles the camera restart logic.
  - Publishing an immutable `CameraTaskResult(frames[:n], daqResult)` per partial would remove most of this. TaskRunner's camera dock already keys on `(id(result), settled count)`. But this would break the cross-device promise in `DeviceTask.partialResult` / `TaskGui.handlePartialResult` ("the live object handleResult() will later receive").
- **Importance:** 3. This is the largest source of complexity in the file, but whether to change it is a contract decision, not a local fix.
- **Action:** ask_human
- **Solutions:**
  - **F4.1** Allow the camera to publish per-partial snapshots, document that exception in `DeviceTask.partialResult`, and delete `_updatePartial` / `_finish` / `_isPrefixOf` / `complete=` / `_resultComplete`.
  - **F4.2** Keep identity, but move the camera's settle and finish state (`_partialLock`, `_resultComplete`, `_exposureEdges`, completion) into one small owner like `ResultAccumulator`, with a single docstring stating the threading model.

### F5. `frameTimes()` still carries dead code that the new code mirrors and that the new tests have to silence

- **Where:** acq4/devices/Camera/Camera.py:1020–1023 (`try: … except: raise`), 1048–1055 (`offTimes` with the `< 0.5` rule, plus `txLen` / `expLen`, which are computed and never read), 1057–1063 (Normal-mode `pass` branch), 1082 (`if framePeriod is not None`, always true). Consequence: acq4/devices/Camera/tests/test_camera_partial_results.py:23–28 (autouse `_quietMeans` ignores every RuntimeWarning in the module, "frameTimes() takes means of empty slices for short traces").
- **Scope:** outside-diff (unchanged lines inside `_computeFrameTimes`, which this change re-indents and now calls on growing partials)
- **Problem:** This change makes `frameTimes()` the reference that `_ExposureEdges` must match (F1/F2). Its unused off-edge and mean computations are where the F2 docstring went wrong. They are also why `frameTimes()` emits "Mean of empty slice" warnings, which partials make more likely because traces are short early in a run. The tests respond by ignoring all RuntimeWarnings module-wide, which would also hide real warnings from the new incremental code. That goes against the "pristine test output" rule. A behavior-preserving `refactor:` commit before the feature would leave only the on-edge logic to mirror or share. Its only observable change is that the warnings disappear.
- **Importance:** 3. This is cheap cleanup inside a function the change already depends on, and it makes F1 and F2 simpler.
- **Action:** fix
- **Solutions:**
  - **F5.1** Land a `refactor:` commit first that drops `offTimes` / `txLen` / `expLen`, the `try/except: raise`, the no-op Normal branch and the always-true `framePeriod` guard. Then remove `_quietMeans`, or narrow it to the specific remaining source if one remains.

### F6. The camera's per-run result state is never reset, unlike the DAQ state it sits on

- **Where:** acq4/devices/Camera/Camera.py:629–632 (`resultObj`, `_resultComplete`, `_exposureEdges`, set only in `__init__`), 646 (`configure`). Compare acq4/devices/DAQGeneric/resultAccumulator.py:49–50 ("Discard the result for a new run"), which `DAQGenericTask.configure` calls.
- **Scope:** in-diff
- **Problem:** The DAQ result state resets itself in `configure()`. The camera's new state does not, and that state includes an incremental scanner with a sample position. If a `CameraTask` is ever configured a second time, its DAQ part produces a fresh result while `partialResult()` / `getResult()` return the previous run's completed object. Because `_resultComplete` stays set, `getResult()` would also skip the camera stop/restart. Not resetting `resultObj` predates this change, but the change adds more such state and introduces the opposite convention right next to it.
- **Importance:** 2. Nothing reconfigures a task today, but the fix is a few obvious lines.
- **Action:** fix
- **Solutions:**
  - **F6.1** Reset `resultObj`, `_resultComplete` and `_exposureEdges` at the top of `configure()`, as the accumulator does.

### F7. `partialResult()` decides whether frames can arrive by duck typing, while the rest of the class uses `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:809–811 (`getattr(self._future, "peekAtResult", None)`), compared with 821–822 (`settleSpecs`), 701, 711, 730 (configure/start)
- **Scope:** in-diff
- **Problem:** Within one class there are two tests for the same condition, fixed-count versus streaming. If someone gives the `asynch` future a `peekAtResult`, or wraps `FrameAcquisitionFuture` in something that lacks one, `partialResult()` and `settleSpecs()` would quietly disagree about whether frames update.
- **Importance:** 2. The fix is easy and obvious.
- **Action:** fix
- **Solutions:**
  - **F7.1** Use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`.

### F8. `validFrames` adds a permanent, always-redundant key to every stored camera file

- **Where:** acq4/devices/Camera/Camera.py:967–977 (`info()`), which `asMetaArray()` (998) and `storeResult()` (855) write to disk
- **Scope:** in-diff
- **Problem:** A camera result only ever holds settled frames, so `validFrames` always equals the length of the Time axis, in partial and final results alike. The DAQ's `validSamples` can differ from the preallocated length, and the PR keeps it for a possible early stop later. `validFrames` can never carry information. It still becomes part of the on-disk format, and a dict documented as "meta-info for the first frame" gains a whole-record field.
- **Importance:** 2. It costs nothing now, but it is a format commitment made only for symmetry.
- **Action:** ask_human
- **Solutions:**
  - **F8.1** Drop `validFrames` and let readers use the frame axis length.
  - **F8.2** Or keep it for symmetry, and say in `info()`'s docstring that it always equals the number of frames.

---

Note: I could not run the tests because none of the available Python environments (`acq4`, `acq4-314`, `acq4-torch`) can import `gentletask`. The claims above come from reading the code at 8fe76c61.
