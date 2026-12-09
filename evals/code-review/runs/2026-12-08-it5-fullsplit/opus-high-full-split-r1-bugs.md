# Bugs review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: bugs. Scope: `acq4/devices/Camera/Camera.py`. Line numbers refer to the head commit.

Checked and found sound:
- Partial frame times match the final ones for settled frames. In the precise path, settled frames number at most the complete pulses in the settled prefix, so `times[:n] = onTimes[:n]` reads only settled on-edges. The `triggerProtocol` / sample-0 rule matches `frameTimes()`.
- The partial path takes locks only non-blockingly (`_partialLock.acquire(blocking=False)`, `lock.tryLock()`), so a reader thread cannot deadlock against `getResult()`.
- `_ExposureEdges` is touched only under `_partialLock`, and it reads the settled count after the samples are written.

### F1. A final frame list that does not extend the partial one is downgraded to a warning and a different object, against the stated "loud failure" contract

- **Where:** acq4/devices/Camera/Camera.py:764–791 (esp. 775–785)
- **Scope:** in-diff
- **Problem:** The stated intent says that if settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object". `ResultAccumulator` does that for DAQ channels. `CameraTask.getResult()` does the opposite. When `_isPrefixOf(frames)` fails, it logs a warning, builds a new `CameraTaskResult`, and returns it. Partial-result consumers (TaskRunner camera dock, `AnalysisModule.newPartialFrame`, programmatic handlers) have already been handed the old object. That object never gets `_setComplete()`, so `isComplete()` stays False forever. The frames those consumers saw as "settled" are not the frames in the stored result, and the only signal is a log warning. The docstring at 765 ("the object partialResult() returned, if any") is also false on this branch.
- **Importance:** 3. Rare in practice, but it silently breaks the "settled means final / same object" guarantee the feature is built on.
- **Action:** fix
- **Solutions:**
  - **F1.1** Log an error and raise, as `ResultAccumulator._fail` does, instead of substituting a new object.
  - **F1.2** If a fallback object is really wanted, also mark the old partial object complete or failed, so holders can tell it is abandoned.

### F2. If the DAQ part of `getResult()` raises, the camera is never restored and the frame future never stops; this PR adds new ways for it to raise

- **Where:** acq4/devices/Camera/Camera.py:766–791
- **Scope:** in-diff
- **Problem:** `getResult()` calls `DAQGenericTask.getResult(self)` first. In this PR that call (through `ResultAccumulator._finish`) newly raises `RuntimeError` in two cases: settled values or layout disagree, or a chunk listener holds the lock longer than 2 s. When it raises, the rest of `getResult()` is skipped. That skips `self._future.stop()`, the frame collection, and the `_dev_needs_restart` / `_dev_was_running` block that restarts the camera. If the camera was running before a task that needed a restart, it stays stopped after the task. The indefinite `FrameAcquisitionFuture` monitor thread keeps running until its 10 s timeout fails it. `Manager.Task.stop` swallows the exception and sets the camera result to None, so the user sees only a stopped camera. The ordering existed before, but the PR turns a "never happens" path into a deliberate failure mode.
- **Importance:** 2. The new raise paths are meant to be rare, but when one fires it leaves hardware in the wrong state.
- **Action:** fix
- **Solutions:**
  - **F2.1** Put the future stop and the camera stop/restart in a `try/finally` around the DAQ result and frame collection, so a failure still restores the camera, then re-raise.

### F3. The 'frames' SettleSpec misdescribes how frames actually settle

- **Where:** acq4/devices/Camera/Camera.py:818–829, 839–850; frame delivery at 1340–1366 (`sleep(0.1)` at 1355)
- **Scope:** in-diff
- **Problem:** The TaskRunner `!` report shows expected lag from `settleSpecs()`, and the spec is wrong in two cases:
  - With no precise timing, frames are declared `SettleSpec(0.0, "camera timestamps")`. But `partialResult()` sees only frames the `FrameAcquisitionFuture` monitor has already collected, and the monitor sleeps 0.1 s whenever the queue is empty. A frame can therefore trail by up to about 100 ms plus transfer time, which is more than the 50 ms update interval the PR advertises.
  - With precise timing, frames inherit the exposure channel's delay. But a frame also waits for its pulse's falling edge (the whole exposure) and for delivery. If triggered mode records an exposure channel that shows no pulses (line unconnected or wrong polarity), `completePulses()` stays 0 and no frame settles during the run. The spec still advertises a finite delay, and the final `frameTimes()` quietly falls back to camera timestamps.
- **Importance:** 2. Settled data stays correct; only the lag report and the "won't update" warning mislead.
- **Action:** fix
- **Solutions:**
  - **F3.1** Account for the monitor's polling interval (and exposure length, where known) in the declared delay, or say in the reason that the delay is a lower bound.
  - **F3.2** Optionally, record a partial-result error when precise timing applies but no complete pulse has appeared after a meaningful amount of settled exposure data.

### F4. `frameTimes()` on early partial results emits numpy RuntimeWarnings

- **Where:** acq4/devices/Camera/Camera.py:1055, 1077
- **Scope:** in-diff
- **Problem:** Partial results are offered to programmatic consumers and analysis modules, which may call `frameTimes()` / `asMetaArray()`. In precise mode, the first partials usually hold one settled frame, and the exposure row (unsettled samples are zeros) usually holds one on-edge. Then `expLen = (offTimes[1:1] - onTimes[1:...]).mean()` triggers "Mean of empty slice", and `framePeriod = (times[-1]-times[0])/(len(times)-1)` computes 0/0 and triggers "invalid value encountered". The values are unused in that case, but the warnings repeat for each consumer call on every early partial. Before this PR the same code ran only once, on the final result, and only hit this for single-frame acquisitions.
- **Importance:** 2. Noisy output, no wrong data.
- **Action:** fix
- **Solutions:**
  - **F4.1** Compute `expLen`/`txLen` only when the slices are non-empty (they are otherwise unused), and use the camera-time fallback for `framePeriod` only when `len(times) > 1`.

### F5. `_ExposureEdges` docstring misstates the off-edge rule in `frameTimes()`

- **Where:** acq4/devices/Camera/Camera.py:865–871 vs 1048
- **Scope:** in-diff
- **Problem:** The docstring says it uses `frameTimes()`'s edge rule, where an off-edge is a drop of more than 0.5. `frameTimes()` actually computes off-times with `exd < 0.5`, which matches every sample that does not rise. Behavior is unaffected today: `frameTimes()` uses off-times only for the unused `txLen`/`expLen`, and `_ExposureEdges` uses true falling edges. A later reader who trusts the comment could still "align" the two and change settlement.
- **Importance:** 1. An unsound comment with no current behavioral effect.
- **Action:** fix
- **Solutions:**
  - **F5.1** Say only that on-edges follow `frameTimes()`'s rule and that off-edges are true falling edges (drop > 0.5).

### F6. A zero-frame result carries no `validFrames`

- **Where:** acq4/devices/Camera/Camera.py:967–977
- **Scope:** in-diff
- **Problem:** The intent says every result records `validFrames` for cameras. `info()` returns `{}` when there are no frames, so partial results before the first settled frame, and final results with no frames, carry no `validFrames` key, not even 0. A consumer that reads `info()['validFrames']` gets a KeyError on exactly the results where the count matters.
- **Importance:** 1. An edge case; the stored file has no frames entry anyway.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Return `{"preciseTiming": False, "validFrames": 0}` when there are no frames, if consumers are expected to rely on the key.
