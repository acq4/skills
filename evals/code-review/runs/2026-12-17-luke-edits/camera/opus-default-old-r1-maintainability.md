# Maintainability review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: maintainability. Line numbers refer to the head version of `acq4/devices/Camera/Camera.py`.

### F1. Camera `getResult()` quietly hands back a different object when the final frames disagree with the partial, contrary to the stated "loud failures" contract

- **Where:** acq4/devices/Camera/Camera.py:775–785, 954–961; compare acq4/devices/DAQGeneric/resultAccumulator.py:160–195; acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** The stated intent says: "If settled values, layout or dtype disagree with the final data, or a chunk listener holds the result too long, `getResult()` logs and raises instead of returning a different object." `ResultAccumulator.getResult()` does that: it logs an error and raises `RuntimeError`, and gives up on its lock after `_FINISH_LOCK_TIMEOUT`. `CameraTask.getResult()` does the opposite. When the final frames do not extend the published ones, it logs a *warning* and builds a new `CameraTaskResult`. A test pins that behaviour (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`). Every partial-result handler, dock or analysis module that kept the partial object (which the intent says "*is* the final result") now holds an object that never completes: `isComplete()` stays False and `frames()` stays short, with only a log warning to explain it. `_finish()` also waits on `result.lock` with no timeout (`with self.lock:`), so a listener holding the camera result blocks `getResult()` forever instead of raising. Someone debugging "my camera dock never got the final frames" or "the task hangs in getResult" will read the PR description, expect the DAQ behaviour, and look in the wrong place. AGENTS.md also asks that failures not be turned into a plausible-looking substitute result.
- **Importance:** 4 — breaks the change's own stated contract in the one device that differs, and does it without raising.
- **Action:** fix
- **Solutions:**
  - **F1.1** Match `ResultAccumulator`: log an error and raise `RuntimeError` when `_isPrefixOf()` fails. Take `result.lock` in `_finish()` with the same timeout and raise if it expires. Change the test to expect the raise.
  - **F1.2** If the camera is meant to differ, weaken the contract instead. State in the PR description and in the `getResult()` docstring that the camera replaces the object on mismatch. Complete (or mark abandoned) the orphaned partial so that its holders can tell it was superseded.

### F2. Partial settlement copies `frameTimes()` logic in two places with no shared code, and the comment claiming they match is wrong

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 865–903 (`_ExposureEdges`), 1036–1059 (`_computeFrameTimes`); acq4/devices/Camera/tests/test_camera_partial_results.py:31–43
- **Scope:** in-diff
- **Problem:** A frame counts as settled only if the partial code predicts what `frameTimes()` will do. That prediction is a second copy of `frameTimes()`'s rules, kept in two places:
  - `_preciseTimingApplies()` re-derives the trigger condition from `frameTimes()` (`triggerMode != "Normal" or triggerProtocol`, plus the exposure channel being present).
  - `_ExposureEdges` re-implements the rising-edge rule and the `startsHigh` special case.

  `frameTimes()` does not call either one and has no comment pointing at them. Whoever next changes how frame times are derived (threshold, trigger modes, the first-edge rule) will edit `_computeFrameTimes` alone, and partial frames will then be counted as settled under a different rule. `test_partial_frame_times_are_final_times` only covers the `PRECISE` configuration, so it will not catch every such change. The `_ExposureEdges` docstring makes this worse. It says the class "uses CameraTaskResult.frameTimes()' edge rule: … an off-edge, less by more than 0.5". `frameTimes()` actually uses `exd < 0.5` (line 1048), and uses its off-times only for `txLen`/`expLen`, which are never read. The test helper's docstring ("Pulses … that frameTimes() would see as complete") repeats the same false claim. A reader who checks the two against each other will find they disagree and won't know which one is authoritative.
- **Importance:** 3 — correctness of the settled frame count depends on two copies staying in sync, with nothing pointing from one to the other.
- **Action:** fix
- **Solutions:**
  - **F2.1** Move the trigger predicate and the on-edge detection into helpers shared by `_computeFrameTimes()` and the partial path. For example, `frameTimes()` could call `self._task._preciseTimingApplies()`, and both could use one edge function.
  - **F2.2** At minimum, add a comment in `_computeFrameTimes()` naming `_preciseTimingApplies` and `_ExposureEdges` as copies that must change with it. Correct both docstrings: the off-edge rule belongs to `_ExposureEdges`, and `frameTimes()` has no matching rule.

### F3. Requiring a falling edge before a frame settles is unexplained, and the `'frames'` SettleSpec leaves that wait out of the reported lag

- **Where:** acq4/devices/Camera/Camera.py:839–850, 901–903, 818–829
- **Scope:** in-diff
- **Problem:** `_settledFrameCount()` says it returns "how many … frames have final times". It counts only pulses followed by a settled falling edge (`completePulses`). In `frameTimes()`, a settled frame's time is `onTimes[k]` [INFERENCE: from reading `_computeFrameTimes`], which is fixed as soon as its rising edge is in the settled prefix. Nothing says why the falling edge is also needed. A maintainer can't tell whether the requirement is needed for correctness (and must be kept) or is extra caution (and could go). Because of it, frames lag by one extra exposure duration. `settleSpecs()` still reports `SettleSpec(exposure.delay, "waits for the exposure channel")`. The TaskRunner `!` report built from it will understate the camera's expected lag, and someone looking into a "laggy camera" will find a lag the spec says shouldn't exist.
- **Importance:** 2 — a puzzling rule and a misleading lag figure, with an easy fix either way.
- **Action:** fix
- **Solutions:**
  - **F3.1** If the falling edge isn't needed, count settled rising edges only. `_lastOff` and the bisect go away.
  - **F3.2** If it is needed, say why in `_settledFrameCount`'s docstring. Make the SettleSpec reason or delay include "and the end of each exposure pulse".

### F4. `_updatePartial()` keeps caches valid through hidden assumptions

- **Where:** acq4/devices/Camera/Camera.py:933–947
- **Scope:** in-diff
- **Problem:** `changed = daqResult is not self._daqResult` reads as if each call might bring a new DAQ result. In fact `DAQGenericTask.partialResult()` returns the same `TaskResultArray`, filled in place, so the check fires only on the None→array transition. While the DAQ values underneath change, `_frameTimes`/`_marr`/`_arr` are kept across calls. That is correct only because settled frames' times never change once settled, and the code says so nowhere. The docstring says the new frames "extend" the old ones, but only lengths are compared, and a shorter list is silently ignored. A future change that makes cached frame times depend on later DAQ samples (for example, the framePeriod extrapolation) would serve stale caches with no symptom.
- **Importance:** 2 — invisible invariant; fixed with a comment.
- **Action:** fix
- **Solutions:**
  - **F4.1** Add a comment saying the DAQ result is one object filled in place, so caches are cleared only when frames are added, and that this relies on settled frame times being final. Reword the docstring to say only longer lists are taken.

### F5. Fixed-count mode is detected by duck-typing the future instead of `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:809–811 (compare 820–821)
- **Scope:** in-diff
- **Problem:** `partialResult()` decides whether frames can be peeked with `getattr(self._future, "peekAtResult", None)` and a comment about fixed-count acquisitions. `settleSpecs()` asks the same question with `self.fixedFrameCount is not None`. If a future without `peekAtResult` ever shows up in continuous mode (a device override of `acquireFrames`, or a refactor of the future class), partials silently settle zero frames for the whole run, while `settleSpecs()` still promises timely frames. Nothing in the log would say why.
- **Importance:** 2 — two ways to ask one question, one of which fails silently.
- **Action:** fix
- **Solutions:**
  - **F5.1** Branch on `self.fixedFrameCount is not None` (no frames), and otherwise call `self._future.peekAtResult()` directly so a missing method raises.

### F6. `info()` now promises `preciseTiming`, which is reset to False on every cache clear

- **Where:** acq4/devices/Camera/Camera.py:926–931, 954–961, 967–978
- **Scope:** in-diff
- **Problem:** The new `info()` docstring says it "adds 'preciseTiming'". That value is just `_frameTimesPrecise`, and `_clearCaches()` resets it to False on every partial update and in `_finish()`. Calling `getResult().info()` before `frameTimes()`/`asMetaArray()` reports `preciseTiming: False` even when the times are precise. Legacy fresh objects behaved the same way, but the docstring now presents the value as reliable, and the reset makes it wrong on an object that had already computed it.
- **Importance:** 2 — a documented field that can be silently wrong.
- **Action:** fix
- **Solutions:**
  - **F6.1** Have `info()` call `self.frameTimes()` (it is cached) before reading the flag.
  - **F6.2** Or document that `preciseTiming` reflects the last `frameTimes()` call.

### F7. `_resultComplete` duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799–805
- **Scope:** in-diff
- **Problem:** The task keeps its own completion flag next to the result's `SettlementMixin` completion state. The two are set together in `getResult()`, except on F1's fallback path, where the published object never completes but `_resultComplete` is True. A reader has to work out which flag is authoritative, and in that one case they disagree.
- **Importance:** 2 — a redundant state flag, easy to drop.
- **Action:** fix
- **Solutions:**
  - **F7.1** Replace `_resultComplete` with `self.resultObj is not None and self.resultObj.isComplete()`.
