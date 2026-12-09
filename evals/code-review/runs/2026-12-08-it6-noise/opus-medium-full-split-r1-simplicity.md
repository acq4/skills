# Simplicity review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

### F1. `_ExposureEdges` is a stateful incremental scanner where a stateless count over the settled prefix would do

- **Where:** acq4/devices/Camera/Camera.py:840–851 (`_settledFrameCount`), 865–905 (`_ExposureEdges`), 632 (`self._exposureEdges`)
- **Scope:** in-diff
- **Problem:** Counting complete exposure pulses takes a 40-line class that keeps five pieces of state (`_row`, `_scanned`, `_last`, `_onEdges`, `_lastOff`), splits first-chunk and later-chunk paths (the `_last is None` branch with separate `base` offsets and a `concatenate` to stitch chunks together), plus a lazily built instance cached on the task. All it computes is "on-edges before the last off-edge" in the settled samples. Recomputing that from scratch on each partial is a few lines with `np.diff` / `np.flatnonzero` over `data[row, :nSettled]`, and costs little (a 10 s record at 10 kHz is 100k samples; 200 partials of that is trivial work on the reader thread). The incremental version adds chunk-boundary cases that need their own tests and their own reasoning, and they are where a bug would go unnoticed.
- **Importance:** 3 — noticeably more machinery and state than the problem needs, on a path with no performance pressure.
- **Action:** fix
- **Solutions:**
  - **F1.1** Replace the class with a module function `_completeExposurePulses(ex, startsHigh)` that diffs the whole settled int32 prefix, collects on-edges (adding index 0 when `startsHigh and ex[0] > 0.5`), and returns `bisect_left(onEdges, lastOff)`. Call it from `_settledFrameCount` with `daqResult.asarray()[row, :settled]`, and drop `self._exposureEdges`.

### F2. The `_isPrefixOf` check and its "return a new object" fallback in `getResult()` guard a case the frame future cannot produce

- **Where:** acq4/devices/Camera/Camera.py:774–785, 951–954
- **Scope:** in-diff
- **Problem:** The partial frames are slices of `FrameAcquisitionFuture.peekAtResult()`, which copies the future's append-only `_frames` list. The future also resolves with that same list, both from `_resolveOnStop` and from the monitor thread. So the partial frames are always the same objects at the start of the final list. Fixed-count acquisitions publish no partial frames, and an empty list is a prefix of anything. That makes the check, the warning, and the second construction path dead code that still has to be read and tested. The fallback also contradicts the stated intent ("`getResult()` logs and raises instead of returning a different object"). If a guard is wanted at all, the intent calls for a raise, which needs no alternative construction path.
- **Importance:** 3 — defensive branch for an impossible state, and it adds a second way to build the result.
- **Action:** fix
- **Solutions:**
  - **F2.1** Remove `_isPrefixOf` and the fallback. In `getResult()`, create the result if none exists, then always call `_finish(frames, daqResult)`.
  - **F2.2** If a guard is kept for future-proofing, make it raise, as the intent says, rather than return a new object.

### F3. `_resultComplete` duplicates state the result object already holds

- **Where:** acq4/devices/Camera/Camera.py:630, 765, 784, 799–806
- **Scope:** in-diff
- **Problem:** `CameraTaskResult` gets `isComplete()` from `SettlementMixin`, and `_finish()` sets it at the same point where `getResult()` sets `self._resultComplete = True`. The task-level flag is a second copy of that fact. It is checked three times, once before and once after taking `_partialLock` in `partialResult()`, and both copies have to be kept in step.
- **Importance:** 2 — small, but it is stored state that could be derived, with an obvious replacement.
- **Action:** fix
- **Solutions:**
  - **F3.1** Replace the flag with a helper `_isComplete()` that returns `self.resultObj is not None and self.resultObj.isComplete()`, and delete the attribute.

### F4. `peekAtResult` is found by duck typing when the task already knows the acquisition is fixed-count

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` together with the comment infers "fixed-count acquisition" from whether the future object has the method. `self.fixedFrameCount` already states this directly, and `start()` and `stop()` use it to choose the future type. Probing for the method hides the real condition, and it would quietly return no frames if the future type ever lost or renamed the method.
- **Importance:** 2 — indirection that the existing flag makes unnecessary.
- **Action:** fix
- **Solutions:**
  - **F4.1** `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`, and drop the comment.

### F5. The `complete` constructor flag exists only for the fallback path

- **Where:** acq4/devices/Camera/Camera.py:913–925, 781, 808
- **Scope:** in-diff
- **Problem:** `CameraTaskResult.__init__(..., complete=True)` copies what `_finish()` does: set the settled count, then mark complete. Inside the task, `complete=True` is used only in `getResult()`, when no partial was ever created. If `getResult()` always called `_finish()` (see F2.1), the constructor could always start incomplete. The one remaining direct-construction use is the tests that build finished results, and those could call `_finish` themselves or use a small factory.
- **Importance:** 2 — a boolean option whose work another method already does.
- **Action:** fix
- **Solutions:**
  - **F5.1** Drop `complete`. Construct an incomplete result and call `_finish(frames, daqResult)` wherever a finished result is needed.

### F6. `__init__` repeats the cache reset that `_clearCaches()` now holds

- **Where:** acq4/devices/Camera/Camera.py:918–921, 927–931
- **Scope:** in-diff
- **Problem:** The four cache fields are set to their empty values in both `__init__` and `_clearCaches()`. Adding a cache later means editing both places.
- **Importance:** 2 — trivial duplication with an obvious fix.
- **Action:** fix
- **Solutions:**
  - **F6.1** Call `self._clearCaches()` from `__init__` in place of the four assignments.

### F7. `_preciseTimingApplies()` restates the trigger condition `_computeFrameTimes()` uses, without that method using it

- **Where:** acq4/devices/Camera/Camera.py:829–835, 1052–1058
- **Scope:** in-diff
- **Problem:** The rule "frames get precise times when triggered and there is an exposure channel" now exists twice: once as `_preciseTimingApplies()` on the task, and once as the inline `triggerMode == "Normal" and not triggerProtocol` test in `frameTimes()`. The docstring links them only by description. If one changes and the other does not, settled frames are judged by a different rule from the one that sets their times.
- **Importance:** 2 — one predicate in two places. It is cheap to merge, but it reaches into pre-existing code.
- **Action:** fix
- **Solutions:**
  - **F7.1** In `_computeFrameTimes()`, use `self._task._preciseTimingApplies()` for the trigger test so both sides read the same predicate.
