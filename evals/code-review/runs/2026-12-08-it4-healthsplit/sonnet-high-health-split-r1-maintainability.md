# Maintainability review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

### F1. getResult() quietly returns a different object when the final frames do not extend the partial, contradicting its own docstring and the stated "loud failures" design

- **Where:** acq4/devices/Camera/Camera.py:765-785 (getResult), docstring at :766; `_isPrefixOf` at ~:953
- **Scope:** in-diff
- **Problem:** The docstring says getResult returns "the object partialResult() returned, if any". The code only logs a warning and builds a fresh `CameraTaskResult` when `_isPrefixOf` fails. The PR intent says a mismatch between partial and final raises instead of returning a different object (that is the DAQ path). The camera path takes the opposite choice. A TaskRunner dock or `addPartialResultHandler` consumer that kept the partial object keeps showing its old frames, and nothing marks it stale. Someone debugging "live view disagrees with the stored data" would find a single warning line and no state on either object. They would also assume the docstring holds. `_isPrefixOf` compares by object identity (`a is b`), so any change in how the future hands back its frames (copies, re-wrapping) would trigger the fallback every run. The only trace is a warning that is easy to miss.
- **Importance:** 3 — an unchecked docstring claim plus a silent divergence between the partial and final results, in the one place the design says it must be loud.
- **Action:** fix
- **Solutions:**
  - **F1.1** Raise (as the DAQ path does) or at least mark the old object, so holders can tell it was superseded.
  - **F1.2** If keeping the fallback is intended, reword the docstring to say getResult may return a new object, and say why.

### F2. `_resultComplete` duplicates `resultObj.isComplete()`, so completion has two sources of truth

- **Where:** acq4/devices/Camera/Camera.py:629-631 (init), :765-785 (getResult), :797-806 (partialResult)
- **Scope:** in-diff
- **Problem:** `CameraTaskResult` already tracks completion through `SettlementMixin` (`_complete`, `isComplete()`). `CameraTask` adds a separate `_resultComplete` flag, set inside `getResult` next to `_finish`. `partialResult()` tests the flag twice, once before and once after taking the lock. A later change that completes the result somewhere else, or reads `resultObj.isComplete()` in a consumer, can leave the two out of step. The task would then keep calling `_updatePartial` on a complete result, or `getResult` would recompute. The pre-existing `resultObj is None` check did this job with one variable.
- **Importance:** 2 — works today; this is a drift hazard.
- **Action:** fix
- **Solutions:**
  - **F2.1** Drop `_resultComplete` and use `self.resultObj is not None and self.resultObj.isComplete()`, with a small helper if it reads clumsily.

### F3. `_ExposureEdges` docstring claims it shares frameTimes()' off-edge rule, but frameTimes() uses a different one

- **Where:** acq4/devices/Camera/Camera.py:865-873 (docstring), compared with the `inds = np.argwhere(exd < 0.5)` line in `_computeFrameTimes` (~:1048 in the head file)
- **Scope:** in-diff (the docstring is new; the frameTimes lines it describes were re-indented in this diff)
- **Problem:** The docstring says it "Uses CameraTaskResult.frameTimes()' edge rule" and that an off-edge is "less by more than 0.5". `frameTimes` actually computes `offTimes` from `exd < 0.5`. That selects every sample that is not an on-edge, not just falling edges. The two code paths do not agree on what an off-edge is. `offTimes` feeds only `txLen` and `expLen`, which are computed and never used (dead code, now re-indented in this diff). So the disagreement is harmless today. The docstring would still lead a maintainer to think settled-frame counting and final timing share one definition. Someone who "fixes" `exd < 0.5` in `frameTimes`, or starts using `txLen`/`expLen`, would then change final timings without touching what the settled count is based on.
- **Importance:** 3 — a false comment about distant code, in the part of the change that decides when frames count as final.
- **Action:** fix
- **Solutions:**
  - **F3.1** Correct the docstring to say only the on-edge rule (and the `startsHigh` rule) is shared, and that off-edges are counted strictly as falling edges.
  - **F3.2** Delete the dead `txLen`/`expLen` and the `exd < 0.5` `offTimes` computation, or fix the rule there, then say it is shared. That is outside the feature's scope; log it if not done here.

