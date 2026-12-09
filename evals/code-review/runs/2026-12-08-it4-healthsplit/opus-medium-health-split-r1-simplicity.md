# Simplicity review: acq4/devices/Camera/Camera.py

Range: mini-rig 175c16bf..claude/partial-task-results 8fe76c61. Lens: simplicity. Line numbers are for the head commit.

### F1. Off-edge tracking in `_ExposureEdges` isn't needed to know which frame times are final

- **Where:** acq4/devices/Camera/Camera.py:865–903, 839–850 (also `import bisect`, line 3)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` keeps five pieces of state (`_scanned`, `_last`, `_onEdges` list, `_lastOff`, plus row/startsHigh) and uses `bisect` to count "on-edges followed by an off-edge". But `frameTimes()` only uses on-edges to set times: `times[:len(onTimes)] = onTimes[:len(times)]`. The off-edges feed `txLen` and `expLen` (lines 1052–1055), and nothing reads those. Once a sample is settled, an on-edge found in it is final, so frame *i*'s time is final as soon as on-edge *i* is in the settled prefix. Requiring a later off-edge holds every frame back by one exposure and adds the off-edge scan, `_lastOff`, the stored index list and `bisect`. The class docstring also says it uses frameTimes()' edge rule, but its off-edge test (`exd < -0.5`) is not frameTimes' (`exd < 0.5`, line ~1046). Two copies of the edge rule have already drifted apart.
- **Importance:** 3: about a third of the new helper's state exists for a condition the final computation doesn't depend on, and its docstring misdescribes the rule it copies.
- **Action:** fix
- **Solutions:**
  - **F1.1** Track only a running count of on-edges (plus `_last`/`_scanned` for the chunk boundary). Return `min(nArrived, onEdgeCount)`, and drop `_lastOff`, `_onEdges`, `completePulses` and `import bisect`. If the off-edge wait is meant as a guard (for example against a glitch that looks like a spurious rising edge), keep it and say so in one line instead of claiming frameTimes' rule.
  - **F1.2** Or skip the incremental state: on each partial, count rising edges over the settled prefix with a small helper that `frameTimes()` also uses, so only one copy of the edge rule exists. This costs O(settled samples) per partial. Check the exposure-channel rate on long records before choosing it over F1.1.

### F2. getResult's prefix check quietly swaps in a new object, which the stated design forbids

- **Where:** acq4/devices/Camera/Camera.py:774–785, 949–952
- **Scope:** in-diff
- **Problem:** Partial frames come from `FrameAcquisitionFuture.peekAtResult()`, a copy of the same append-only `_frames` list that `wait()` returns. Fixed-count futures publish no partial frames, so their prefix is always empty. In both cases the partial frames are always a prefix of the final frames, and `_isPrefixOf` cannot be False without a bug elsewhere. The fallback adds a helper, an identity comparison over every frame and a second construction path. On that path it logs a warning and returns a *different* `CameraTaskResult` from the one consumers already hold. The stated intent says the opposite: "`getResult()` logs and raises instead of returning a different object". So the defensive branch costs code and also breaks the "partial result is the final result" contract it is meant to protect.
- **Importance:** 3: a branch for a case that can't happen, and it handles that case the opposite way from the rest of the PR.
- **Action:** fix
- **Solutions:**
  - **F2.1** Delete `_isPrefixOf` and the fallback. In `getResult`, create the result only if `resultObj is None` and otherwise call `_finish`.
  - **F2.2** If a guard is wanted, make it an assertion or raise, as the DAQ side does, rather than replacing the object.

### F3. `_resultComplete` duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** `CameraTask._resultComplete` is set in the same critical section that calls `_finish()`/the complete constructor, which sets the result's own `_complete` through `SettlementMixin`. That is two flags for one fact, and they must be kept in step by hand.
- **Importance:** 2: small, but it's stored state that can be derived, and the fix is mechanical.
- **Action:** fix
- **Solutions:**
  - **F3.1** Replace the flag with a property or inline check: `self.resultObj is not None and self.resultObj.isComplete()`.

### F4. Capability probe `getattr(self._future, "peekAtResult", None)` stands in for the known fixed-count condition

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** Which future type is in use is decided by `self.fixedFrameCount` (lines 711, 730), and `settleSpecs()` already branches on that attribute. Probing for a method with `getattr` hides that rule behind duck typing, and the comment has to explain what the probe means.
- **Importance:** 2: an easy, clearer substitute.
- **Action:** fix
- **Solutions:**
  - **F4.1** `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`, and drop the comment.

### F5. `_preciseTimingApplies` restates frameTimes' trigger condition separately

- **Where:** acq4/devices/Camera/Camera.py:831–837 (frameTimes condition at ~1057–1060)
- **Scope:** in-diff (the fix would touch frameTimes, outside the diff)
- **Problem:** The docstring promises "True if frameTimes() will take frame times from the exposure channel", but the trigger test is written out again rather than shared. If one copy changes, the frames settlement rule and the final frame times will disagree without any error.
- **Importance:** 2: a second source of truth for one rule. Low risk today, easy to share.
- **Action:** fix
- **Solutions:**
  - **F5.1** Have `_computeFrameTimes` branch on `self._task._preciseTimingApplies()`-style triggered logic (one helper for "triggered"), so both paths read one definition.

### F6. `_updatePartial`/`_finish` reassign and identity-compare `daqResult`, which never changes

- **Where:** acq4/devices/Camera/Camera.py:933–947, 954–961
- **Scope:** in-diff
- **Problem:** `DAQGenericTask.partialResult()` and `getResult()` return the same accumulator-owned object every time, filled in place (DAQGeneric.py:422–430). So `changed = daqResult is not self._daqResult` is only True on the first call, after the constructor has already stored that object, and reassigning `_daqResult` does nothing. Cache invalidation really depends only on the frames growing.
- **Importance:** 1: harmless; the code is shorter without it.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Clear caches and update settlement only when `len(frames) > len(self._frames)`, and drop the `daqResult` parameter from `_updatePartial`.
