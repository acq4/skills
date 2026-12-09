# Simplicity review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

Lens: simplicity. I assumed the change works and looked for state, locks, helpers and defensive branches the problem does not need.

### F1. Camera partial-result bookkeeping uses three guards for one fact (complete or not, and which object)

- **Where:** acq4/devices/Camera/Camera.py:629-632 (`_resultComplete`, `_partialLock`, lazy `resultObj`), 765-791 (`getResult`), 797-815 (`partialResult`), and `CameraTaskResult._updatePartial` / `_finish`
- **Scope:** in-diff
- **Problem:** "Is the result complete?" is stored in `CameraTask._resultComplete` and also in `CameraTaskResult.isComplete()`, and the two are set together under `_partialLock`. `resultObj` is created lazily from two places (`partialResult` and `getResult`), which forces a `None` check in each. Concurrency is covered by two locks that both use skip-on-contention semantics. `_partialLock` is acquired non-blocking in `partialResult`, and `CameraTaskResult.lock` is taken with `tryLock` in `_updatePartial`. A reader has to reason about which lock covers which field, and about the case where `partialResult` returns early with a stale object because one of the try-locks failed. All of this exists only to make "no partial after finish" and "one object throughout" hold.
- **Importance:** 3 — works, but a lot of state and branching for a two-state flag. Fixing it removes about 15 lines and one lock.
- **Action:** fix
- **Solutions:**
  - **F1.1** Create `resultObj = CameraTaskResult(self, [], None, complete=False)` in `CameraTask.__init__`, since `_updatePartial` already swaps in the DAQ result. Then delete `_resultComplete`, `_partialLock` and the two lazy-create branches. Make `_updatePartial` return early if `self._complete` is set, checked under `self.lock`. Make `getResult` use `if not self.resultObj.isComplete():` and `result._finish(...)` under `result.lock`. `_exposureEdges` is only touched from serialized reader-thread calls, so it needs no lock.
  - **F1.2** Smaller step: keep the structure but replace `_resultComplete` with `self.resultObj is not None and self.resultObj.isComplete()`, so the flag can't drift from the result's own state.

### F2. `_ExposureEdges` is a stateful incremental scanner where a stateless count over the settled prefix would do, and it re-implements the edge rule that `frameTimes()` already has

- **Where:** acq4/devices/Camera/Camera.py:865-905 (`_ExposureEdges`), 837-849 (`_settledFrameCount`), against 1032-1046 (`_computeFrameTimes` edge detection)
- **Scope:** in-diff
- **Problem:** About 40 lines and five pieces of carried state (`_scanned`, `_last`, `_onEdges`, `_lastOff`, `_startsHigh`) exist so that each partial examines only new samples. The cost avoided is one `astype(np.int32)` and diff over a prefix that is at most a few hundred thousand samples, once per partial (about 20 per second). That is well under a millisecond each, on a reader thread that already does DAQ-sized work per chunk. The incremental form needs seam handling for the previous sample, `base` offsets, and a `_last is None` first-call branch, and each of these is a place for off-by-one bugs. The class docstring says it "uses CameraTaskResult.frameTimes()' edge rule", but the two already disagree. `frameTimes` finds off-edges with `exd < 0.5`, which matches every non-rising sample, while `_ExposureEdges` uses `exd < -0.5`. A second copy of the edge logic is therefore already out of step with the first.
- **Importance:** 3 — extra state and a duplicated rule that has already diverged. The saving is optimisation that nothing in the change requires.
- **Action:** fix
- **Solutions:**
  - **F2.1** Replace the class with one stateless function, for example `_completeExposurePulses(ex_prefix, startsHigh)`. It takes `data[row, :nSettled].astype(np.int32)`, computes `np.diff` once, and returns the on-edge count that has a later off-edge. `_settledFrameCount` calls it each partial. This deletes `_exposureEdges` from `CameraTask` and the class.
  - **F2.2** If `frameTimes` and the pulse counter need to agree, extract one edge-finding helper shared by `_computeFrameTimes` and the new counter, and decide the off-edge rule once. That changes legacy `frameTimes` behaviour, so it needs a decision from a human.