### F4. The "does exposure timing apply" condition exists twice with nothing tying the copies together

- **Where:** acq4/devices/Camera/Camera.py:829-835 (`_preciseTimingApplies`, `settleSpecs`) and the `triggerMode == "Normal" and not triggerProtocol` branch in `_computeFrameTimes` (~:1057)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` says it is "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". `frameTimes` makes that decision by its own inline condition. `frameTimes` also requires a non-empty `onTimes` and an exposure column in the DAQ result, while the helper checks `"exposure" in self.bufferedChannels`. The settle logic in `_settledFrameCount` and `settleSpecs` trusts the helper to mirror `frameTimes`. If someone adds a trigger mode or changes the Normal-mode guess in `frameTimes`, frames would be marked settled too early, or never settle during the run. No test fails on that unless it exercises the changed combination, and the docstring makes the mirroring look guaranteed. The empty `if ...: pass` branch in `frameTimes` makes the pairing harder to see.
- **Importance:** 3 — a correctness-bearing invariant between two methods that is only held in one reader's head.
- **Action:** fix
- **Solutions:**
  - **F4.1** Have `_computeFrameTimes` call the same predicate (move it onto the result or take it from the task) so there is one definition.
  - **F4.2** If both stay, add a comment at the `frameTimes` branch pointing to `_preciseTimingApplies`, and a test that fails when the two disagree.

### F5. `_updatePartial` drops updates silently whenever a reader holds the result lock

- **Where:** acq4/devices/Camera/Camera.py:~939-953 (`_updatePartial`), caller at :812-816
- **Scope:** in-diff
- **Problem:** `tryLock()` failure returns with no log, counter or return value. The docstring does say "Skipped while the lock is held", but `partialResult()` then returns `self.resultObj` as though it were up to date. The `settlement()` counts a handler sees can lag with no sign of why. A consumer that calls `asMetaArray()` or `frameTimes()` often (the camera dock does) may hold the lock for most of each chunk. Someone investigating "frames appear late in the camera dock" would find no evidence the skip happened. The same applies to the `acquire(blocking=False)` early return in `partialResult`, which also gives no signal. Both skips are self-healing, since later calls pass the full `arrived[:n]`, but only the author knows that. Nothing in the code says so.
- **Importance:** 2 — the skip is intended and recoverable, but it leaves nothing for a debugger.
- **Action:** fix
- **Solutions:**
  - **F5.1** Add a one-line comment that skipped updates are caught up by the next call, and why dropping is safe.
  - **F5.2** Count the skips (a debug log or a counter on the task) so the lag has an explanation when someone looks.

### F6. `_exposureEdges` is stored on the task, but `_ExposureEdges.update` is only valid for one growing result

- **Where:** acq4/devices/Camera/Camera.py:632, :839-848
- **Scope:** in-diff
- **Problem:** The incremental scanner keeps `_scanned`, `_last` and `_onEdges` and assumes the same DAQ row, a prefix that only grows, and never-revised settled samples. That assumption is in the PR text, but `update()` does not check it. If the settled count ever went down, or `daqResult` were replaced by a different array (as the `daqResult is not self._daqResult` branch in `_updatePartial` allows for), the scanner would stay at its old `_scanned` and return counts from stale data without complaint. `if nSettled <= self._scanned: return` swallows a decrease. No other code in this change asserts that settled counts are monotonic here; `_setSettled` does for the result, but the scanner's own input is not checked.
- **Importance:** 2 — likely fine under the DAQ contract, but the failure would be a wrong frame count with no error.
- **Action:** log_friction
- **Solutions:**
  - **F6.1** Raise or log when `nSettled < self._scanned`, instead of returning quietly.
