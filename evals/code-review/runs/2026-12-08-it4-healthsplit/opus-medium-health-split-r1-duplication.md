# Duplication review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: duplication. Scope: acq4/devices/Camera/Camera.py only (other files read only to compare against).

### F1. The exposure edge rule is copied into `_ExposureEdges`, and the copy already disagrees with the original it claims to follow

- **Where:** acq4/devices/Camera/Camera.py:865–906 (`_ExposureEdges`), against acq4/devices/Camera/Camera.py:1036–1049 (`CameraTaskResult._computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** Frame settlement in partials depends on detecting exposure pulses the same way `frameTimes()` does. The change writes a second, incremental detector instead of sharing one. The docstring says it "Uses CameraTaskResult.frameTimes()' edge rule", with an off-edge being a drop of more than 0.5. But `_computeFrameTimes` uses `exd < 0.5` for off-edges (line 1048; that line predates this change), while `_ExposureEdges` uses `exd < -0.5` (line 895). The "starts high when triggerProtocol" rule (line 1045 vs line 847/883) and the on-edge rule (`exd > 0.5`, `+1` offset) are also written twice. Today this happens to be harmless: the final times come only from on-edges, and the off-edge mismatch only feeds `txLen`/`expLen`. But the docstring claims the two copies agree when they do not, and nothing ties them together. A later fix to either copy (for example, correcting the pre-existing `< 0.5`, or changing how a missed first edge is handled) will not reach the other. Then partials will mark frames as settled whose final times differ, which breaks the PR's "settled means final" promise without any error.
- **Importance:** 4 — this is the only thing that keeps camera "settled" honest, the copies have already drifted, and a comment falsely says they agree.
- **Action:** fix
- **Solutions:**
  - **F1.1** Put the edge rule in one place, either a small function that returns on-edge and off-edge indices for a segment plus the previous sample, or `_ExposureEdges` itself. Have `_computeFrameTimes` use that function or run an `_ExposureEdges` over the whole row, so both paths get the same indices.
  - **F1.2** At minimum, fix the docstring so it does not claim the rules are identical. Add a test that runs `_ExposureEdges` over a chunked trace and checks its on-edges against the `onTimes` from `_computeFrameTimes`.

### F2. `_preciseTimingApplies` re-derives the "triggered" condition that `_computeFrameTimes` and `configure` each write separately

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`); acq4/devices/Camera/Camera.py:1057–1059 (`_computeFrameTimes`); acq4/devices/Camera/Camera.py:651–663, 690 (`configure`)
- **Scope:** in-diff
- **Problem:** The docstring of `_preciseTimingApplies` says it returns "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". It answers by writing out the same `triggerMode != "Normal" or triggerProtocol` test that `_computeFrameTimes` uses (with the default `"Normal"` repeated in each copy). It also adds a third input, `"exposure" in self.bufferedChannels`, where `frameTimes()` checks `daqResult.hasColumn("Channel", "exposure")`. If the two copies drift, there are two ways to fail. In one, frames settle on camera timestamps (`_settledFrameCount` returns `nArrived`) but the final `frameTimes()` replaces them with exposure times, so published settled frame times change. In the other, frames are held back forever, and `settleSpecs()` reports the wrong lag in the TaskRunner `!` report.
- **Importance:** 3 — two copies of the same rule must agree, and if they drift the camera partials become silently non-final. The rule is small and stable today.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` call `self._task._preciseTimingApplies()`, or a shared `_isTriggered(camCmd)` helper, instead of its own inline test. Keep the exposure-column check together with that helper so the two cannot disagree.

### F3. Finishing a partial result reimplements ResultAccumulator's protocol, but on a mismatch it warns and returns a new object where the accumulator raises

- **Where:** acq4/devices/Camera/Camera.py:764–790 (`CameraTask.getResult`), 793–815 (`partialResult`), 949–961 (`_isPrefixOf`, `_finish`); compare acq4/devices/DAQGeneric/resultAccumulator.py:84–89, 158–225
- **Scope:** in-diff
- **Problem:** The camera task builds its own copy of the "partial object becomes the final object" protocol. The parts are a lock, a completion flag, a short-circuit check before the lock and again after it, check-then-finish, and `_setSettled` + `_setComplete`. This mirrors `ResultAccumulator.partialResult`/`getResult`/`_finish`. The two copies of one rule already disagree. The PR states that when final data disagrees with what was published, "`getResult()` logs and raises instead of returning a different object", and the accumulator does that through `_fail`. The camera copy logs a warning and returns a new `CameraTaskResult` (line 778). Consumers holding the partial object then never see it completed. The camera copy also has no lock timeout and no check that settled frame times are unchanged. As more device types publish partials, each will write its own version of this protocol and drift further.
- **Importance:** 3 — the copied protocol already breaks a contract the PR states. A shared helper may be more than this PR should take on.
- **Action:** fix
- **Solutions:**
  - **F3.1** Make the camera's mismatch path follow the accumulator: log an error and raise. Do not return a new object.
  - **F3.2** If a third device grows partials, pull the finish-or-fail rule into `acq4/util/partial_results.py` (for example a `_fail` helper and a "complete in place" step on `SettlementMixin`). Log this as friction for now.

### F4. Completion is recorded twice: `CameraTask._resultComplete` beside `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804; acq4/devices/Camera/Camera.py:925, 961 (`_setComplete`)
- **Scope:** in-diff
- **Problem:** The task keeps its own `_resultComplete` flag, and the result object it owns keeps `_complete` through `SettlementMixin`. They are set at the same moment (lines 785 and 961, or 925 for a newly built result) and must stay in step by hand. `partialResult` and `getResult` read the task flag and never consult the result. If a future path completes the result without setting the flag, or the reverse, `getResult` will re-run the finish (re-stopping the future and restarting the camera), or `partialResult` will keep updating a completed result.
- **Importance:** 2 — easy to remove, and the drift risk is small today.
- **Action:** fix
- **Solutions:**
  - **F4.1** Drop `_resultComplete` and test `self.resultObj is not None and self.resultObj.isComplete()`.

### F5. The frame count is stored three ways: `len(self._frames)`, `settlement()['frames']`, and `info()['validFrames']`

- **Where:** acq4/devices/Camera/Camera.py:924, 945, 960 (`_setSettled("frames", len(...))`), 976 (`validFrames`)
- **Scope:** in-diff
- **Problem:** Every assignment to `self._frames` must be followed by a matching `_setSettled("frames", len(...))`, and the change does this by hand in three places (`__init__`, `_updatePartial`, `_finish`). `validFrames` is a third derivation. These agree today only because the three call sites are written carefully. A future writer to `_frames` that forgets `_setSettled` will publish a settlement count that does not match `frames()`, and DAQ-side consumers that read `settlement()` will index frames that are not there.
- **Importance:** 2 — a small hand-synced fact; one setter would remove it.
- **Action:** fix
- **Solutions:**
  - **F5.1** Route every frame update through a single `_setFrames(frames)` that assigns, clears caches and calls `_setSettled`.

### F6. `_clearCaches` duplicates the cache initialisation in `__init__`

- **Where:** acq4/devices/Camera/Camera.py:918–921 and 927–931
- **Scope:** in-diff
- **Problem:** `__init__` sets `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` to their empty values, and `_clearCaches` repeats the same four lines. If a new cache is added to `__init__` but not to `_clearCaches`, partials will serve stale derived data after the frames change.
- **Importance:** 2 — trivial to fix, and the risk of drift is real.
- **Action:** fix
- **Solutions:**
  - **F6.1** Call `self._clearCaches()` from `__init__` instead of the four assignments.
