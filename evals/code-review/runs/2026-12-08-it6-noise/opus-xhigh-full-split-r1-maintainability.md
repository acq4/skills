# Maintainability review: acq4/devices/Camera/Camera.py

Change: `mini-rig` 175c16bf4865ef90eb7ad8f97aedd5739e20091d .. `claude/partial-task-results` 8fe76c61063b6a874f7cd31ecf585bdf91723002, limited to `acq4/devices/Camera/Camera.py`. Lens: maintainability (misleading names and comments, silent fallbacks, dead code). Line numbers are at head.

### F1. Docstrings promise getResult() returns the partial object, but a tested path quietly swaps in a new one

- **Where:** acq4/devices/Camera/Camera.py:765, 774–785, 906–911; contract at acq4/devices/Device.py:323–329
- **Scope:** in-diff
- **Problem:** `getResult()` says it returns "the object partialResult() returned, if any". The `CameraTaskResult` class docstring says "getResult() completes the same object", and `DeviceTask.partialResult()` promises "the object getResult() will return". But when `_isPrefixOf(frames)` fails, lines 776–782 log one warning, build a new `CameraTaskResult`, and return that instead. The old partial object is never marked complete, so `isComplete()` on it stays False forever. Nothing goes into the result's info or `Task.partialResultErrors`. `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` pins this behaviour down. The stated intent ("getResult() logs and raises instead of returning a different object") and the DAQ path (`ResultAccumulator._fail` logs an error and raises `RuntimeError`) both do the opposite. Someone who trusts the docstrings will write a consumer that keeps the partial reference and waits for it to complete, or that keys on identity. That consumer then hangs or shows stale frames, and the only clue is a warning-level log line that the stored data doesn't reflect. The camera is the one device where a partial/final disagreement gets papered over, and nothing in the code says so.
- **Importance:** 3 — the documented contract is false on a path the tests deliberately keep, and it contradicts the PR's own loud-failure rule. The path is probably rare in practice, because the partial frames come from the same list.
- **Action:** fix
- **Solutions:**
  - **F1.1** Fail the way `ResultAccumulator` does: log at error level and raise `RuntimeError` when the final frames do not extend the partial. Update the test to expect the raise. The docstrings then become true.
  - **F1.2** If substituting a new object is intended, say so in the `getResult()` and `CameraTaskResult` docstrings. Also record the event somewhere durable (for example a flag in `info()` or an entry in the parent task's `partialResultErrors`), so it leaves more than one log line.

### F2. `_ExposureEdges` says it uses frameTimes()' edge rule, but its off-edge rule exists only in this class

- **Where:** acq4/devices/Camera/Camera.py:865–903 (docstring 866–871, `completePulses` 901–903); frameTimes edge code 1041, 1048–1055; trigger condition restated at 831–837 vs 1030, 1057–1063
- **Scope:** in-diff
- **Problem:** The docstring says the class "Uses CameraTaskResult.frameTimes()' edge rule: ... (an off-edge, less by more than 0.5)". Only the on-edge half is true. `frameTimes()` finds off-edges with `exd < 0.5` (line 1048), which matches every sample that did not rise, not just falling edges. Those off-times feed only `txLen`/`expLen` (1052, 1055), which are never used. So `frameTimes()` has no notion of a "complete pulse". The rule that a frame settles only after its pulse's falling edge belongs to `_ExposureEdges` alone, and no reason is given for it (frame times come from on-edges only). `_preciseTimingApplies()` restates `frameTimes()`'s trigger condition by hand (831–837 vs 1057–1063). Its docstring asserts the two agree, but they check different sources: `bufferedChannels` vs `daqResult.hasColumn`. The cost to the next reader: someone who trusts the docstring looks in `frameTimes()` for the falling-edge rule and doesn't find it. They might also "fix" `frameTimes()`'s `< 0.5` for consistency, or simplify `completePulses` to count on-edges, without knowing which rule is load-bearing. Or they change the trigger condition in one place only. This is the rule behind "settled means final" for cameras. The test helper `completePulses` in test_camera_partial_results.py repeats the same claim, so the tests don't correct the impression either.
- **Importance:** 3 — a false statement about the core camera settling rule, and three hand-synchronised copies of one rule tied together only by docstrings.
- **Action:** fix
- **Solutions:**
  - **F2.1** Make the docstring accurate: on-edges match `frameTimes()`; off-edges (a drop of more than 0.5) and the "complete pulse" requirement are this class's own rule. Add one line on why a falling edge is required.
  - **F2.2** Delete the dead `offTimes`/`txLen`/`expLen` lines in `_computeFrameTimes()` (1048–1055). That leaves one off-edge rule in the file.
  - **F2.3** Pull the "camera was triggered" predicate into one helper that both `_preciseTimingApplies()` and `_computeFrameTimes()` call.

### F3. partialResult() docstring implies a camera task with no DAQ channels of its own gets no partials

- **Where:** acq4/devices/Camera/Camera.py:794–798
- **Scope:** in-diff
- **Problem:** "Called on DAQ reader threads, so there are no partials unless the task records buffered DAQ channels." In this docstring, "the task" reads as this `CameraTask`. But partials are driven by any NiDAQ task in the parent `Task` (acq4/devices/NiDAQ/nidaq.py:292 calls `parentTask().emitPartialResults()`). A camera with no exposure or trigger channels does publish partials when another device, such as a clamp, records. `test_no_daq_channels_settles_every_arrived_frame` relies on exactly that. A reader would wrongly conclude that such a camera never shows live frames, and might skip handling that case.
- **Importance:** 2 — misleading, with an easy wording fix.
- **Action:** fix
- **Solutions:**
  - **F3.1** Reword: "there are no partials unless some device in the parent Task records buffered DAQ channels".

### F4. Fixed-count mode is detected by probing the future for `peekAtResult`, not from `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:809–811; compare 821
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` stands in for "this is a fixed-frame-count acquisition". `settleSpecs()` tests the same fact with `self.fixedFrameCount is not None`. The comment helps, but the behaviour now depends on which methods the `asynch(...)` future happens to lack. If someone adds `peekAtResult` to that future type, or wraps `FrameAcquisitionFuture`, fixed-count tasks silently start publishing frames while `settleSpecs()` still reports them as never updating. The reader has to know two unrelated types to see that both checks mean the same thing.
- **Importance:** 2 — a hidden type dispatch for a fact the task already holds; the fix is easy.
- **Action:** fix
- **Solutions:**
  - **F4.1** Branch on `self.fixedFrameCount is None` (call `self._future.peekAtResult()`, else `[]`), the same way `settleSpecs()` does.

### F5. info()'s 'preciseTiming' is a cache that `_clearCaches()` resets to False, which the docstring doesn't say

- **Where:** acq4/devices/Camera/Camera.py:927–931, 967–977
- **Scope:** in-diff
- **Problem:** The expanded `info()` docstring says it "Adds 'preciseTiming'". The value is `self._frameTimesPrecise`, which is only correct after `frameTimes()` has run since the last cache clear. `_clearCaches()` now sets it back to False every time the settled frames grow and again in `_finish()`. So `info()['preciseTiming']` on a partial, or on the final result before `frameTimes()`/`asMetaArray()`, reports False for a triggered acquisition that will turn out precise. `storeResult()` happens to call `asMetaArray()` first, so stored data is right. A consumer reading `info()` directly would take the False at face value. Before this change, only a fresh final result had this behaviour; partials add more places where the value is wrong.
- **Importance:** 2 — the docstring was edited in this change and states more than the code guarantees.
- **Action:** fix
- **Solutions:**
  - **F5.1** Say in the docstring that 'preciseTiming' reflects the last `frameTimes()` computation. Computing it inside `info()` would break the legacy-oracle call-order tests.

### F6. Skipped partial updates leave no trace, and partialResult()'s docstring doesn't mention its skip

- **Where:** acq4/devices/Camera/Camera.py:802–803, 933–936
- **Scope:** in-diff
- **Problem:** `partialResult()` returns the stale object without updating when `_partialLock` is busy, and `_updatePartial()` returns early when `result.lock` is held (for example by a consumer computing `asMetaArray()` on the partial). Both are benign, because state is cumulative and the next chunk catches up. `_updatePartial()` documents its skip; `partialResult()` does not. Someone debugging why the camera's settled count lags the DAQ curve has no counter or log to look at.
- **Importance:** 1 — intended, tested ("update skipped, not lost"), and harmless. Worth knowing, not worth changing.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Add "Returns without updating if another thread is updating it" to the `partialResult()` docstring.
