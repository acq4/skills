# Code-health review: acq4/devices/Camera/Camera.py

Range reviewed: `175c16bf4865ef90eb7ad8f97aedd5739e20091d..8fe76c61063b6a874f7cd31ecf585bdf91723002` (mini-rig..claude/partial-task-results), path in scope `acq4/devices/Camera/Camera.py`. Lens: code-health. Read alongside `acq4/util/partial_results.py`, `acq4/devices/DAQGeneric/resultAccumulator.py`, `FrameAcquisitionFuture` and the camera test fakes.

### F1. Exposure-edge detection exists twice, and the new copy's docstring claims a rule the old copy doesn't follow

- **Where:** acq4/devices/Camera/Camera.py:865–905 (`_ExposureEdges`), 1008–1060 (`_computeFrameTimes`), 836–849 (`_settledFrameCount`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements the on/off edge scan that `_computeFrameTimes` still does in batch, and keeps the two in step only by a docstring ("Uses CameraTaskResult.frameTimes()' edge rule"). The claim is not true for off-edges. `_computeFrameTimes` finds them with `exd < 0.5`, which matches every flat or falling sample, while `_ExposureEdges` uses `exd < -0.5`. Today this is harmless because `offTimes` only feeds `txLen` and `expLen`, which are never read (pre-existing dead code). The two copies also reach the data differently: raw row index in one, `daqResult["Channel":"exposure"]` in the other. The next person who changes one rule has to know about the other. The settled-frame count and the final frame times can drift apart, which breaks the "settled means final" promise. The only guard is the test suite. The docstring is an unverified claim.
- **Importance:** 4 — a fact the whole feature depends on (which frames have final times) is kept in two places by hand, and the comment that asserts they match is wrong.
- **Action:** fix
- **Solutions:**
  - **F1.1** Make `_computeFrameTimes` use `_ExposureEdges` (one `update()` over the whole array), so there is a single edge rule. Drop the dead `offTimes`/`txLen`/`expLen` code and the empty `pass` branch in the same change.
  - **F1.2** If the batch path must stay untouched, extract one module-level function `exposureEdgeIndices(ex, startsHigh)` that both call, and correct the docstring.

### F2. The "does precise timing apply" decision is written out in three places

- **Where:** acq4/devices/Camera/Camera.py:815–822 (`settleSpecs`), 824–830 (`_preciseTimingApplies`), 1035–1042 (`_computeFrameTimes`: `if triggerMode == "Normal" and not triggerProtocol: pass elif len(onTimes) > 0`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` has a docstring saying it is true "if frameTimes() will take frame times from the exposure channel". The code that actually decides that is the older `triggerMode`/`triggerProtocol` test inside `_computeFrameTimes`. That test also depends on `len(onTimes) > 0`, so the docstring is only approximately true. The new method restates the condition instead of being the one place that holds it. A change to which trigger modes get precise timing must be made in both places, or settlement will silently use a different rule from the final times.
- **Importance:** 3 — duplicated fact with a docstring that claims more than the code verifies; a moderate maintenance trap.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` call `self._task._preciseTimingApplies()` in place of its inline `triggerMode`/`triggerProtocol` check. Then `settleSpecs`, `_settledFrameCount` and the final times share one predicate.

### F3. Completion state and locking are layered more than the result needs

- **Where:** acq4/devices/Camera/Camera.py:629–632, 765–786, 797–814 (`CameraTask`), 932–958 (`CameraTaskResult._updatePartial`, `_finish`)
- **Scope:** in-diff
- **Problem:** The change adds `_resultComplete`, `_partialLock`, a non-blocking acquire in `partialResult()`, and a second `tryLock` on the result's own recursive `lock` in `_updatePartial`. Together with the existing task `lock`, a reader thread can lose two separate races, and each time the update is dropped silently with no log or counter. `_resultComplete` is a second copy of `resultObj.isComplete()`; the code sets both at the end of `getResult()` and `partialResult()` rechecks it after taking the lock. A consumer holding `result.lock` (for example inside `asMetaArray()`) makes the partial quietly stale. Readers of the code have to reason about two try-lock layers plus one blocking lock to be sure a partial can never rewrite a completed result.
- **Importance:** 3 — synchronisation machinery the change adds, hard to reason about, with silent skips; it works but is costly to modify safely.
- **Action:** fix
- **Solutions:**
  - **F3.1** Remove `_resultComplete`: use `self.resultObj is not None and self.resultObj.isComplete()`.
  - **F3.2** Use a single lock. Either `result.lock` alone (do the non-blocking attempt once, in `partialResult()`), or `_partialLock` alone with `_updatePartial` not locking at all. Document the one rule where the lock is declared.

### F4. `getResult()` falls back to a different object with a warning, unlike the sibling components

- **Where:** acq4/devices/Camera/Camera.py:775–782, 949–952 (`_isPrefixOf`)
- **Scope:** in-diff
- **Problem:** The stated contract is "partial result is the final result; loud failure otherwise", and `ResultAccumulator._finish` raises `RuntimeError` in that situation. The camera path instead logs a warning and returns a new `CameraTaskResult`, so consumers who kept the partial object are left holding an orphan that never completes. The branch also needs an O(n) identity scan (`all(a is b ...)`) on every `getResult()`. The future's `_frames` list is append-only, so the prefix condition appears unreachable in practice. The branch is a defensive check the problem doesn't need, and where it does fire it contradicts the rule elsewhere in the PR. The camera and DAQ devices therefore fail in different ways.
- **Importance:** 3 — inconsistent failure contract, plus code and a test (test_camera_partial_results.py:318) pinning behaviour that nothing else in the feature follows.
- **Action:** fix
- **Solutions:**
  - **F4.1** Raise (and log) like `ResultAccumulator._fail`, so both device kinds fail alike.
  - **F4.2** Delete `_isPrefixOf` and the fallback; rely on the append-only future, and let `_finish` assert length only (`len(frames) >= len(self._frames)`).

### F5. Premise: exact frame settlement for triggered cameras forces an incremental edge detector into the camera

- **Where:** acq4/devices/Camera/Camera.py:824–849, 865–905
- **Scope:** in-diff
- **Problem:** The requirement "settled means final", applied to frames whose times are corrected from the recorded exposure trace, accounts for most of the new camera code: `_ExposureEdges` (about 40 lines of stateful scanning), `_settledFrameCount`, `_preciseTimingApplies`, the `settleSpecs` branch and the hold-back of frames to a later partial. It only matters for cameras that are triggered or trigger the DAQ and also record `exposure`. Normal-mode cameras, the common live-viewing case, settle on camera timestamps with none of it. The same code path already treats fixed-count acquisitions as "no live frames" (`SettleSpec(inf, ...)`). Who relies on live frames from a triggered, exposure-recording camera is not stated, and the camera dock only shows the newest settled frame.
- **Importance:** 3 — likely the largest single source of complexity in the camera part of the change; may be worth it, but nothing in the intent says who needs it.
- **Action:** ask_human
- **Solutions:**
  - **F5.1** Ask whether live frames matter for triggered cameras. If not, give those cameras `SettleSpec(inf, "frame times come from the exposure trace")` like the fixed-count case, and delete `_ExposureEdges`, `_settledFrameCount` and `_exposureEdges`.
  - **F5.2** If they matter, keep the detector but implement it once and let `_computeFrameTimes` reuse it (see F1.1), so the added machinery replaces code rather than sitting beside it.

### F6. Batch `frameTimes()` is split into `frameTimes`/`_computeFrameTimes`, re-indenting about 60 lines

- **Where:** acq4/devices/Camera/Camera.py:1008–1075
- **Scope:** in-diff
- **Problem:** `_computeFrameTimes` has one caller. The original already took `self.lock` inside the method, and the lock is recursive. The split exists only to widen the lock, but wrapping the body would do the same without a new name. As written, the diff moves the whole body one indent level, so `git blame` and review of the real change (the lock widening) are harder.
- **Importance:** 2 — noise in the diff and one needless indirection.
- **Action:** fix
- **Solutions:**
  - **F6.1** Keep `frameTimes()` as one method with `with self.lock:` around the body (or the minimal original structure).

### F7. `getattr(self._future, "peekAtResult", None)` papers over two future types

- **Where:** acq4/devices/Camera/Camera.py:809–812
- **Scope:** in-diff
- **Problem:** The fixed-count path uses an `asynch(...)` future with no `peekAtResult`, while the streaming path uses `FrameAcquisitionFuture`. The code probes for the method by name and explains it in a comment. `settleSpecs()` already branches explicitly on `self.fixedFrameCount is not None` for the same distinction, so the same fact is expressed once as a condition and once as duck typing.
- **Importance:** 2 — small, but the explicit condition is clearer and ties the two spots together.
- **Action:** fix
- **Solutions:**
  - **F7.1** Replace the `getattr` with `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`.
