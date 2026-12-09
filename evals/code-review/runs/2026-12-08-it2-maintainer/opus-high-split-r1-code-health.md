# Code-health review: acq4/devices/Camera/Camera.py

Range: `mini-rig` 175c16bf4865 .. `claude/partial-task-results` 8fe76c61063b, limited to `acq4/devices/Camera/Camera.py`.

## What the change is for

`CameraTask` gains `partialResult()` and `settleSpecs()`, so a camera task publishes its `CameraTaskResult` while the run is in progress. That object fills in place and becomes the object `getResult()` returns. Frames count as settled only when their reported times are final. In triggered mode those times come from the DAQ exposure channel, so a frame waits until the exposure samples that time it have settled.

**The requirement that adds the most complexity:** the partial result must be the same object as the final result, and nothing settled may change afterwards. For cameras, frame times are computed in one batch by `_computeFrameTimes()`, so the change has to:
- re-derive "which frame times are final" incrementally, in a second implementation (`_ExposureEdges`, `_preciseTimingApplies`, `_settledFrameCount`);
- turn a result that used to be built once into a mutable object guarded by three locks with skip-if-busy behaviour;
- add a reconcile step (`_isPrefixOf` / `_finish`) at `getResult()`.

Most findings below come from this.

### F1. The frame-timing rule now exists in two places, held together only by a docstring

- **Where:** Camera.py:831–837 (`_preciseTimingApplies`), 839–851 (`_settledFrameCount`), 865–903 (`_ExposureEdges`), against 1012–1095 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** Camera "settled means final" is only true if `_ExposureEdges` + `_preciseTimingApplies` decide exactly what `_computeFrameTimes` will do with the final data. The two sides are separate code with separate conditions:
  - The precise-timing test is `"exposure" in self.bufferedChannels` plus a trigger check. `_computeFrameTimes` instead checks `daqResult.hasColumn("Channel", "exposure")`, then makes the same trigger check written out as its own negated `if` (1061–1063).
  - Edge detection is written twice: as a batch `np.argwhere(exd > 0.5)` with a special case for `triggerProtocol`, and incrementally with `_last` / `_scanned` / `base` bookkeeping.

  Someone who later edits `frameTimes()` gets no warning that the settlement code depends on it. Examples: fixing its off-edge rule (see F2), changing the trigger condition, or changing how extra frames are extrapolated. The result is quiet partial/final divergence in exactly the guarantee the PR is built on. The incremental class also brings index-offset bookkeeping (`base = self._scanned + 1` vs `self._scanned`, the `_last` seed) that the batch rule doesn't need.
- **Importance:** 4 — the camera settlement guarantee depends on two copies of one rule staying identical, and nothing enforces that.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move the on/off edge rule into one pure helper (e.g. `_exposureEdgeIndices(ex, startsHigh) -> (onIdx, offIdx)`). Have `_computeFrameTimes` call it and `self._task._preciseTimingApplies()`, so each rule is written once.
  - **F1.2** Replace `_ExposureEdges` with a call to that helper on the settled prefix at each partial: `data[row, :settled]`, which is O(n) and cheap at 20 Hz for a few hundred thousand samples. This removes the stateful incremental class completely.
  - **F1.3** If the incremental class stays, add a test that runs both implementations on the same exposure traces, chunked at random, and asserts they agree.

### F2. `_ExposureEdges` says it uses `frameTimes()`' off-edge rule, but `frameTimes()` uses a different one, and only dead code consumes it

- **Where:** Camera.py:866–870 (docstring), 901–903 (`completePulses`); 1020–1023, 1048–1055, 1061–1066 (`_computeFrameTimes`)
- **Scope:** in-diff (every line of `_computeFrameTimes` was re-indented by this change)
- **Problem:**
  - The docstring says an off-edge, under the `frameTimes()` rule, is a value "less by more than 0.5". `frameTimes()` actually uses `np.argwhere(exd < 0.5)` (1048), which counts every sample that isn't a rising edge. The comment is unsound and a reader will trust it.
  - In `frameTimes()`, `offTimes` only feeds `txLen` and `expLen`, which are computed and never used.
  - The `triggerMode == "Normal"` branch is a bare `pass`, and `try: … except: raise` is a no-op.
  - Since `frameTimes()` never uses off-edges to assign times, the off-edge requirement in `completePulses()` is not part of the `frameTimes()` rule at all. It is an extra conservative condition with no stated reason.
- **Importance:** 3 — a false rationale comment sits on the most delicate new code, and dead code next to it hides which part of the batch rule matters.
- **Action:** fix
- **Solutions:**
  - **F2.1** Rewrite the docstring to say `frameTimes()` only uses on-edges, and state why a pulse needs a later off-edge before its frame counts as settled (or drop that requirement).
  - **F2.2** While the lines are already being touched, delete the dead `offTimes` / `txLen` / `expLen`, the `pass` branch and the `try/except: raise` in `_computeFrameTimes`.

