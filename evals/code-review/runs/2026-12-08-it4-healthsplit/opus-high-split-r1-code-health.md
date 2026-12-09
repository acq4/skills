# Code-health review: acq4/devices/Camera/Camera.py

Change: `mini-rig` (175c16bf) .. `claude/partial-task-results` (8fe76c61), scoped to `acq4/devices/Camera/Camera.py`. Line numbers are at head.

### F1. When the result doesn't match, the camera's `getResult()` quietly returns a new object, breaking the shared "partial is final" contract

- **Where:** acq4/devices/Camera/Camera.py:775–785, 954–961; compare acq4/devices/DAQGeneric/resultAccumulator.py:171–224
- **Scope:** in-diff
- **Problem:** The PR states the contract this way: if settled values or layout disagree with the final data, or a listener holds the result too long, `getResult()` logs and raises "instead of returning a different object". `ResultAccumulator` does this: it calls `_fail()` (error log plus `RuntimeError`) and waits at most `_FINISH_LOCK_TIMEOUT` for its lock. `CameraTask.getResult()` handles the same two cases differently:
  - When `_isPrefixOf` fails, it logs a *warning* and builds a new `CameraTaskResult`, so the partial object anyone already holds is never completed.
  - `_finish` waits on `with self.lock` with no timeout, so a GUI thread that is slow in `asMetaArray()` blocks `getResult()` indefinitely.

  The camera dock keys its live image on `id(result)` (taskGUI.py `_liveImageKey`), and analysis modules are told the partial *is* the final object. Both quietly go stale in exactly the case the contract promises would fail loudly. With two implementations of one guarantee that disagree, nobody can rely on the guarantee without reading every device task.
- **Importance:** 3 — a documented cross-device guarantee that one implementation weakens; easy to align.
- **Action:** fix
- **Solutions:**
  - **F1.1** On a prefix mismatch, log an error and raise `RuntimeError` as `ResultAccumulator._fail` does. Acquire `result.lock` with the same finish timeout. The fallback branch then goes away, and so does the only reason `getResult` has two paths (`complete=True` construction vs `_finish`). The constructor's `complete` flag could go too if `getResult` always creates the result unsettled and then finishes it.
  - **F1.2** If returning a new object is intended for cameras, document that exception on `DeviceTask.partialResult()` and in the PR's contract so consumers know `id(result)` may change.

### F2. Frame settlement copies `frameTimes()`'s internals in three hand-synced places, and nothing checks them

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 865–903 (`_ExposureEdges`), 839–850 (`_settledFrameCount`); mirrored logic at 1012–1092 (`_computeFrameTimes`, especially 1038–1046 and 1057–1060)
- **Scope:** in-diff
- **Problem:** A frame counts as settled only if `frameTimes()` will never change its time. The partial path decides this by restating `frameTimes()` rather than asking it:
  - `_preciseTimingApplies` restates the trigger condition, which `frameTimes()` expresses inverted at 1057–1060, plus the exposure-column test.
  - `_ExposureEdges` restates the on-edge rule (int32 diff > 0.5, index + 1, and the startsHigh special case for `triggerProtocol`).
  - `_settledFrameCount` relies on the unstated fact that `times[i] = onTimes[i]` for every `i < len(onTimes)`.

  `getResult()` checks only frame identity (`_isPrefixOf`), never the times, so the camera has no loud-failure backstop. If anyone edits the 80-line legacy `frameTimes()` (fixing its off-edge rule, using `expLen`, changing the extrapolation), published "settled" frame times silently stop matching the stored ones. The person editing `frameTimes()` has no hint that a second copy exists.
- **Importance:** 3 — two copies of one fact kept in step by hand, with no test at the seam that would catch drift.
- **Action:** fix
- **Solutions:**
  - **F2.1** Extract a module-level `_exposureOnEdges(ex, startsHigh)` that returns rising-edge indices. `_computeFrameTimes` calls it on the whole row and `_ExposureEdges.update` calls it on the new samples plus one sample of carry-over. `_computeFrameTimes` then branches on `self._task._preciseTimingApplies()` rather than re-testing the trigger parameters.
  - **F2.2** At minimum, have `getResult()` compare the settled frames' `frameTimes()` from just before finishing against the final ones, and fail like `ResultAccumulator` when they differ.

