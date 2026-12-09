# Correctness review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

I traced the camera's partial-result path end to end:

- `Manager.Task.emitPartialResults` (serialized, and called only from NiDAQ `_onChunk`) calls `CameraTask.partialResult`. That reads `ResultAccumulator.partialResult`, then `peekAtResult`, `_settledFrameCount` / `_ExposureEdges`, and `CameraTaskResult._updatePartial`.
- `Manager.Task.stop` stops every device, which joins the DAQ readers, and only then calls `CameraTask.getResult`, which runs `ResultAccumulator.getResult`, then `_isPrefixOf`, then `_finish`.

The core claim holds: a settled frame's time is its final time. In precise mode, `frameTimes()` gives frame i the time `onTimes[i]`. `_ExposureEdges` reproduces the on-edge rule and the startsHigh rule exactly, including int32 wraparound and chunk-boundary indexing. It counts only pulses whose rising edge falls in the settled prefix, and the DAQ result zero-fills the unsettled tail, so edges there can only land at indices >= n. `FrameAcquisitionFuture._frames` only ever grows, so the frame prefix is stable. The two locks never form a cycle: the reader takes `_partialLock` non-blocking and `result.lock` with `tryLock`, and `getResult` takes them blocking only after the readers are joined.

I ran `acq4/devices/Camera/tests/` in the `acq4-gl` env, with bytecode and pytest caches disabled so nothing was written to the worktree: 45 passed. A probe built from the same fakes confirmed F1 and F5. The findings below are all minor.

### F1. The camera's live-update report says frames will update when nothing can drive an update

- **Where:** acq4/devices/Camera/Camera.py:818–829; how it is consumed: acq4/Manager.py `Task.settleSpecs`, acq4/modules/TaskRunner/TaskRunner.py `partialUpdateReport`; the only emitter is acq4/devices/NiDAQ/nidaq.py:292
- **Scope:** in-diff
- **Problem:** Partial results are only emitted from a NiDAQ reader's `_onChunk`. Take a camera task that records no buffered DAQ input, for example a camera with no exposure or trigger lines configured, run in a protocol with no other DAQ input device. It never gets a partial. Yet `settleSpecs()` returns `{'frames': SettleSpec(0.0, 'camera timestamps')}`. The probe shows `partialUpdateReport(0.05, {'Camera': that})` returns `''`, so TaskRunner's red `!` stays hidden while the camera dock never updates. The PR lists "no buffered DAQ channels → no partials" as a known limit. The trouble is that the one indicator built to tell the user which components won't update says the opposite in exactly that case.
- **Importance:** 2 — the live-update report misleads the user in a plausible configuration, though no data is wrong.
- **Action:** log_friction
- **Solutions:**
  - **F1.1** At the Task level (`Manager.Task.settleSpecs`, or TaskRunner before building the report), add `'': SettleSpec(math.inf, "no DAQ input drives partial updates")` when no device task in the run has a chunk source.
  - **F1.2** In `CameraTask.settleSpecs`, report `frames` as `inf` when the camera has no buffered input channel of its own. This is simpler, but it is wrong in the other direction when another DAQ device in the same task drives chunks.

### F2. If the DAQ result fails, the camera is never stopped or restored

- **Where:** acq4/devices/Camera/Camera.py:764–791 (first statement at 767, restore block at 786–790), 852–853
- **Scope:** in-diff
- **Problem:** `getResult()` calls `DAQGenericTask.getResult(self)` first. That call now raises on purpose (`ResultAccumulator._fail`) on a settled-value, layout or dtype mismatch, or when a chunk listener holds the result for more than 2 s. If it raises, the rest of `getResult()` is skipped:
  - The block that stops the camera when the task started it never runs, so the camera keeps streaming after the task.
  - The block that restarts the camera never runs either. If `stop()` called `stopCamera()`, the camera stays stopped and the user's live view stays dead.
  - In that stopped case no further frame arrives to satisfy the `stopWhen` condition, so the frame monitor thread runs until its 10 s timeout and then fails the future.

  Manager logs the error and stores `None`. With `storeData`, `storeResult()` calls `getResult()` again, the same DAQ failure repeats, and the exception escapes `Manager.Task.stop`'s store loop, which has no try/except. The missing try/finally predates this change. What the change adds are the new raise paths, all of them "should never happen" invariants, and no test covers what happens to the camera when one fires.
