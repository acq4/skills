# Premises review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

### F1. "The partial result is the final result" makes the camera fall back to a different object, which breaks the PR's own "loud failures" contract

- **Where:** acq4/devices/Camera/Camera.py:774–785 (getResult fallback), 793–816 (partialResult non-blocking `_partialLock`), 933–948 (`_updatePartial` with `tryLock`), 951–954 (`_isPrefixOf`), 956–963 (`_finish`)
- **Scope:** in-diff
- **Problem:** Keeping one object for both the partial and the final result forces CameraTaskResult to become mutable after construction. That brings a second lock (`_partialLock`, acquired non-blocking), a `tryLock` that silently skips a partial update while any consumer holds `result.lock` (for example while the dock is inside `asMetaArray()`/`frameTimes()`), cache invalidation, a `_finish` path, and an identity-based prefix check with a fallback. The fallback is where the premise and the stated intent disagree. The intent says that when settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object". The camera instead logs a warning and returns a new CameraTaskResult (line 777–779). Any consumer that held the partial object, which `AnalysisModule.newPartialFrame` documents as "the object the final frame will carry", is left holding a stale object that is never completed (`isComplete()` stays False), and nothing raises. Who relies on identity today: the camera dock uses `id(result)` only to skip repeat repaints (taskGUI.py:120), and AnalysisModule's docstring promises it. So the premise costs about five pieces of machinery in this file and is still not delivered in the one case where it matters.
- **Importance:** 4. The camera breaks a documented cross-device contract silently, in exactly the case the contract was written for.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Match the stated contract: when `_isPrefixOf` fails, log and raise, as the DAQ path does, instead of building a new object.
  - **F1.2** Weaken the premise for cameras: publish partials as snapshots and let getResult return a fresh object. Document that consumers must not rely on identity for `'frames'`. This removes `_finish`, `_isPrefixOf`, the `tryLock` skip and the fallback.

### F2. Exposure-gated frame settlement re-derives frameTimes()' edge rule and trigger predicate, and the copy has already diverged

- **Where:** acq4/devices/Camera/Camera.py:830–850 (`_preciseTimingApplies`, `_settledFrameCount`), 865–905 (`_ExposureEdges`), against 1036–1088 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** "Settled means final" for frames requires knowing which frames' times are final. The change answers that by re-implementing, incrementally, the logic in `_computeFrameTimes`: the int32 on-edge rule, the `triggerProtocol` start-high rule, and the "Normal trigger, no triggerProtocol means imprecise" predicate. Two definitions now have to stay in lock-step for the settled-is-final guarantee to hold, and nothing in the code ties them together. They already differ. `_ExposureEdges` documents and uses the off-edge as `exd < -0.5`, while `_computeFrameTimes` computes `offTimes` with `exd < 0.5` (every non-rising sample). This is harmless today only because `offTimes` feeds `txLen`/`expLen`, which nothing uses. If someone later changes the timing rule in `frameTimes()`, for example to use off-edges or to change the precise/imprecise condition, partial frames will be published as settled with times the final result then rewrites, and only the frozen-oracle tests would notice. The premise itself is reasonable: frames whose times will change should not be called settled. The cost comes from duplicating the rule rather than sharing it.
- **Importance:** 3. A real maintenance hazard on a guarantee the PR presents as central. There is no live bug today.
- **Action:** fix
- **Solutions:**
  - **F2.1** Extract the edge detection (on-edges, the start-high rule) and the "precise timing applies" predicate into one helper that both `_computeFrameTimes` and `_ExposureEdges` call.
  - **F2.2** Drop the incremental scanner: on each partial, count complete pulses on the settled prefix with the same helper `frameTimes()` uses. At ~200 partials per run, the O(n) rescan costs little.

### F3. Each partial that adds frames drops every derived cache on the shared object

- **Where:** acq4/devices/Camera/Camera.py:927–931, 940–945
- **Scope:** in-diff
- **Problem:** Because the partial object is the final object, `_updatePartial` clears `_arr`, `_marr` and `_frameTimes` whenever the settled frame count grows. A consumer that calls `asArray()`/`asMetaArray()`/`frameTimes()` on each partial re-concatenates every frame each time, which is quadratic over a run. The only in-tree live consumer reads just `frames()[-1]`, so this cost is latent.
- **Importance:** 2. Latent cost of the same-object premise. Matters only if a consumer starts reading the full array mid-run.
- **Action:** ignore
- **Solutions:**
  - **F3.1** If a mid-run consumer of `asArray()` appears, extend `_arr` with the new frames instead of discarding it.
