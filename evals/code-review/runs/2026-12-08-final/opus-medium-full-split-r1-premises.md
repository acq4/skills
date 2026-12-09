# Premises review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: the requirements and contracts that force the most complexity into the camera part of the change, and whether what each one buys is worth what it costs.

### F1. "Settled frames have final times" makes the camera keep a second copy of frameTimes()' edge detection, and the copy already disagrees with the original

- **Where:** acq4/devices/Camera/Camera.py:829–850 (`_preciseTimingApplies`, `_settledFrameCount`), 865–904 (`_ExposureEdges`), 1033–1050 (`_computeFrameTimes` edge rule)
- **Scope:** in-diff
- **Problem:** The PR's "settled means final" premise, applied to frames, says a frame may only be published once its time can no longer change. For triggered cameras, the time comes from exposure pulses on the DAQ, so the camera now needs `_ExposureEdges`: an incremental pulse detector carrying its own state (`_scanned`, `_last`, `_onEdges`, `_lastOff`), a gate on the `exposure` channel's settlement, and `_preciseTimingApplies`, which has to copy the trigger condition that `frameTimes()` uses. That is about 60 lines plus a dedicated test file, and it all has to change in step with `_computeFrameTimes`. It has already drifted. The docstring says it uses "CameraTaskResult.frameTimes()' edge rule", with an off-edge meaning a fall of more than 0.5. But `_computeFrameTimes` computes `offTimes` from `exd < 0.5` (line ~1048), which counts every non-rising sample. The settle count only uses on-edges that have a later off-edge, so this drift does not change published times today. Still, it shows the cost of keeping two implementations. Who needs final frame times mid-run? According to the intent, the camera dock "shows the newest settled frame", which needs pixels, not precise times. `AnalysisModule.newPartialFrame` is the only plausible consumer of times, and none is named. A weaker premise would remove the detector: frames settle when they arrive (the existing `SettleSpec(0.0, "camera timestamps")` path), and `info()['preciseTiming']` / the result stay provisional until `isComplete()`. Another option keeps the premise but computes the count by running the existing `_computeFrameTimes` logic on the settled DAQ prefix, which avoids a second rule. The intent also lists camera timing as "Not verified ... on real hardware", so the most intricate code in this file rests on mocks only.
- **Importance:** 3 — a real maintenance cost for a guarantee no named consumer needs; it is internally consistent today.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Weaken the camera's settle rule to "arrived". Document that frame times are provisional until `isComplete()`, and delete `_ExposureEdges` / `_settledFrameCount`.
  - **F1.2** Keep the premise, but get the on-edge count from one shared helper that both `_computeFrameTimes` and the partial path call, so there is one edge rule. Fix the docstring's claim about the off-edge rule either way.

### F2. "The partial result is the final result" adds a fallback that breaks the PR's own loud-failure rule, plus try-lock machinery

- **Where:** acq4/devices/Camera/Camera.py:774–785 (getResult), 793–815 (partialResult), 933–961 (`_updatePartial`, `_isPrefixOf`, `_finish`)
- **Scope:** in-diff
- **Problem:** The identity premise requires `getResult()` to complete and return the exact object that earlier partials handed out. For the camera that costs a second lock (`_partialLock`, taken non-blocking), a `_resultComplete` flag checked twice, `tryLock` in `_updatePartial` (an update is silently skipped while a consumer holds `result.lock`), cache invalidation on every growth, `_isPrefixOf`, and `_finish`. When the final frames do not extend the partial ones, the camera logs a warning and returns a new object (`"Final frames do not extend the partial result; returning a new object"`). The stated intent says the opposite: "If settled values, layout or dtype disagree with the final data ... `getResult()` logs and raises instead of returning a different object." So the camera both pays for the identity guarantee and quietly drops it in the one case where it matters. A consumer that kept the partial object (dock, analysis module) is left holding a stale, never-completed result (`isComplete()` stays False) with no error. Two choices would remove the inconsistency: enforce the contract (raise, as DAQ tasks do), or weaken it for cameras ("partials are snapshots; `getResult()` may return a new object"), which would remove most of the lock and identity code.
- **Importance:** 3 — goes against the documented contract on an error path, and consumers that hold the partial object get no signal.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Make the mismatch raise after logging, matching the DAQ contract, and test that path.
  - **F2.2** Or declare camera partials snapshots: drop `_isPrefixOf` / `_finish` / `_resultComplete` and have `getResult()` build the result as before. Note the exception in the contract docs.

### F3. Camera partials come only from DAQ chunks, but settleSpecs() promises frames update immediately

- **Where:** acq4/devices/Camera/Camera.py:793–797 (docstring), 818–827 (`settleSpecs`)
- **Scope:** in-diff
- **Problem:** The premise "partials are driven by DAQ chunks" means a camera task with no buffered DAQ channels never gets `partialResult()` called. Yet `settleSpecs()` still reports `frames: SettleSpec(0.0, "camera timestamps")`. TaskRunner (TaskRunner.py:46–53) uses `spec.updates` to decide what goes in the "won't update during the run" `!` report, so the report says frames will update live when they won't. A free-running camera is exactly the case where frames could settle without any DAQ involvement, so the chunk-driven premise costs the camera the case where partials would be cheapest.
- **Importance:** 2 — a misleading UI report for a configuration the intent already lists as a known limit; easy to fix.
- **Action:** fix
- **Solutions:**
  - **F3.1** In `settleSpecs()`, report `SettleSpec(math.inf, "no buffered DAQ channels drive partial results")` for frames when `self.bufferedChannels` is empty.
