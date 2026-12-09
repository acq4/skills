# Bugs review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

I traced the core camera partial-result logic and found it sound. `_ExposureEdges` uses the same on-edge rule and the same start-high rule as `frameTimes()`. It looks only at settled samples, and it counts only on-edges that a later off-edge closes. So whenever frame i is published, its final time is `onTimes[i]`, and that on-edge is already settled. The unsettled tail of the DAQ row is zeros, so it adds no on-edge before the settled ones. The final frame list is always the same list object as the future's `_frames`, with more frames appended, so the partial frames are always a prefix of it. Calls to `partialResult()` never overlap: `Task._partialEmitLock` serializes them. `Task.stop()` stops every device first, which joins the DAQ reader threads, and only then calls `getResult()`. So `_finish()` cannot race `_updatePartial()`.

The findings below are where the camera departs from the stated contract, or where a failure path leaves things half done.

I could not run the camera tests in this sandbox: pytest-qt fails at configure with `module 'PyQt5' has no attribute 'QtCore'`.

### F1. Camera `getResult()` quietly returns a different object, and can block forever, where the stated contract says it should raise

- **Where:** acq4/devices/Camera/Camera.py:775–785, 949–961
- **Scope:** in-diff
- **Problem:** The stated intent says: "If settled values, layout or dtype disagree with the final data, or a chunk listener holds the result too long, `getResult()` logs and raises instead of returning a different object." `ResultAccumulator._finish` does exactly that. `CameraTask.getResult` does the opposite in two ways:
  - **Frame mismatch.** When the final frames do not extend the published partial frames (`_isPrefixOf` is False), it logs a *warning* and returns a new `CameraTaskResult`. The object that was handed to every partial handler, the docks and `AnalysisModule.newPartialFrame` is dropped without `_setComplete()`. Anything waiting for `isComplete()` on the live object waits forever, and the "the partial result *is* the final result" identity breaks without an error. The test `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` locks this behaviour in.
  - **Busy lock.** `_finish()` takes `self.lock` with a blocking `with`, and pyqtgraph's `Mutex.lock()` retries forever. A consumer that holds the result lock (for example `asMetaArray()` on the GUI thread) stalls `getResult()` with no timeout. That runs while `Task.stop()` holds `taskLock`, so a panic abort cannot stop the task meanwhile. The DAQ side gives up after `_FINISH_LOCK_TIMEOUT`.

  With today's frame future the prefix mismatch cannot actually happen. Even so, the fallback is the wrong kind of failure: quiet, when the PR promises a loud one.
- **Importance:** 3. It contradicts the PR's own loud-failure contract and silently breaks the same-object guarantee for consumers holding the partial.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** On a prefix mismatch, log an error and raise `RuntimeError`, as `ResultAccumulator._fail` does. Then `_finish` should use `self.lock.tryLock(timeout)` and raise on timeout. Update the test to match.
  - **F1.2** If the new-object fallback is intended for cameras, say so in the PR description, and call `_setComplete()` on the abandoned partial object so its holders are not left waiting.

### F2. A failing DAQ `getResult()` leaves the camera stopped and the frame future still open

- **Where:** acq4/devices/Camera/Camera.py:766–790
- **Scope:** in-diff
- **Problem:** `CameraTask.getResult` calls `DAQGenericTask.getResult(self)` first. This change makes that call raise by design: a settled-value or layout mismatch, or a listener holding the DAQ result longer than 2 s. When it raises, the rest of `getResult` is skipped:
  - `self._future.stop()` never runs.
  - The camera restore never runs. When `_dev_needs_restart and _dev_was_running`, `stop()` already called `dev.stopCamera()` and relies on `getResult` to call `dev.start()`, so the camera stays stopped after the task.

  `Task.stop()` catches the error and sets the camera result to None. With `storeData`, `storeResult()` then calls `getResult()` again; it raises again, and that exception escapes `Task.stop()`. The ordering is old, but the new raise paths make this a planned outcome rather than a freak one.
- **Importance:** 2. It only happens on the "should never happen" path, but it leaves hardware state half updated.
- **Action:** fix
- **Solutions:**
  - **F2.1** Put the future stop and the camera stop/restart block in a `try/finally` around the DAQ and frame collection, so a DAQ failure still restores the camera.

### F3. The `'frames'` SettleSpec understates lag in precise-timing mode

- **Where:** acq4/devices/Camera/Camera.py:818–829, 839–850, 901–903
- **Scope:** in-diff
- **Problem:** In precise-timing mode, `settleSpecs()` reports the frames delay as exactly the exposure channel's delay (0 for an undownsampled DI/AI line). But `_settledFrameCount` publishes a frame only once:
  - its pulse has a later off-edge (`completePulses`), which is at least the exposure time behind the acquisition edge, and
  - the frame itself has arrived from the camera (readout and transfer).

  With a 100 ms exposure, the TaskRunner's "expected lag" report says about 0 s, while frames actually trail by more than 100 ms. Separately, if the DAQ accumulator could not allocate a partial result (`_unavailable`), frames never settle during the run, yet the spec still reports a finite delay. The `!` report then fails to list frames as not updating.
- **Importance:** 2. The diagnostic UI is misleading; the data is unaffected.
- **Action:** fix
- **Solutions:**
  - **F3.1** Add the commanded exposure time to the delay, and describe the reason as "waits for each exposure pulse to end".
  - **F3.2** Or drop the off-edge requirement. A frame's final time depends only on its on-edge, as `frameTimes()` shows. This makes the existing delay accurate apart from frame arrival.

### F4. The `_ExposureEdges` docstring misstates the `frameTimes()` off-edge rule

- **Where:** acq4/devices/Camera/Camera.py:866–871 (versus 1048)
- **Scope:** in-diff
- **Problem:** The docstring says it uses `frameTimes()`' edge rule, including "an off-edge, less by more than 0.5". But `frameTimes()` detects off-edges with `exd < 0.5`, which matches every sample that is not rising. Only the on-edge rule matches. Behaviour is unaffected today, because `frameTimes()` only uses its off-times for the unused `txLen`/`expLen`. But a reader who trusts the comment may "align" one implementation to the other and break the partial and final equivalence.
- **Importance:** 1. A false claim about distant code; no runtime effect.
- **Action:** fix
- **Solutions:**
  - **F4.1** Say that the on-edge rule matches `frameTimes()` and that the off-edge rule (`< -0.5`) belongs to this class.

### F5. A zero-frame camera result records no `validFrames`

- **Where:** acq4/devices/Camera/Camera.py:967–977
- **Scope:** in-diff
- **Problem:** The intent says every result records `validFrames`. But `info()` returns `{}` when there are no frames, so a running camera result with nothing settled yet, or a final result with no frames, has no `validFrames` key. A programmatic consumer reading `info()['validFrames']` gets a `KeyError` instead of 0. Nothing is stored for zero frames (`asMetaArray()` is None), so only live readers are affected.
- **Importance:** 1. A small edge-case gap against the stated contract.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Return `{"validFrames": 0}` when there are no frames, or document that the key is present only when frames exist.
