# Premises review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: premises. In-scope path: acq4/devices/Camera/Camera.py. I read surrounding code (acq4/Manager.py, acq4/util/partial_results.py, acq4/devices/DAQGeneric/resultAccumulator.py, acq4/devices/Camera/taskGUI.py, acq4/modules/TaskRunner/TaskRunner.py, AnalysisModule.py, the camera tests) to establish who relies on each contract.

Contracts examined, and what each costs in Camera.py:

1. Partials are driven only by NI-DAQ reader chunks (`nidaq.py:292` is the only caller of `Task.emitPartialResults`).
2. "The partial result *is* the final result": `CameraTask.partialResult()` returns the object `getResult()` will return, filled in place.
3. "Settled means final", applied to frames: a frame settles only when the DAQ exposure data that sets its time has settled.
4. Partials run on the DAQ reader thread and must never wait (tryLock everywhere).

### F1. Camera settle spec says frames update live, but a camera task with no buffered DAQ input never gets a partial

- **Where:** acq4/devices/Camera/Camera.py:793–797, 818–829; acq4/Manager.py:1366–1380, 1382–1403 (outside diff); acq4/modules/TaskRunner/TaskRunner.py:33–63 (outside diff)
- **Scope:** in-diff
- **Problem:** Contract 1 means partials exist only when some NI-DAQ task in the run reads input in chunks. The `partialResult()` docstring says so (lines 796–797), but `settleSpecs()` ignores it. With no fixed frame count and no precise timing it returns `frames: SettleSpec(0.0, "camera timestamps")`, which says frames update with no added lag. Take the common camera-only task (no `channels`, or only output channels) with "Update every" set. No DAQ chunks arrive, so the camera dock never shows a live frame. Yet `partialUpdateReport` sees only updating specs and keeps the red `!` hidden, so the one tool built to explain "this won't update" says nothing. The PR lists "tasks with no buffered DAQ channels get none" as a known limit, but this report path contradicts it. The contract that saves a timer thread costs a feature that fails silently in the camera's most common setup.
- **Importance:** 3 — a user-visible feature fails silently, and the diagnostics claim it works.
- **Action:** fix
- **Solutions:**
  - **F1.1** In `Manager.Task.settleSpecs()`, mark every component non-updating (reason "no buffered DAQ input drives updates") when no device task in the run will read chunks. Only the task as a whole knows this. A camera alone cannot, because another device's DAQ channels may drive its partials.
  - **F1.2** Weaker but local: have `CameraTask.settleSpecs()` return `math.inf` for `frames` when `self.bufferedChannels` is empty. This stays correct when another device supplies chunks, but it under-reports in that case.
  - **F1.3** Larger, outside the diff: when `updateInterval` is set, drive `emitPartialResults` from a Manager timer instead of only from NI-DAQ chunks. This removes the premise.

### F2. Keeping the result object the same costs two layers of tryLock and a fallback that silently breaks the contract

- **Where:** acq4/devices/Camera/Camera.py:629–632, 764–791, 793–816, 913–961; acq4/devices/DAQGeneric/resultAccumulator.py:160–175 (outside diff); acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** Contract 2 makes `CameraTaskResult` mutable while the run is live. That is where all of these come from: the `complete=False` constructor, `_updatePartial` / `_finish` / `_isPrefixOf` / `_clearCaches`, the task-level `_partialLock` with a double-checked `_resultComplete`, and a second `tryLock` on the result's own lock. The intent says this identity is load-bearing, under "Loud failures": `getResult()` "logs and raises instead of returning a different object". The DAQ accumulator does raise (resultAccumulator.py:174–175). The camera does the opposite. When the final frames do not extend the published ones, it logs a warning and returns a *new* object (lines 777–781), and a test pins that behavior (test lines 310–318). Then a dock keyed on `id(result)` (taskGUI.py:120), or an analysis module told in `newPartialFrame` that it holds "the live object the final frame will carry", is looking at an object that will never be completed, with no error raised. Two things are also worth noting:
  - No in-tree consumer needs identity across partials for the camera. The camera dock reads only `frames()[-1]` and uses `id()` only to skip duplicates.
  - The Manager's own handler contract says to read the object "only until fn returns". That already weakens what identity buys.

  The camera pays the full machinery cost of the premise and then does not honor it in the one case the premise exists for.