- **Importance:** 2 — rare by design, but when it fires it leaves the camera hardware in the wrong state.
- **Action:** fix
- **Solutions:**
  - **F2.1** Wrap the result assembly in `try/finally` so `_future.stop()` and the camera stop/restart block always run. Add a test with a DAQ fake whose `getResult()` raises, and assert on `FakeCameraDev.calls`.

### F3. When the final frames don't extend the partial frames, the camera returns a different object instead of raising

- **Where:** acq4/devices/Camera/Camera.py:774–785, 949–952; acq4/devices/Camera/tests/test_camera_partial_results.py `test_final_frames_that_do_not_extend_the_partial_give_a_new_object`
- **Scope:** in-diff
- **Problem:** The stated intent says that when published settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object". The camera logs a *warning* and returns a new `CameraTaskResult`. The object already handed to docks and `AnalysisModule.newPartialFrame` never becomes `isComplete()`, and frames it published as settled turn out to be wrong without any error. The test shows this is deliberate. It is also arguably the safer choice for data, because raising makes Manager store `None` and lose every frame. Still, it is a different contract from the one the DAQ devices keep and the PR advertises. With `FrameAcquisitionFuture`, whose frame list only grows, the path is currently unreachable.
- **Importance:** 2 — the contract is inconsistent on an unreachable path.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Match `ResultAccumulator`: log at error level and raise `RuntimeError`.
  - **F3.2** Keep the behaviour that preserves the frames, log it at error level, and document the camera as an explicit exception to "the partial result is the final result".

### F4. The `_ExposureEdges` docstring describes an off-edge rule that `frameTimes()` doesn't use

- **Where:** acq4/devices/Camera/Camera.py:865–871 (compare with 1048)
- **Scope:** in-diff
- **Problem:** The docstring says the class uses `frameTimes()`'s edge rule, with an off-edge being a value "less by more than 0.5". `frameTimes()` actually computes `offTimes` with `exd < 0.5`, which matches every sample that isn't a rising edge. Those `offTimes` only feed `txLen` and `expLen`, and neither is ever used. Frame times therefore depend only on on-edges. Requiring a falling edge here is an extra, conservative condition for calling a pulse complete. It is not parity with `frameTimes()`. The code is right; the stated reason it is right is false.
- **Importance:** 2 — a false rationale on code whose partial and final results must agree bit for bit, and the fix is a one-line rewording.
- **Action:** fix
- **Solutions:**
  - **F4.1** Reword: the on-edge and startsHigh rules match `frameTimes()`, which is what makes the times final; the falling-edge requirement only marks a pulse as complete and is stricter than needed.

### F5. Early partials make `frameTimes()` / `asMetaArray()` emit numpy RuntimeWarnings, and the tests silence all of them

- **Where:** acq4/devices/Camera/Camera.py:1055, 1077; acq4/devices/Camera/tests/test_camera_partial_results.py:23–28
- **Scope:** outside-diff
- **Problem:** Take a precise-mode partial with one settled frame. Its trace has one on-edge, so `expLen` is the mean of an empty slice, and `framePeriod` divides by `len(times) - 1 == 0`. The probe recorded `Mean of empty slice.` and two `invalid value encountered in scalar divide` warnings. The returned times are unaffected, because `expLen` is unused and `framePeriod` is not applied when every settled frame has an on-edge. The code is old, but before this change it rarely saw such short traces. Now it does at the start of every run, for any partial consumer that calls `asMetaArray()`, which is the natural thing to call from `newPartialFrame`. The autouse `_quietMeans` fixture ignores every `RuntimeWarning` in the module, so it would also hide new ones.
- **Importance:** 1 — log noise only, and no current consumer calls these methods on partials.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Compute `txLen`/`expLen` only if they are used (they aren't), compute `framePeriod` only when some frame lacks an on-edge, and narrow the test filter to the specific messages.

---

Workspace check for the dispatch commit contract (this run changed no tracked file and made no commit; the branch is `main`, so the contract says not to commit):

```
$ git rev-parse --show-toplevel
/home/martin/src/acq4/skills
$ git branch --show-current
main
```
