# Simplicity review: acq4/devices/Camera/Camera.py

Range: mini-rig 175c16bf..claude/partial-task-results 8fe76c61. Lens: simplicity.

### F1. `_ExposureEdges` is an incremental scanner with carried state, where re-scanning the settled prefix would do

- **Where:** acq4/devices/Camera/Camera.py:865–903, 839–851, 631 (`self._exposureEdges`)
- **Scope:** in-diff
- **Problem:** The only question `_settledFrameCount` asks is "how many exposure pulses in the settled prefix have both edges?". To answer it, the change adds a 40-line class that keeps state between calls: `_scanned`, `_last`, `_onEdges`, `_lastOff`. It needs a first-chunk path and a carry-over path (`np.concatenate([np.array([self._last]) , ex])`, with `base` offsets that differ by one between the two). It also adds a lazily created `_exposureEdges` field on the task, cached by row index, and a `bisect` import. All of that state could be computed from data the task already holds. A stateless version is a few lines: slice `daqResult["Channel":"exposure"][:nSettled]`, cast to int32, `np.diff`, `flatnonzero` for on/off edges, then `bisect_left(on, off[-1])`. Each partial would then cost O(settled samples) rather than O(new samples). At 10 kHz over 10 s that is about 100k int32 at most per call, well under a millisecond at the 50 ms cadence. The class also says it uses "CameraTaskResult.frameTimes()' edge rule", but it already differs from it: frameTimes takes off-edges as `exd < 0.5` (line 1048), the class as `< -0.5`. A second copy of the rule has already drifted from the first.
- **Importance:** 3 — the carry-over arithmetic is the hardest part of the file to check, and the problem doesn't need it unless profiling shows the full rescan is too slow.
- **Action:** fix
- **Solutions:**
  - **F1.1** Replace `_ExposureEdges` and `self._exposureEdges` with one stateless function `_completeExposurePulses(ex, startsHigh)` that runs on the settled prefix each call.
  - **F1.2** Have both that function and `frameTimes()` get on/off edge indices from one shared helper, so there is only one edge rule. This touches frameTimes, so keep it behaviour-preserving for frameTimes.

### F2. getResult's "not a prefix → new object" fallback and the `complete=` constructor flag are defensive branches the data cannot reach

- **Where:** acq4/devices/Camera/Camera.py:774–785, 913–925, 949–952
- **Scope:** in-diff
- **Problem:** `FrameAcquisitionFuture._frames` only ever grows by append (lines ~1330–1366), and `peekAtResult()` returns a slice of it. So the frames held by a partial are always a prefix of `wait()`'s result. A fixed-count future has no `peekAtResult`, so its partial holds `[]`, which is trivially a prefix. That makes `_isPrefixOf`, the warning, and the second construction path unreachable. The fallback also returns a different object, which the stated intent rules out ("getResult() logs and raises instead of returning a different object"). The two construction paths are also why `CameraTaskResult.__init__` needs a `complete=True` flag. A simpler getResult creates the result if none exists, `CameraTaskResult(self, [], None)` (always incomplete), and then always calls `_finish(frames, daqResult)`. That drops `_isPrefixOf`, the `complete` parameter, the `if result is None / else` branch and the warning.
- **Importance:** 3 — two construction modes and a dead fallback make the claim "the partial result is the final result" harder to check, and the fallback contradicts it.
- **Action:** fix
- **Solutions:**
  - **F2.1** Always `_finish()` the existing or freshly created incomplete result, and delete `_isPrefixOf` and the `complete` flag. Tests that build a finished result can call `_finish`.
  - **F2.2** To keep a guard, make it raise, as the intent says, instead of falling back to a new object.

### F3. `_resultComplete` duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** The task stores a boolean that is set at the same moment the result's own `_setComplete()` runs (both inside `_partialLock` in getResult). It can be read off the result instead: `self.resultObj is not None and self.resultObj.isComplete()`. Two flags for one fact have to be kept in step at every write.
- **Importance:** 2 — small, and the fix is mechanical.
- **Action:** fix
- **Solutions:**
  - **F3.1** Remove `_resultComplete` and add a `_isFinished()` helper (or inline the expression) that reads the result's `isComplete()`.

### F4. `getattr(self._future, "peekAtResult", None)` uses duck typing to detect a fixed-count acquisition the task already names

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** The task already knows when frames only arrive at the end: `self.fixedFrameCount is not None`, which `settleSpecs()` uses a few lines below. Testing for an attribute on the future adds a second, implicit way to express that, and any future that happens to lack the method gets silently treated as fixed-count.
- **Importance:** 2 — easy and obvious to fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`.

### F5. `_clearCaches()` repeats the cache initialisation in `__init__`

- **Where:** acq4/devices/Camera/Camera.py:917–921, 927–931
- **Scope:** in-diff
- **Problem:** The same four assignments (`_marr`, `_arr`, `_frameTimes`, `_frameTimesPrecise`) appear in `__init__` and in `_clearCaches()`. If a cache is added later, both places have to change.
- **Importance:** 2 — trivial fix.
- **Action:** fix
- **Solutions:**
  - **F5.1** Have `__init__` call `self._clearCaches()` instead of assigning the fields itself.

### F6. `frameTimes()` was split into a one-caller `_computeFrameTimes()` only to widen the lock

- **Where:** acq4/devices/Camera/Camera.py:1008–1013
- **Scope:** in-diff
- **Problem:** `_computeFrameTimes` has a single caller, `frameTimes`, which only takes the lock. Putting `with self.lock:` around the whole body would do the same job without the extra method. The split does avoid re-indenting a long body, so this is a judgement call.
- **Importance:** 1 — fine to notice.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Inline it back into `frameTimes()` under one `with self.lock:`.
