# Maintainability review: acq4/devices/Camera/Camera.py

Range: mini-rig 175c16bf..claude/partial-task-results 8fe76c61, Camera.py only. Line numbers refer to head.

### F1. Camera `getResult()` handles a partial/final mismatch silently, unlike the "loud failures" rule the PR promises

- **Where:** acq4/devices/Camera/Camera.py:775–785, 957–964
- **Scope:** in-diff
- **Problem:** The stated intent says that when settled values disagree with the final data, or a listener holds the result too long, `getResult()` "logs and raises instead of returning a different object". `DAQGenericTask` does that (`ResultAccumulator.getResult` logs an error and raises `RuntimeError`, and gives up on a held lock after `_FINISH_LOCK_TIMEOUT`). The camera does neither. If the final frames do not extend the partial ones, it logs a `warning` and returns a **new** `CameraTaskResult`. Every TaskRunner dock or analysis module still holding the partial object then waits forever on an object whose `isComplete()` never becomes True. The warning names no counts and does not say that subscribers were left behind. `_finish()` also takes `self.lock` with a plain blocking `with`, so a consumer holding the result lock makes `getResult()` hang while it holds `_partialLock`, where the DAQ path would raise. Someone debugging "the dock never shows the final frames" will find one warning-level line, or nothing at all, and will assume the camera follows the same contract as the DAQ devices.
- **Importance:** 4 — this is the error path the design calls out as the key safety property, and on the camera it fails quietly while looking like the DAQ path.
- **Action:** fix
- **Solutions:**
  - **F1.1** On a mismatch, log an error with partial and final frame counts and raise, as `ResultAccumulator.getResult` does. Do not swap in a new object.
  - **F1.2** If returning a fresh object is deliberate for cameras, say so in the `getResult()` docstring and in the PR's contract, and bound the `_finish()` lock wait so it cannot hang.

### F2. `_ExposureEdges` and `_preciseTimingApplies` copy `frameTimes()`'s logic, nothing keeps the copies in sync, and the docstring claims they match when they don't

- **Where:** acq4/devices/Camera/Camera.py:831–837, 865–903 (copies); 1012–1090 (`_computeFrameTimes`, the original)
- **Scope:** in-diff
- **Problem:** Whether a frame counts as "settled" is decided by a second implementation of `frameTimes()`'s rules. `_preciseTimingApplies()` repeats its "triggered and exposure recorded" branch condition. `_ExposureEdges` repeats its edge detection. Nothing ties them together except docstrings, and the `_ExposureEdges` docstring is already wrong. It says it "Uses CameraTaskResult.frameTimes()' edge rule: … (an off-edge, less by more than 0.5)". `frameTimes()` actually uses `exd < 0.5` at line 1048, which matches every flat sample, not just falling edges, while `_ExposureEdges` uses `exd < -0.5` at line 895. Two more conditions differ. `_preciseTimingApplies` checks `"exposure" in self.bufferedChannels`, but `frameTimes()` checks `daqResult.hasColumn("Channel", "exposure")` and also requires `len(onTimes) > 0`. The danger shows up when someone edits `frameTimes()`, for example to fill in the `pass` branch at line 1059 that guesses precise times in Normal trigger mode. Frames will still be marked settled under the camera-timestamp rule while `frameTimes()` rewrites their times afterwards. That breaks "settled means final", and no check catches it: `_isPrefixOf` compares frame identity only, never times. Anyone reading the docstring will also believe the off-edge rules already match.
- **Importance:** 4 — the "settled means final" guarantee for cameras rests on two copies of the same logic staying identical, with no test or shared code to keep them so, and the comment linking them is already inaccurate.
- **Action:** fix
- **Solutions:**
  - **F2.1** Move the precise-timing condition and the on-edge detection into helpers that both `_computeFrameTimes()` and the settlement code call. Then the "same rule" claim holds by construction.
  - **F2.2** At minimum, correct the docstring (state that only on-edges must match `frameTimes()`, and that the off-edge rule is deliberately different). Add a comment in `_computeFrameTimes()` saying `_ExposureEdges` / `_preciseTimingApplies` must change with it, plus a test that compares `_settledFrameCount` against `frameTimes()` precision on the same recording.

### F3. "Fixed-count acquisition" is detected two different ways in the same feature

- **Where:** acq4/devices/Camera/Camera.py:809–811, 820–821
- **Scope:** in-diff
- **Problem:** `settleSpecs()` decides that frames don't settle during the run by checking `self.fixedFrameCount is not None`. `partialResult()` decides the same thing by duck typing, with `getattr(self._future, "peekAtResult", None)`. Today both give the same answer, because only the `acquireFrames` future has `peekAtResult`. But a reader can't see that equivalence, and if someone adds `peekAtResult` to another future type (or switches the fixed-count path to `acquireFrames`, as the existing `TODO` at line 773 hints), the TaskRunner "won't update" report will disagree with what is actually delivered.
- **Importance:** 2 — easy to make consistent; for now it only invites confusion.
- **Action:** fix
- **Solutions:**
  - **F3.1** Branch on `self.fixedFrameCount is None` in `partialResult()` and call `self._future.peekAtResult()` directly, as `settleSpecs()` does.

### F4. `_updatePartial`'s docstring says the new frames extend the old ones, but nothing checks it, and the cache invalidation depends on object identity

- **Where:** acq4/devices/Camera/Camera.py:933–947
- **Scope:** in-diff
- **Problem:** The docstring says "*frames*, which extend them". The code only compares lengths, and if the list is shorter it silently keeps the old frames. The real prefix check (`_isPrefixOf`) only runs in `getResult()`. Separately, `changed = daqResult is not self._daqResult` only means "DAQ data changed" because of a distant fact: `DAQGenericTask.partialResult()` returns the same object every time, filled in place. A reader will take this as invalidating cached frame times whenever new exposure data arrives, which it does not. It works today only because settled frame times depend on already-settled pulses.
- **Importance:** 2 — misleading but harmless today; a short comment fixes it.
- **Action:** fix
- **Solutions:**
  - **F4.1** Reword the docstring to "keeps the longer of the current and given frame lists". Add a one-line comment that the DAQ partial is the same object, filled in place, so the identity check only fires on the first update.

### F5. `info()['preciseTiming']` reads a cache that `_clearCaches()` now resets on every partial

- **Where:** acq4/devices/Camera/Camera.py:927–931, 967–977
- **Scope:** in-diff
- **Problem:** `preciseTiming` is `self._frameTimesPrecise`, which only becomes true as a side effect of `frameTimes()`. Before this change the cache was filled once. Now `_updatePartial` clears it on every new batch of settled frames, so a partial consumer that calls `info()` without first calling `frameTimes()` or `asMetaArray()` sees `preciseTiming: False` on a precisely timed acquisition. The docstring presents `preciseTiming` as a plain fact about the result. `storeResult` is fine because it calls `asMetaArray()` first.
- **Importance:** 2 — easy to misread from a dock or analysis module, but the stored data is correct.
- **Action:** fix
- **Solutions:**
  - **F5.1** Have `info()` call `self.frameTimes()` (under the lock) before reading `_frameTimesPrecise`.

### F6. Dead `try: … except: raise` re-indented rather than removed

- **Where:** acq4/devices/Camera/Camera.py:1020–1023
- **Scope:** in-diff (re-indented by this change)
- **Problem:** The bare `except: raise` does nothing. It only makes the reader wonder what error handling was intended. The change rewrote these lines to move them out of the lock, so it was a free chance to drop it.
- **Importance:** 1 — noise only.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Replace the `try`/`except` with the bare list comprehension.