### F3. Triggered-timing predicate is written twice with inverted polarity

- **Where:** acq4/devices/Camera/Camera.py:831-837 (`_preciseTimingApplies`), and the `triggerMode == "Normal" and not triggerProtocol` test in `_computeFrameTimes` (about line 1054)
- **Scope:** in-diff
- **Problem:** The new `_preciseTimingApplies` states the condition "triggered = triggerMode != Normal or triggerProtocol". `_computeFrameTimes` still contains the negation inline, as `if triggerMode == "Normal" and not triggerProtocol: pass / elif len(onTimes) > 0:`. The docstring says the helper is true "if `frameTimes()` will take frame times from the exposure channel", but the helper does not own that rule. The two will drift if one is edited.
- **Importance:** 2 — small, easy to fix, and it makes the helper's docstring true.
- **Action:** fix
- **Solutions:**
  - **F3.1** In `_computeFrameTimes`, replace the inline `camCmd` test with `self._task._triggeredTimingApplies()`. Keep the `expose is not None` and `len(onTimes) > 0` guards where they are.

### F4. Final-frames "not a prefix" fallback and `getattr(..., "peekAtResult", None)` are defensive code for cases the real future cannot produce

- **Where:** acq4/devices/Camera/Camera.py:775-782 and `CameraTaskResult._isPrefixOf`; acq4/devices/Camera/Camera.py:809-811
- **Scope:** in-diff
- **Problem:** `FrameAcquisitionFuture` only appends to `_frames`, and `peekAtResult()` copies that list. `wait()` returns the same list, with `_resolveOnStop` appending further frames at the end. So the frames published in a partial are always a leading prefix of the final frames, by identity. `_isPrefixOf` (an O(n) identity scan) and the "log a warning, build a new object" branch never run in practice. If they ever did run, they would break the stated guarantee that `getResult()` returns the object the partials were published on. The `getattr(self._future, "peekAtResult", None)` fallback is there for a test fake, because the real future always has the method. The comment above it ("fixed-count acquisitions deliver their frames only at the end") does not match the real future, whose `peekAtResult` returns the frames collected so far even for a fixed count. `settleSpecs` declares `frames` as `math.inf` for fixed counts, while `_settledFrameCount` would publish them as arrived. Resolving that mismatch is a correctness question for the correctness lens, and is noted here only because it explains why the `getattr` exists.
- **Importance:** 2 — a handful of lines plus a helper, with no effect on behaviour today.
- **Action:** fix
- **Solutions:**
  - **F4.1** Delete `_isPrefixOf` and the fallback. Let `_finish(frames, daqResult)` run unconditionally. Optionally assert `len(frames) >= len(self._frames)` so a broken invariant fails loudly, in line with the change's "loud failures" intent.
  - **F4.2** Call `self._future.peekAtResult()` directly. Make the fixed-count fake in the tests provide the method, and handle fixed-count by capping the arrived frames to zero in `_settledFrameCount` so the code matches `settleSpecs`.

### F5. Minor: `_clearCaches` is called after a conditional `changed` flag in `_updatePartial`

- **Where:** acq4/devices/Camera/Camera.py, `CameraTaskResult._updatePartial`
- **Scope:** in-diff
- **Problem:** The method tracks `changed` by hand so it can skip clearing the caches and bumping the count. `_clearCaches()` and `_setSettled()` are cheap, and `_setSettled` accepts an equal value. Clearing the caches unconditionally would be correct but would recompute `asArray` and `frameTimes` when nothing changed, and the readers sit on a 20 Hz path, so the flag is defensible. I'm listing it as borderline. The simpler alternative is to return early with `if daqResult is self._daqResult and len(frames) <= len(self._frames): return`, which drops the `changed` variable.
- **Importance:** 1 — fine to notice; not worth changing.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Use the early-return form above if the method is touched for F1.