### F3. Is holding frames back until exposure data settles worth its machinery?

- **Where:** acq4/devices/Camera/Camera.py:818–850, 865–903; consumer at acq4/devices/Camera/taskGUI.py `handlePartialResult` / `_showLiveImage`
- **Scope:** in-diff
- **Problem:** Frame image data is final the moment it arrives. Only the derived time axis depends on later DAQ samples. Delaying frames until "the DAQ exposure data explaining their timing has settled" is what forces `_ExposureEdges`, `_settledFrameCount`, `_preciseTimingApplies`, the three-way `'frames'` SettleSpec, and the F2 duplication. It also makes the live camera image lag by the DAQ chunk interval. The only in-tree partial consumer of a camera result (`CameraTaskGui._showLiveImage`) displays `frames[-1].data()` and never reads times. The PR also says camera partials were not run on hardware, so this is the least-verified part of the camera path. Without the premise, frames would settle on arrival (SettleSpec 0), `frameTimes()` would stay a final-only property (for example `precise=False` until `isComplete()`), and roughly 90 lines would go.
- **Importance:** 3 — the requirement that drives most of the camera-side complexity, with no current consumer that needs it.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Ask whether any planned consumer (an analysis module's `newPartialFrame`) needs final frame *times* mid-run. If none does, settle frames on arrival and document that partial `frameTimes()` / `asMetaArray()` time values are provisional until `isComplete()`.
  - **F3.2** If final times are needed, keep the design but apply F2 so it doesn't rely on a copy of `frameTimes()`.

### F4. The `_ExposureEdges` docstring claims an edge rule that `frameTimes()` doesn't use

- **Where:** acq4/devices/Camera/Camera.py:866–871 vs 1048
- **Scope:** in-diff
- **Problem:** The docstring says it "Uses CameraTaskResult.frameTimes()' edge rule", including off-edges as samples "less by more than 0.5". `frameTimes()` actually computes off-edges as `exd < 0.5` (line 1048): every sample that doesn't rise, which is a pre-existing bug. Its `offTimes` feed only `txLen` / `expLen`, which are never used, so the count is still right today. But the comment asserts an equivalence nobody checked, and the next reader will trust it when fixing either side.
- **Importance:** 2 — a misleading rationale comment; the fix is one line.
- **Action:** fix
- **Solutions:**
  - **F4.1** Limit the claim to on-edges, which is all `frameTimes()` uses for frame times, and describe the off-edge rule as this class's own completeness criterion.

### F5. A `getattr` duck-type check stands in for `self.fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:809–811 (vs 820, 727)
- **Scope:** in-diff
- **Problem:** `partialResult()` finds out whether the acquisition is fixed-count by asking whether the future happens to have `peekAtResult`. `settleSpecs()` and the rest of `CameraTask` use the explicit `self.fixedFrameCount is not None`. The same fact is expressed two ways. If the asynch task future ever gains a `peekAtResult` (or a test fake drops one), partial behaviour changes without any visible link to fixed-count mode.
- **Importance:** 2 — small coupling to an incidental interface; the fix is easy and obvious.
- **Action:** fix
- **Solutions:**
  - **F5.1** `arrived = self._future.peekAtResult() if self.fixedFrameCount is None else []`, and drop the comment, which then restates the code.

### F6. `info()`'s `preciseTiming` now depends on call order more often

- **Where:** acq4/devices/Camera/Camera.py:927–931, 967–977
- **Scope:** in-diff
- **Problem:** `info()` reports `_frameTimesPrecise`, but that field is set only as a side effect of `frameTimes()`. `_clearCaches()` resets it to False on every partial update, so `result.info()` during a run reports `preciseTiming: False` unless `frameTimes()` or `asMetaArray()` ran after the last update. The ordering hazard was there before. The change makes it hit on every chunk, and the `validFrames` added next to it suggests `info()` is meant to be read mid-run. `info()` also reads state without `self.lock` while every sibling accessor takes it.
- **Importance:** 2 — a hidden ordering dependency for anyone reading `info()` from a partial result.
- **Action:** fix
- **Solutions:**
  - **F6.1** Have `info()` take `self.lock` and get `precise` from `self.frameTimes()` rather than reading the cached field.
