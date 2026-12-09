# Premises review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: premises. In scope: acq4/devices/Camera/Camera.py only. Two contracts drive most of the camera diff: (a) "settled means final", read for cameras as "a frame is settled only once frameTimes() for it can no longer change", and (b) "the partial result is the final result", meaning the same mutable object is published live and then returned by getResult().

### F1. Holding frames back until the exposure pulse settles costs about 90 lines and a duplicate of frameTimes()' rules, to protect a derived value no partial consumer reads

- **Where:** acq4/devices/Camera/Camera.py:818–859 (settleSpecs, _preciseTimingApplies, _settledFrameCount), 865–903 (_ExposureEdges), 1012–1080 (_computeFrameTimes, the rule being mirrored)
- **Scope:** in-diff
- **Problem:** A Frame's pixel data and camera timestamp are final the moment it arrives. The only part of a camera result that can still change is the derived `frameTimes()` in precise-timing mode. Even so, the change treats whole frames as unsettled until the DAQ exposure row has settled past a complete on/off pulse for each one. That requirement brings in:
  - an incremental edge detector (`_ExposureEdges`);
  - a second copy of the "precise timing applies" condition (`_preciseTimingApplies`, which approximates `frameTimes()`' `triggerMode`/`triggerProtocol` branch and its `hasColumn('exposure')` check);
  - a second copy of the edge rule;
  - a three-way `settleSpecs()` branch;
  - extra lag before frames appear in the dock.

  Who relies on it: no in-tree partial consumer. The camera dock's `_showLiveImage` uses only `frames()[-1].data()` (taskGUI.py:126–132). `AnalysisModule.newPartialFrame` is a no-op by default. `frameTimes()` is only called on the final result (taskGUI.py:144, Imaging analysis module).

  The duplicate is already out of step. The `_ExposureEdges` docstring says it "uses CameraTaskResult.frameTimes()' edge rule" and defines an off-edge as a drop of more than 0.5. `frameTimes()` actually uses `exd < 0.5` (line 1048), which matches every sample that does not rise. Also, precise times come only from on-edges (`times[:len(onTimes)] = onTimes`, line 1069), so waiting for the off-edge is stricter than "final times" needs. It adds one exposure length of lag, and the `SettleSpec` delay reported to the TaskRunner `!` popup (just the exposure channel's delay) leaves that lag out.

  A weaker premise would remove all of this machinery and the drift risk: frames settle on arrival (`SettleSpec(0.0, ...)`), and `frameTimes()` on an incomplete result reports `precise=False`, or is documented as provisional until `isComplete()`. The other option is to keep the strong premise but make it match its own justification: settle on on-edges only, and fold the lag into the reported delay.
- **Importance:** 3: the stated intent claims this premise, but with no consumer it costs a second copy of timing logic that already disagrees with the original.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Settle frames on arrival, and have `frameTimes()` return `precise=False` (or raise) while the result is incomplete. Delete `_ExposureEdges`, `_preciseTimingApplies` and `_settledFrameCount`.
  - **F1.2** Keep the hold-back, but count on-edges only (drop `_lastOff`/`completePulses`' off requirement), fix the docstring's off-edge claim, and share one edge helper with `_computeFrameTimes` so the two rules cannot drift.

### F2. The camera breaks the "same object, or raise" contract: on a mismatch it quietly hands back a different object and abandons the live one

- **Where:** acq4/devices/Camera/Camera.py:775–785, 949–961
- **Scope:** in-diff
- **Problem:** The stated intent says that if settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object". `DAQResultAccumulator.getResult` does that (resultAccumulator.py `_fail`). `CameraTask.getResult` logs a warning, builds a fresh `CameraTaskResult`, and returns it. The object every partial consumer was handed never becomes `isComplete()`, and its settled frames may disagree with what gets stored. This is exactly the silent divergence the contract is meant to prevent, and the camera is the one device that allows it.

  The identity premise is also what forces CameraTaskResult to become mutable. That brings `_isPrefixOf`, `_finish`, cache clearing, a tryLock that skips updates while any consumer holds `result.lock`, and a second non-blocking `_partialLock`. Meanwhile the only camera partial consumer keys on `(id(result), settled)` and would cope fine with a new object per partial. So either the identity guarantee matters, and the camera should raise like the DAQ path, or for cameras it does not, and a fresh immutable snapshot per partial would be simpler.
- **Importance:** 3: an unannounced exception to a contract the PR advertises as "loud". The path is rare (frame list replaced or restarted), but when it fires it is silent to consumers.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Replace the warning-and-new-object branch with log-and-raise `RuntimeError`, matching `DAQResultAccumulator._fail`.
  - **F2.2** Drop the identity requirement for cameras: `partialResult()` returns a new `CameraTaskResult` snapshot each time, the final object stays immutable, and `_updatePartial`/`_isPrefixOf`/`_finish` and the tryLock skip go away. Document the camera as the exception in the partial-results API.

### F3. A consumer holding the result lock silently stalls camera settlement

- **Where:** acq4/devices/Camera/Camera.py:793–816, 933–947
- **Scope:** in-diff
- **Problem:** The premise that the DAQ reader thread must never block is enforced twice. `partialResult()` returns the stale object if `_partialLock` is busy, and `_updatePartial` returns without doing anything if `result.lock` is held. A GUI thread inside `asMetaArray()`/`frameTimes()` on the live result is the documented way to read it. While it holds the lock, every partial skips the update, and nothing records that this happened (unlike the DAQ path's `partialsFailed`). The cost is small (the next partial catches up, and `getResult()` finishes the result), but it makes "every partial reaches every dock" weaker for cameras than the intent suggests.
- **Importance:** 2: harmless in practice; worth a one-line note in the `partialResult` docstring.
- **Action:** ignore
- **Solutions:**
  - **F3.1** State in `partialResult()`'s docstring that updates are skipped while a reader holds the result lock, and that settlement catches up on the next chunk.
