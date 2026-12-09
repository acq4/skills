# Premises review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

Lens: premises. Scope: Camera.py only (CameraTask partial results, `_ExposureEdges`, `CameraTaskResult` settlement).

### F1. "Frames settle only once their final timing is known" costs a duplicated edge detector, and its only live consumer ignores timing

- **Where:** acq4/devices/Camera/Camera.py:817-850 (`settleSpecs`, `_preciseTimingApplies`, `_settledFrameCount`), 865-905 (`_ExposureEdges`); consumer acq4/devices/Camera/taskGUI.py:`handlePartialResult` / `_showLiveImage`
- **Scope:** in-diff
- **Problem:** The premise "settled means final", applied to frames, makes a frame's settlement depend on its time. In triggered mode that requires an exposure channel to be recorded and settled, which in turn needs:
  - `_ExposureEdges`, a new ~40-line incremental re-implementation of the on/off-edge scan inside `CameraTaskResult._computeFrameTimes`.
  - `_preciseTimingApplies()`, which hand-copies the branch condition from `_computeFrameTimes` (`triggerMode != Normal or triggerProtocol`, plus a recorded exposure channel). The two must be kept in sync by hand.
  - Held-back frames, plus `settleSpecs` branches (exposure delay, `math.inf`, 0.0).

  The two edge rules are not the same, though the `_ExposureEdges` docstring says they are. `_computeFrameTimes` still finds off-edges with `exd < 0.5`, which matches every non-rising sample. `_ExposureEdges` uses `exd < -0.5`. This is harmless today only because `offTimes`, `txLen` and `expLen` are computed but never used. It leaves two edge detectors with no common source and a docstring that is false.

  The only live consumer, the camera dock, shows `frames[-1].data()` and never reads frame times. `frameTimes()` and `asMetaArray` are used only after completion (`handleResult`). A weaker premise would be that a frame is settled once it has arrived, with `info()['preciseTiming']` and frame times valid only on the complete result. Or, simpler, triggered-with-exposure cameras publish `SettleSpec(math.inf, ...)` for frames and get no live frames. Either removes `_ExposureEdges` and `_preciseTimingApplies`. What the full premise buys is correct times on a live frame that nobody reads.
- **Importance:** 4 — a whole class and a duplicated condition are paid for a guarantee that no in-tree consumer uses, and the duplicate edge rule is documented wrongly.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Drop the timing-based hold-back: frames are settled when arrived, and times are documented as final only on `isComplete()` results. Delete `_ExposureEdges` and `_preciseTimingApplies`.
  - **F1.2** For triggered cameras with an exposure channel, declare `SettleSpec(math.inf, "frame times need the full exposure record")`. This is simpler and honest, and loses live frames only in that mode.
  - **F1.3** If the strict premise stays, extract the edge rule into one shared helper used by both `_computeFrameTimes` and `_ExposureEdges`, and fix the docstring. Add a test that runs incremental and whole-record detection on the same trace.

### F2. "The partial result is the final result object" is paid for in the camera with locks, cache invalidation and a silent escape hatch, and buys nothing there

- **Where:** acq4/devices/Camera/Camera.py:762-804 (`getResult`), 793-815 (`partialResult`), `CameraTaskResult._updatePartial`, `_isPrefixOf`, `_finish`, `_clearCaches`
- **Scope:** in-diff
- **Problem:** The in-place rule exists so DAQ buffers are filled without a copy. A camera result is a list of `Frame` references, so a snapshot per partial (`CameraTaskResult(frames[:n], daqResult)`) would cost O(n) pointer copies. Holding the in-place premise instead forces:
  - a second lock (`_partialLock`) with a non-blocking acquire in `partialResult()`;
  - `tryLock` in `_updatePartial`, so an update is silently skipped while a consumer holds `result.lock`. A GUI thread inside `asArray()` or `frameTimes()` can hold it for a while.
  - cache clearing, and `frameTimes` caching that can go stale because the cache is cleared only when the frame count or the DAQ object changes;
  - `_isPrefixOf` / `_finish`.

  The premise is also not kept in this class. If final frames do not extend the partial's frames, `getResult` logs a warning and returns a new object. The stated contract ("Loud failures ... raises instead of returning a different object") says it should raise. A consumer that kept the partial object then holds a stale, different object with no error. `_finish` also takes `result.lock` unbounded, while the intent text says a slow chunk listener should make `getResult` fail loudly.
- **Importance:** 3 — complexity out of proportion to the camera case, and the one place the premise is broken is the quiet one.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Camera partials are immutable snapshots, and `getResult` builds a new final `CameraTaskResult`. Document that the same-object guarantee is for DAQ arrays only. Remove `_partialLock`, `tryLock`, `_isPrefixOf`, `_finish` and `_clearCaches`.
  - **F2.2** Keep the premise but make it uniform: raise instead of warn and return a new object, so camera behaves like the DAQ result.

### F3. Camera declares live frame updates it cannot deliver without buffered DAQ channels

- **Where:** acq4/devices/Camera/Camera.py:817-829 (`settleSpecs`); the report logic in acq4/modules/TaskRunner/TaskRunner.py:40-60
- **Scope:** in-diff
- **Problem:** Partials are driven only by DAQ reader chunks (`partialResult()` is "called on DAQ reader threads"). A camera task with no buffered DAQ channels gets no partials, yet `settleSpecs()` returns `frames: SettleSpec(0.0, "camera timestamps")`. The TaskRunner `!` report only warns about components with infinite delay. A user who sets "Update every" with a free-running, DAQ-less camera is therefore told nothing, and the dock never updates. The premise "camera frames ride the DAQ chunk clock" is a known limit, but the spec contradicts it. Frames also update at DAQ-chunk cadence, not frame cadence, which is not stated in the spec reason.
- **Importance:** 3 — the declared contract and actual behaviour disagree in a configuration users will plausibly hit.
- **Action:** fix
- **Solutions:**
  - **F3.1** Return `SettleSpec(math.inf, "no buffered DAQ channel drives partial updates")` for `frames` when `self.bufferedChannels` is empty.
  - **F3.2** Longer term, drive camera partials from frame arrival, so the camera does not depend on the DAQ clock.

### F4. Final-equals-partial is not enforced for cameras, and "every result records validFrames" does not hold for empty results

- **Where:** acq4/devices/Camera/Camera.py:`CameraTaskResult.info` (the `len(frames) == 0` early return); `_updatePartial`
- **Scope:** in-diff
- **Problem:** The contract says every result records `validFrames`. `info()` returns `{}` while there are zero frames, which is the normal state of the first partials and of any run with no frames. Consumers cannot tell "no valid frames" from "no metadata yet". Separately, `_updatePartial` accepts any longer frame list without checking that it extends the current one (only `getResult` checks). Settled frames are not verified against the final frames, as the DAQ path does under the stated loud-failure rule.
- **Importance:** 2 — a small contract gap, with easy fixes.
- **Action:** fix
- **Solutions:**
  - **F4.1** Always include `validFrames` (0 when empty) in `info()`, even when no first-frame info exists.
  - **F4.2** In `_updatePartial`, apply the same `_isPrefixOf` check and fail the camera's partials (disable the device) on a violation.

### Noted, not raised

- `getResult` now holds `_partialLock` while waiting for `result.lock` in `_finish`. Partial threads never block on it (non-blocking acquire), so there is no deadlock; this is a latency point only.