### F3. A mismatch in the camera result is handled quietly, against the PR's "loud failures" contract

- **Where:** Camera.py:775–785 (`getResult`), 949–952 (`_isPrefixOf`)
- **Scope:** in-diff
- **Problem:** The stated intent is that if settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object". The DAQ accumulator does that. `CameraTask.getResult()` instead logs a warning and returns a new `CameraTaskResult`. Consumers that kept the partial object then hold one that never completes (`isComplete()` stays False), and the dock tracks it by `id(result)` (taskGUI.py:120).

  So the two device families under the same API follow opposite failure policies, and a maintainer can't rely on either. Also, `_isPrefixOf` only compares frame identity. It doesn't check that the settled frames' times (the camera's real "settled values") are unchanged, so the check covers less than its name suggests.
- **Importance:** 3 — inconsistent error policy across the new API, and it contradicts the documented contract.
- **Action:** fix
- **Solutions:**
  - **F3.1** Raise as `ResultAccumulator.getResult()` does, so both paths behave the same.
  - **F3.2** If returning a new object is deliberate for cameras, say so in the `getResult()` docstring and the PR contract, and mark the abandoned partial object complete or failed so holders don't wait forever.

### F4. The new per-run fields are never reset, unlike the per-run state elsewhere in this PR

- **Where:** Camera.py:629–632 (`__init__`), 646 onward (`configure`)
- **Scope:** in-diff (`resultObj` not being reset was already true before this change)
- **Problem:** `Manager.Task.execute()` resets per-run partial state on every run (`_resetPartialResults`, Manager.py:1128). `DAQGenericTask.configure()` resets its `ResultAccumulator` (DAQGeneric.py:297). `CameraTask` sets `resultObj`, `_resultComplete` and `_exposureEdges` once in `__init__` and never clears them. If the task runs again:
  - `partialResult()` and `getResult()` return the previous run's completed result straight away;
  - `_exposureEdges` would carry stale `_scanned` and edge state.

  The new fields widen a gap that already existed, while the code around them adopted a reset convention.
- **Importance:** 3 — the class breaks the reset convention its neighbours follow, and re-running the task fails silently.
- **Action:** fix
- **Solutions:**
  - **F4.1** Reset `resultObj`, `_resultComplete` and `_exposureEdges` (under `_partialLock`) at the top of `CameraTask.configure()`, matching `DAQGenericTask.configure()`.

### F5. Fixed-frame-count mode is detected by duck typing in one method and by `fixedFrameCount` in the next

- **Where:** Camera.py:809–811 (`partialResult`), 820–821 (`settleSpecs`)
- **Scope:** in-diff
- **Problem:** `partialResult()` decides whether frames can be peeked with `getattr(self._future, "peekAtResult", None)`. `settleSpecs()` makes the same decision with `self.fixedFrameCount is not None`. Two signals describe one mode. If the fixed-count future ever gains a `peekAtResult`, or the streaming future is replaced by one that lacks it, the two methods disagree without any error, and the code doesn't show why a missing method should mean zero frames.
- **Importance:** 2 — small, with an obvious fix.
- **Action:** fix
- **Solutions:**
  - **F5.1** Branch on `self.fixedFrameCount is not None` (no arrived frames) and otherwise call `self._future.peekAtResult()` directly. Drop the comment the explicit branch makes unnecessary.

### F6. The partial path stacks two silent skip-if-busy locks, and some readers don't lock at all

- **Where:** Camera.py:631, 801 (`_partialLock.acquire(blocking=False)`), 933–947 (`_updatePartial` with `lock.tryLock()`), 967–977 (`info`)
- **Scope:** in-diff
- **Problem:** A partial can fail to advance for two separate silent reasons:
  - `_partialLock` is busy, so the stale `resultObj` is returned;
  - a consumer holds `result.lock`, so `_updatePartial` returns early.

  Nothing in the code says which fields each lock guards, or which readers may skip locking. `info()` reads `_frames` and `_frameTimesPrecise` without the lock while `_updatePartial` / `_clearCaches` change them, so `preciseTiming` can belong to a different frame list than `validFrames`. Also, `CameraTask` has a third, unrelated `self.lock`, which makes it harder to tell which one the comments mean. Someone debugging "the camera image stopped updating" has to rebuild this design from scratch.
- **Importance:** 2 — not wrong for current consumers, but it adds to the maintenance cost of the module that is most sensitive to concurrency.
- **Action:** fix
- **Solutions:**
  - **F6.1** Add a short class-level note on `CameraTaskResult`: the fields `lock` guards, that `frames()` / `daqResult()` are safe to read lock-free because they are swapped by reference assignment, and that producers skip instead of blocking.
  - **F6.2** Take `self.lock` in `info()`, as `asArray()` / `frameTimes()` now do.
