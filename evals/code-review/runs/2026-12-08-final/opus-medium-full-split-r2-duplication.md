# Duplication review: acq4/devices/Camera/Camera.py

Base `mini-rig` 175c16bf..head `claude/partial-task-results` 8fe76c61. Lens: duplication. Line numbers are at head.

### F1. Exposure edge rule is copied into `_ExposureEdges`, and the copy's docstring already disagrees with the original

- **Where:** acq4/devices/Camera/Camera.py:865–905 (`_ExposureEdges`), 1036–1049 (`CameraTaskResult._computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** The settled-frame count depends on the edge rule used in `_computeFrameTimes()`. That rule is: cast to int32, an on-edge is `diff > 0.5` at index+1, and with `triggerProtocol` a high sample 0 also counts as an on-edge. `_ExposureEdges` re-implements that rule incrementally instead of sharing it, and nothing ties the two together except a docstring that says it "uses CameraTaskResult.frameTimes()' edge rule". The docstring is already wrong about off-edges. It describes them as "less by more than 0.5" (`exd < -0.5`), but `_computeFrameTimes` uses `exd < 0.5` (line 1048), which marks every sample that does not rise. Off-edges only feed `txLen`/`expLen` there, so this drift does not affect the times yet. Still, the claim "same rule" is false today. If someone later changes the on-edge rule in `frameTimes()` (threshold, the first-sample handling, the int cast), `_settledFrameCount` will keep counting under the old rule. Frames would then be published as settled before their times are final, or held back for no reason, and no test would point at the copy.
- **Importance:** 3. Two copies of one rule must agree, nothing enforces it, and the copies have already started to drift.
- **Action:** fix
- **Solutions:**
  - **F1.1** Make `_computeFrameTimes` take its on-edge indices from one shared helper, for example a module function `_exposureEdges(ex, startsHigh)` that `_ExposureEdges.update` also calls on each chunk with its carried-over last sample. The rule then lives in one place.
  - **F1.2** At minimum, correct the docstring's off-edge description. Then add a test that runs both paths on the same exposure trace and checks that the on-edge indices are equal.

### F2. "Triggered, so frame times come from the exposure channel" is decided in two places that must agree

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 1028–1031 and 1057–1065 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies()` says it is "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". It re-derives that answer instead of being the thing `frameTimes()` asks. It writes the trigger test (`triggerMode != "Normal" or triggerProtocol`) a second time; `frameTimes()` has the negated form at 1057–1059. It also tests for the exposure channel differently: `"exposure" in self.bufferedChannels` versus `daqResult.hasColumn("Channel", "exposure")`. `settleSpecs()` and `_settledFrameCount()` both rely on this predicate. If one copy changes, for example a new trigger mode or a different rule for when the exposure channel counts, partials could release frames on camera timestamps that `getResult()` later replaces with exposure times, or the other way round. That breaks the "settled means final" promise, and the TaskRunner settle report would be wrong too.
- **Importance:** 3. A rule written twice that must agree, with a docstring claiming they are the same.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` use `self._task._preciseTimingApplies()`, or a shared trigger predicate, instead of its own inline `triggerMode`/`triggerProtocol` test, so both paths use one definition.

### F3. `_resultComplete` on the task duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 765, 784–785, 799–806
- **Scope:** in-diff
- **Problem:** `CameraTask._resultComplete` records the same fact as `self.resultObj.isComplete()`, which `SettlementMixin` provides and `_finish()` / `CameraTaskResult(..., complete=True)` set. Right now they stay in step only because `getResult()` assigns both inside one `with self._partialLock` block. Any other path that completes or replaces `resultObj` has to remember to set the flag by hand. One example is the "returning a new object" fallback, if it is ever moved. If it doesn't, `partialResult()` keeps updating a finished result, or `getResult()` recomputes and swaps the object.
- **Importance:** 2. Today it is kept in step in one spot, and the fix is easy.
- **Action:** fix
- **Solutions:**
  - **F3.1** Drop `_resultComplete` and test `self.resultObj is not None and self.resultObj.isComplete()`, perhaps in a small `_isResultComplete()` helper used at the three check sites.

### F4. `_clearCaches()` repeats the cache initialisation in `__init__`

- **Where:** acq4/devices/Camera/Camera.py:918–921, 927–931
- **Scope:** in-diff
- **Problem:** `__init__` sets `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` to their empty values, and `_clearCaches()` resets the same four fields. Suppose a new cached derived value is added to `__init__` but not to `_clearCaches()`. Then partial updates and `_finish()` would leave that cache stale after the frames or the DAQ result change, and accessors would return data for an earlier, shorter frame list.
- **Importance:** 2. A small copy, but if it drifts, a stale cache is returned without any error.
- **Action:** fix
- **Solutions:**
  - **F4.1** Have `__init__` call `self._clearCaches()` instead of assigning the four fields itself.
