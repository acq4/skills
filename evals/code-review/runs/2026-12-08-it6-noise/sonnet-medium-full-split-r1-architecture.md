### F1. Exposure-edge detection is reimplemented incrementally beside frameTimes(), and the two already differ

- **Where:** acq4/devices/Camera/Camera.py:865-905 (`_ExposureEdges`), acq4/devices/Camera/Camera.py:1040-1056 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` claims to use "CameraTaskResult.frameTimes()' edge rule" but is a second copy of it. It treats an off-edge as a drop of more than 0.5 (`exd < -0.5`). `_computeFrameTimes` still uses `exd < 0.5`, which is true for every non-rising sample. The settle gate (which frames count as complete) and the final frame timing can therefore disagree about what a pulse is. Each future change to the exposure rule (new trigger modes, a different start-high rule) has to be made in both places, and nothing ties them together.
- **Importance:** 4 — the settle gate encodes the final-timing rule and must match it exactly, yet it lives in a separate class with no shared code.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move edge detection into one helper that both `_ExposureEdges` and `_computeFrameTimes` call. `_computeFrameTimes` would run it over the whole row and `_ExposureEdges` over each new chunk.
  - **F1.2** If the two rules are meant to differ, say so in the `_ExposureEdges` docstring. It currently says they are the same.

### F2. The "does precise timing apply" decision is encoded in three places

- **Where:** acq4/devices/Camera/Camera.py:822-836 (`_preciseTimingApplies`, `settleSpecs`, `_settledFrameCount`), acq4/devices/Camera/Camera.py:1058-1062 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `CameraTaskResult` decides whether to use exposure-channel timing from `triggerMode`, `triggerProtocol` and the presence of the exposure channel. `CameraTask._preciseTimingApplies` re-derives the same condition from `camCmd` so it can predict that decision. If the result changes how it chooses (for example, a new trigger mode), the settle logic silently stops matching what `frameTimes()` does. The task now also has to know the result's internal timing algorithm well enough to mirror it.
- **Importance:** 3 — the coupling is real but small and is documented by the docstring.
- **Action:** fix
- **Solutions:**
  - **F2.1** Have the result own the predicate (for example `CameraTaskResult.usesExposureTiming()`), and have both the task and `_computeFrameTimes` call it.

### F3. CameraTask now carries result-assembly and settlement state that belongs to the result

- **Where:** acq4/devices/Camera/Camera.py:626-632, 762-850 (`getResult`, `partialResult`, `_settledFrameCount`)
- **Scope:** in-diff
- **Problem:** The task owns `_resultComplete`, `_partialLock`, `_exposureEdges` and the prefix-compatibility check. It reaches into the result's private methods (`_isPrefixOf`, `_finish`, `_updatePartial`) while holding its own lock. The result also has its own recursive `lock`. `_updatePartial` uses `tryLock` and silently skips, while `partialResult` uses a non-blocking acquire and silently returns the old object. This is two layers of try-lock, and two completion flags: the task's `_resultComplete` and the result's `isComplete()`. Anyone changing how results are produced has to reason about both lock layers and both flags.
- **Importance:** 3 — it works, but the synchronisation machinery is the main cost for the next change.
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Make the result the single owner of its lifecycle. The task would call `result.update(arrivedFrames, daqResult, nSettled)` and `result.finish(...)`, and read completeness from `result.isComplete()`. That would remove `_resultComplete` and one lock layer.

### F4. Partial-result path depends on an optional, duck-typed future method

- **Where:** acq4/devices/Camera/Camera.py:809-812 (`getattr(self._future, "peekAtResult", None)`)
- **Scope:** in-diff
- **Problem:** The task probes the acquisition future for `peekAtResult` with `getattr`, and falls back to "no frames yet" for fixed-count futures. The settle spec for fixed-count acquisitions (`math.inf`) is set separately in `settleSpecs`. The two halves of the "fixed count gives no partial frames" rule are in different methods and depend on the future's concrete class. The future's interface is implicitly extended, and `MockCamera` and other camera classes depend on it.
- **Importance:** 2 — it is a small seam, but easy to break from either side.
- **Action:** log_friction
- **Solutions:**
  - **F4.1** Give the future types a common `peekAtResult()` (returning an empty list when frames only arrive at the end), and drop the `getattr` probe.
