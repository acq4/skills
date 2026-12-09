# Review: acq4/devices/Camera/Camera.py, mini-rig@175c16b..claude/partial-task-results@8fe76c6 (premises lens)

### F1. "A settled frame must have final timing" drags a duplicate exposure-edge detector and a second timing predicate into the camera

- **Where:** acq4/devices/Camera/Camera.py:818-850 (`settleSpecs`, `_preciseTimingApplies`, `_settledFrameCount`), :865-905 (`_ExposureEdges`); the rule it mirrors is in `_computeFrameTimes` (:1013-1080)
- **Scope:** in-diff
- **Problem:** The contract is that a frame counts as settled only once the DAQ exposure samples that determine its time have settled. The only partial consumer of frames (Camera/taskGUI.py `_showLiveImage`) shows `frames[-1].data()` and never reads times. Frame pixels are final the moment the frame arrives. Only the time axis built by `frameTimes()`/`asMetaArray()` depends on exposure data. The premise ties pixel settlement to the time axis, and that costs:
  - A ~45-line stateful `_ExposureEdges` class. It re-implements the edge rule of `_computeFrameTimes`, so the two must be kept in sync by hand.
  - `_preciseTimingApplies()`, which repeats the triggerMode/triggerProtocol predicate already inside `_computeFrameTimes`.
  - A third branch in `settleSpecs`, plus a hold-back lag that shows up in the "won't update" report. In triggered modes the newest frame lags by up to an exposure.
  - Camera partials that now depend on a buffered 'exposure' channel being recorded.
  - The edge rule is not actually the same one. The docstring says it follows `frameTimes()`, but `frameTimes()` takes off-times as `exd < 0.5`, while `_ExposureEdges` uses `exd < -0.5`.
  - It requires each pulse to be complete (an on-edge followed by an off-edge, hence `_lastOff` and `bisect`). Yet `_computeFrameTimes` uses only on-edges for frame times; `offTimes`, `txLen` and `expLen` are computed and never used in `times`. A settled on-edge sample already fixes the frame time.
  A weaker version would settle 'frames' on arrival and report the time axis as provisional until `isComplete()`. The cost is that the MetaArray built from a partial would carry provisional times, which is why this is not a 4.
- **Importance:** 3 — the strong premise buys exactness of a time axis that no partial consumer reads, and costs about 100 lines plus a duplicated rule that already differs in detail.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Settle frames on arrival and treat times as provisional until complete (or a separate 'frameTimes' component).
  - **F1.2** Keep the gate but reduce `_ExposureEdges` to an on-edge counter. Frame time depends only on on-edges, so drop `_lastOff`, `completePulses` and the `bisect` import.
  - **F1.3** Pull the edge rule and the trigger predicate into helpers that `_computeFrameTimes` and `_ExposureEdges` share, so there is one definition.

### F2. The "partial result is the final result" identity contract carries two locks, silent skips and a fallback that breaks the contract

- **Where:** acq4/devices/Camera/Camera.py:626-632, 765-790 (`getResult`), 793-815 (`partialResult`), 938-950 (`_updatePartial`), 952-956 (`_isPrefixOf`)
- **Scope:** in-diff
- **Problem:** Returning one object that is filled in place forces a lot of machinery. There is a non-blocking `_partialLock`, a `_resultComplete` flag, a `tryLock` in `_updatePartial` that silently skips an update, and cache clearing. `getResult` also carries a branch that logs a warning and returns a *new* `CameraTaskResult` when the final frames do not extend the partial. That branch is exactly the identity violation the premise exists to rule out. The stated contract elsewhere is "loud failures: raise instead of returning a different object", and this path warns instead. For a plain Python frame list the identity is worth little. Handlers that hold the object only need `settlement()` and `frames()` to be consistent. If identity is a hard premise, the fallback should raise like the DAQ result does. If it is not, the prefix check and fallback are dead weight. Today the premise is kept in the happy path and quietly dropped in the unhappy one, so callers cannot rely on it.
- **Importance:** 3 — an unverifiable contract with a silent escape hatch; the cost shows up as concurrency state that is hard to reason about.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Raise in the non-prefix case, consistent with the "loud failures" rule, and drop the fallback construction.
  - **F2.2** Drop identity for cameras: have `partialResult()` return a small immutable snapshot (frames tuple plus settled count) built under `_partialLock`, and construct the final `CameraTaskResult` only in `getResult()`. That removes `_isPrefixOf`, `tryLock`, `_finish` and `complete=False`.

### F3. Camera partials ride DAQ chunks, so fixed-count and camera-only tasks need special cases that deliver nothing

- **Where:** acq4/devices/Camera/Camera.py:793-815 (`getattr(self._future, "peekAtResult", None)`), 820-822 (`math.inf` spec for `fixedFrameCount`)
- **Scope:** in-diff
- **Problem:** `partialResult` is called only on DAQ reader threads. A camera task with no buffered DAQ channel gets no partials, which the intent lists as a known limit. Fixed-count acquisitions are handled by duck-typing `peekAtResult` and by a `SettleSpec(math.inf, ...)`. Both exist only to say "frames never settle before the end". The cost is a duck-typed optional method on the future, plus a spec branch and a fake future in the tests, for a configuration that produces no live data.
- **Importance:** 2 — small code, but it is the camera paying for a premise (DAQ-driven cadence) that does not suit it.
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Give the frame future a real `peekAtResult` that returns `[]` for fixed-count runs, so the `getattr` goes away.
  - **F3.2** Record in the architecture-friction log that camera partials need their own cadence source if cameras ever run without buffered DAQ channels.

### F4. `validFrames` is promised on every result but missing exactly when there are zero frames

- **Where:** acq4/devices/Camera/Camera.py:966-977 (`info()`)
- **Scope:** in-diff
- **Problem:** The intent says every result records a valid count (`validSamples`/`validFrames`) so early stop can be added later. That is a speculative future-caller premise, and `info()` returns `{}` for an empty frame list, so the count is absent for the empty case. A later reader of `validFrames` has to handle both a missing key and a present key.
- **Importance:** 2 — easy fix, small impact.
- **Action:** fix
- **Solutions:**
  - **F4.1** Return `{"validFrames": 0, "preciseTiming": False}` when there are no frames.
  - **F4.2** Drop `validFrames` from the camera result until a consumer needs it, since `settlement()['frames']` already carries the count.
