# Architecture review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

### F1. The camera's partial/final contract is different from the DAQ one and lives inline instead of in a component like `ResultAccumulator`

- **Where:** acq4/devices/Camera/Camera.py:764–791, 793–816, 933–961
- **Scope:** in-diff
- **Problem:** The stated contract says device tasks return the object they published as partial, completed, and that `getResult()` "logs and raises instead of returning a different object". DAQ tasks get that from `ResultAccumulator`: it checks settled values against the final data, raises `RuntimeError` on a mismatch, and waits for a busy chunk listener with a timeout. The camera keeps its own version of the logic spread across `CameraTask` and `CameraTaskResult`, and it behaves differently in three ways:
  - When frames don't line up (`_isPrefixOf` false), it logs a warning and quietly returns a *new* object (line 778). Docks and analysis modules still hold the partial object, which never completes.
  - It checks that the frame *objects* match, but not that the settled frame times stay the same once the final `daqResult` replaces the partial one. "Settled means final" is enforced for DAQ channels and only assumed for frames.
  - `_updatePartial` skips the update when the result lock is busy, while the DAQ side waits with a timeout and fails loudly.

  Anyone changing the partial-result contract (adding a check, changing failure handling, adding early stop) now has two versions to keep in step, and a consumer can't rely on one rule for every device.
- **Importance:** 4. It breaks the PR's own stated rule for one of the three device types it covers, and the code is shaped so the two versions will keep drifting apart.
- **Action:** fix
- **Solutions:**
  - **F1.1** Make the camera follow the DAQ failure rule: log and raise when the final frames don't extend the published ones, and check that settled frame times stay the same under the final `daqResult`.
  - **F1.2** Move the "settle in place, finish once, check against final" steps into a small shared helper (or a `SettlementMixin` method) that both `ResultAccumulator` and `CameraTaskResult` use. Each device then supplies only how to count settled items and how to compare them.

### F2. The rule for working out frame timing from the exposure channel now exists twice, and the copies already disagree

- **Where:** acq4/devices/Camera/Camera.py:831–851 (`_preciseTimingApplies`, `_settledFrameCount`), 865–905 (`_ExposureEdges`), 1012–1080 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** Whether a frame counts as settled depends on knowing which rule `frameTimes()` will use and which exposure edges it will see. The change copies that knowledge instead of sharing it:
  - `_preciseTimingApplies` rebuilds the trigger-mode/`triggerProtocol` condition (compare 1059) and swaps the `daqResult.hasColumn` test for a `bufferedChannels` test.
  - `_ExposureEdges` rebuilds the edge detection, including the special case where the first sample is already high (1045). Its docstring says it "uses frameTimes()' edge rule".

  The copies already differ. `_ExposureEdges` counts an off-edge at `exd < -0.5`, while `_computeFrameTimes` uses `exd < 0.5` (line 1048), which also matches every flat sample. Today `offTimes` only feeds values nothing uses, so the results come out the same. But anyone who edits frame timing in `_computeFrameTimes` (for example, finishing the "Normal mode" guess at 1059 or starting to use `offTimes`) must know to edit `_ExposureEdges` and `_preciseTimingApplies` too. If they don't, frames get marked as settled before their times are final. Nothing connects the two besides a docstring.
- **Importance:** 4. Settledness for cameras rests on these copies matching, and they already disagree.
- **Action:** fix
- **Solutions:**
  - **F2.1** Pull out one function that finds the edges and one predicate for whether precise timing applies. Have `_computeFrameTimes` and `_ExposureEdges` both call them (the incremental class can call the edge function on each newly settled slice).
  - **F2.2** At minimum, add a test that runs both against the same exposure traces, so the two copies can't drift apart unnoticed.

### F3. Two layers of try-lock-and-skip locking drop partial updates without telling anyone

- **Where:** acq4/devices/Camera/Camera.py:793–816 (`_partialLock.acquire(blocking=False)`), 933–947 (`self.lock.tryLock()`), 980–1001 (`asArray`/`asMetaArray`/`frameTimes` holding `self.lock`)
- **Scope:** in-diff
- **Problem:** Because the result is mutated in place on the reader thread, every reader method of `CameraTaskResult` must now take `self.lock`. The writer gives up when it can't get the lock. So when a consumer holds the lock for a long call on the GUI or analysis thread (`asMetaArray()` concatenates every frame and works out frame times), the camera's settlement silently stops moving forward for the whole call. Nothing records it in `Task.partialResultErrors`, and the partial still goes out with stale counts. The DAQ path, by contrast, waits with a bounded timeout and reports failure. The cost lands on consumers (they can't tell "no new frames" from "update skipped") and on whoever later tunes how often partials go out.
- **Importance:** 3. These are new concurrency mechanics whose failure mode can't be seen; a reviewer should weigh them, though skipping is a deliberate choice that keeps the reader thread from blocking.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Build a new frames/times snapshot outside the lock and swap it in under a short lock, so readers never block the writer for long and nothing needs skipping.
  - **F3.2** If skipping stays, count the skipped updates and report them through the same channel the DAQ side uses (`partialResultErrors`, or the `!` report).

### F4. "Fixed frame count gives no partial frames" is encoded two different ways

- **Where:** acq4/devices/Camera/Camera.py:809–811, 820–821
- **Scope:** in-diff
- **Problem:** `settleSpecs()` decides that frames don't update by checking `fixedFrameCount is not None`. `partialResult()` decides by checking whether the future happens to have a `peekAtResult` method, via `getattr`, i.e. a test on the type of the future object. If a fixed-count driver ever returns a `FrameAcquisitionFuture`, or the other way round, the TaskRunner `!` report and the frames actually published will disagree.
- **Importance:** 2. It's a small inconsistency with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Make `partialResult()` use the same `fixedFrameCount` check as `settleSpecs()` (or call one shared helper) instead of checking what the future object supports.
