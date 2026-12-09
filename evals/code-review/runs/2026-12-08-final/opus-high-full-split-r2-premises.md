# Premises review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: premises. Scope: acq4/devices/Camera/Camera.py only.

### F1. The rule that the partial result is the same object as the final result buys cameras almost nothing, and it is what makes the camera code complicated

- **Where:** acq4/devices/Camera/Camera.py:629–632, 764–816, 906–961, 1008–1012
- **Scope:** in-diff
- **Problem:** The PR's contract says device tasks publish the object `getResult()` will return, filled in place. For DAQ results that rule earns its keep: the result is one large array, and filling it in place avoids copying it on every partial. For a camera the result is a list of Frame references plus that same live DAQ array, so a fresh snapshot per partial would cost one list slice. Following the rule anyway is where most of the new camera complexity comes from:
  - `CameraTaskResult` becomes mutable, with `_updatePartial`, `_clearCaches`, `_isPrefixOf` and `_finish`.
  - `_updatePartial` uses a `tryLock` that silently skips an update whenever a reader holds `result.lock`.
  - `frameTimes()` now holds its lock for the whole computation, through a new `_computeFrameTimes` split.
  - `CameraTask` gains `_resultComplete` and a second lock, `_partialLock`, which `partialResult()` acquires non-blocking.
  - `getResult()` needs a check that the final frames extend the partial ones, plus a fallback for when they don't.
  
  Every cached array, MetaArray and set of frame times is thrown away on each partial and rebuilt from scratch by whoever asks next. No consumer of camera partials relies on identity. The camera dock (`taskGUI.py:120`) only uses `id(result)` together with the settled frame count to spot changes. The handler documentation (`Manager.Task.addPartialResultHandler`, `Device.handlePartialResult`) only says to read the settled part. Meanwhile `handlePartialResult` runs later on the GUI thread, so the reader thread is mutating the object while the GUI reads it. That is exactly the hazard the extra locking exists to manage.
- **Importance:** 3 — about 70 lines of concurrency-sensitive code serve a uniformity guarantee that cameras don't need and, per F3, don't fully keep.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Have `CameraTask.partialResult()` return a new immutable `CameraTaskResult(self, arrived[:n], daqResult, complete=False)` on each call. Then delete `_updatePartial`, `_isPrefixOf`, `_finish`, `_clearCaches`, `_resultComplete` and `_partialLock` (the edge-detector state can keep a small lock), and put back `getResult()`'s original single construction. The DAQ array inside each snapshot is still the live `TaskResultArray`, so nothing is copied. In the camera dock, change the key to `(settled frame count)` alone so a new snapshot with no new frames doesn't trigger a repaint.
  - **F1.2** If identity across all devices is a deliberate API promise (for example, so future consumers can wait on `isComplete()` of the object they were handed), write that down in the `addPartialResultHandler` docstring, so the cost is paid for a stated reason. Then also make F3's fallback honour it.

### F2. The camera's own rule for when a frame is settled requires a falling edge that the frame-timing code never uses, and its docstring wrongly claims it matches that code

- **Where:** acq4/devices/Camera/Camera.py:839–850, 865–903, 1040–1055
- **Scope:** in-diff
- **Problem:** "Settled means final" for frames is enforced by `_ExposureEdges`, a second, incremental edge detector with its own state (`_scanned`, `_last`, `_onEdges`, `_lastOff`, plus a bisect). It counts a frame as settled only after an on-edge followed by an off-edge ("complete pulses").
  - **The off-edge is not needed.** `frameTimes()` gives settled frame *i* the time `onTimes[i]`, which depends only on the rising edge. It uses off-edges only for `txLen`/`expLen`, which are computed and never used. Requiring the falling edge adds state and delays each frame by one exposure, without making any frame time more final.
  - **The docstring is wrong.** It says the class "Uses CameraTaskResult.frameTimes()' edge rule … an off-edge, less by more than 0.5". `frameTimes()` actually takes off-times with `exd < 0.5` (line 1048), which matches every sample that isn't rising. The tests' `completePulses` oracle uses the same invented rule, so they check the detector against itself, not against `frameTimes()`.
  - **Two rules to keep in step.** The on-edge rule (int32 cast, `> 0.5`, sample 0 counts when `triggerProtocol` is set) now lives in two places, and a change to `frameTimes()` would not move the settledness rule with it.
- **Importance:** 3 — an unneeded part of the requirement adds stateful code and a false claim about how it lines up with the timing code.
- **Action:** fix
- **Solutions:**
  - **F2.1** Settle frames on rising edges only (`min(nArrived, number of on-edges in the settled prefix)`), drop `_lastOff` and the bisect, and fix the docstring to describe only the on-edge rule.
  - **F2.2** Move on-edge detection into one helper (for example `_exposureOnEdges(ex, startsHigh)`) that both `frameTimes()` and the settled count call. Either keep it incremental over newly settled samples, or rerun it over the settled prefix if that proves cheap enough at the rig's exposure sample rate.

### F3. `getResult()` returns a different object with only a warning, though the stated contract is to fail loudly, and the fallback looks unreachable

- **Where:** acq4/devices/Camera/Camera.py:775–785, 949–952
- **Scope:** in-diff
- **Problem:** The stated intent says that when settled values or layout disagree with the final data, `getResult()` "logs and raises instead of returning a different object". The camera instead logs a warning and returns a new `CameraTaskResult`. Anyone still holding the published partial then holds an object that never completes. Separately, `AcquireFramesFuture.peekAtResult()` returns a copy of the same append-only `_frames` list that `wait()` resolves to. The fixed-count path publishes no frames at all. So `_isPrefixOf` can never be False with the futures this code actually uses, which makes this defensive code for a case that can't happen, and it contradicts the contract it claims to protect.
- **Importance:** 3 — the stated loud-failure promise doesn't hold for cameras, and the code that breaks it carries a cost for no case that occurs.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** If identity stays (F1.2), raise as the DAQ accumulator does, or drop the check and `_isPrefixOf` and rely on the future's append-only list.
  - **F3.2** If F1.1 is taken, the question disappears: `getResult()` builds the final object once and makes no identity promise.

### F4. `validFrames` in the stored camera metadata always equals the frame count, so it records nothing

- **Where:** acq4/devices/Camera/Camera.py:967–977, 852–862
- **Scope:** in-diff
- **Problem:** The intent says every result records `validFrames`, by analogy with the DAQ's `validSamples`. `info()` sets it to `len(self._frames)`, and `storeResult()` writes it next to a MetaArray whose Time axis has exactly that many frames. The DAQ field is justified by future early stopping, where an array can be longer than its valid data. The camera's frame list is never padded, so the field can't differ from the array length, yet it becomes a permanent key in stored files.
- **Importance:** 2 — small, but it is a file-format field that will be expensive to remove later.
- **Action:** ask_human
- **Solutions:**
  - **F4.1** Leave `validFrames` out of the camera info, or add it only once camera results can hold padded or unsettled frames.