- **Importance:** 3 — the stated contract and the code disagree, and the extra concurrency code is out of proportion to what any current consumer uses.
- **Action:** fix
- **Solutions:**
  - **F2.1** Keep the premise and honor it. When `_isPrefixOf` fails, log an error and raise, as `ResultAccumulator` does. Delete the new-object branch and change the test to expect the raise.
  - **F2.2** Drop the premise for cameras. `partialResult()` returns a fresh read-only snapshot (the settled frames list plus the DAQ partial) on each call, and `getResult()` builds the final object as before. This removes `_partialLock`, `_resultComplete`, `complete=False`, `_updatePartial`, `_finish`, `_isPrefixOf` and the fallback. The dock skips duplicates by settled count instead of `id()`. Ask the author first, because the intent claims identity for every device.

### F3. Holding frames back until their exposure data settles needs a second copy of frameTimes' edge rule, which already differs from the original, and no consumer reads partial frame times

- **Where:** acq4/devices/Camera/Camera.py:818–850, 865–903 (`_ExposureEdges`), 1036–1049 (`_computeFrameTimes` edge detection); acq4/devices/Camera/taskGUI.py:117–132 (outside diff)
- **Scope:** in-diff
- **Problem:** Contract 3 adds `_preciseTimingApplies`, `_settledFrameCount`, the `frames` branch in `settleSpecs`, and the 40-line `_ExposureEdges` incremental scanner, with about five tests behind them. None of the following holds up well:
  - **Who relies on it:** nothing in the tree. The only consumer of camera partials is the camera dock, which shows `frames[-1].data()` and never calls `frameTimes()` / `asMetaArray()` on a partial. `AnalysisModule.newPartialFrame` is a no-op by default and no module overrides it. The cost is real, though: in triggered modes the live image lags by the exposure channel's settle delay.
  - **The copy has already drifted:** `_ExposureEdges`' docstring (lines 868–870) says it "Uses CameraTaskResult.frameTimes()' edge rule", with off-edges defined as a drop of more than 0.5. `frameTimes()` finds off-edges with `exd < 0.5` (line 1048), which is a different rule: it matches every sample that does not rise. The two happen not to conflict only because `frameTimes()` uses its off-edges just for `txLen` / `expLen`, which are computed and then thrown away.
  - **The check is stricter than the premise needs:** a frame's precise time is `onTimes[i]` (lines 1069–1071), so it is final once on-edge *i* has settled. `completePulses()` also waits for a later off-edge, which adds one exposure length of lag that nothing calls for.
- **Importance:** 3 — complexity in a duplicated, divergent rule bought for a guarantee nothing currently uses.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Keep the premise but build it on one edge detector shared with `_computeFrameTimes`, so the two cannot drift. Settle frame *i* on its on-edge alone, and correct the docstring.
  - **F3.2** Weaken the premise. Settle frames as they arrive in every mode, and leave `info()['preciseTiming']` False until the result is complete. Consumers that need exposure-corrected times then wait for the final result. This deletes `_ExposureEdges`, `_settledFrameCount` and `_preciseTimingApplies`. It requires changing the stated intent, so confirm with the author.

### F4. Filling the result in place with whole-array caches makes per-partial array reads quadratic, and a reader holding the lock silently stalls settlement

- **Where:** acq4/devices/Camera/Camera.py:927–947, 979–1002
- **Scope:** in-diff
- **Problem:** Every partial that adds a frame clears `_arr` / `_marr` (line 944). A consumer that calls `asArray()` / `asMetaArray()` on each partial, which is the natural thing for an analysis module handed "the object the final frame will carry", re-concatenates every frame each time: O(N²) copying over a long acquisition. That consumer holds `self.lock` while it copies, so `_updatePartial`'s `tryLock` skips the update, and `settlement()['frames']` stops advancing with no trace. Both behaviors follow from contracts 2 and 4. No current consumer does this.
- **Importance:** 2 — latent; it matters once a partial-reading analysis module exists.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Document on `CameraTaskResult` that only `frames()` / `settlement()` are cheap during a run. If F2.2 is taken, the snapshot design removes the lock contention entirely.
