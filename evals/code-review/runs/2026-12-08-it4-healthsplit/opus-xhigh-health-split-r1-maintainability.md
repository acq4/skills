# Maintainability review: acq4/devices/Camera/Camera.py

Change: `mini-rig` 175c16bf4865ef90eb7ad8f97aedd5739e20091d .. `claude/partial-task-results` 8fe76c61063b6a874f7cd31ecf585bdf91723002, limited to `acq4/devices/Camera/Camera.py` (+196 / -25). Line numbers are at head.

Lens: will the next person to read, debug or change this code understand it? I assumed the code works. I checked the stated intent against the code where it touches the camera.

### F1. Frame settlement is a second copy of frameTimes()' timing rules, linked only by docstrings on the copy, and nothing checks it

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 839–850 (`_settledFrameCount`), 865–903 (`_ExposureEdges`), 1036–1046 and 1057–1065 (`_computeFrameTimes` on-edge rule and trigger-mode branch), 776–781 (`getResult` checks frame identity only)
- **Scope:** in-diff
- **Problem:** "Settled means final" holds for camera frames only while three pieces of code agree:
  - the trigger-mode/exposure test in `_preciseTimingApplies` must match the branch in `_computeFrameTimes`;
  - the incremental edge detector in `_ExposureEdges` must match the vectorized on-edge rule in `_computeFrameTimes`;
  - the `triggerProtocol` "starts high" rule must match in both.

  The link is stated only on the new side (the `_preciseTimingApplies` docstring and the `_ExposureEdges` docstring). `_computeFrameTimes` has no comment saying other code depends on it. That function has an open invitation to change it: lines 1057–1063 carry a "Can we make a good guess about frame times even without having triggered the first frame?" comment and then a bare `pass`.

  Suppose someone fills in that branch so that Normal-mode frames take their times from exposure pulses. `_preciseTimingApplies()` still returns False for Normal mode, so frames settle the moment they arrive, carrying camera-timestamp times. The final result then gives the same frames different times. `getResult()` checks only that the final frame list extends the partial one by identity (`_isPrefixOf`), so nothing logs or raises. The DAQ side of this PR checks every settled value bit for bit and raises (`ResultAccumulator._finish`); the camera gets no equivalent check. `test_partial_frame_times_are_final_times` covers only the TriggerStart (`PRECISE`) mode. The test helper `completePulses` is a third copy of the rule.

  The person editing `frameTimes()` gets this wrong: nothing at the place they are editing says that live partial results depend on that branch and that edge rule.
- **Importance:** 4. It silently breaks the PR's core guarantee for cameras, and the code being relied on carries an unfinished branch that invites exactly the breaking edit.
- **Action:** fix
- **Solutions:**
  - **F1.1** Keep one source for each rule. `_computeFrameTimes` should ask the task the same question `_settledFrameCount` asks (for example, call `self._task._preciseTimingApplies()` instead of re-deriving the trigger-mode test). The on-edge rule should live in one helper (for example `_exposureOnEdges(ex, prev, startsHigh)`) that both `frameTimes()` and `_ExposureEdges.update` call.
  - **F1.2** As the minimum, put a comment at the `_computeFrameTimes` trigger-mode branch and its on-edge rule saying that `CameraTask._preciseTimingApplies` and `_ExposureEdges` mirror them and decide which frames are published as settled.
  - **F1.3** Before `_finish()` clears caches, if the partial had computed frame times, compare them with the final times of the same frames. On a mismatch, log and raise as `ResultAccumulator._fail` does.

### F2. getResult() can return a different object than partialResult() published, which contradicts its own docstrings and the PR's "loud failure" contract

- **Where:** acq4/devices/Camera/Camera.py:764–785 (fallback at 776–781), 906–911 (class docstring), 765 (`getResult` docstring)
- **Scope:** in-diff
- **Problem:** The `getResult` docstring says it returns "the object partialResult() returned, if any". The `CameraTaskResult` docstring says "getResult() completes the same object". The stated intent says that on disagreement `getResult()` "logs and raises instead of returning a different object", and `ResultAccumulator` does exactly that.

  The camera does the opposite. When the final frames do not extend the partial ones, it logs a warning and returns a new object. The old partial is never marked complete, so anyone still holding it (handlers, analysis modules) sees `isComplete()` stay False forever. The warning gives no frame counts, so someone debugging later learns only that it happened.

  The branch also appears unreachable with the real `FrameAcquisitionFuture`. `peekAtResult()` copies the same append-only list that the final `wait()` returns, and fixed-count futures publish no partial frames. Only `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` reaches it, by overwriting the fake future's private `_frames`. A reader trusting the docstrings will assume identity always holds. A reader comparing the camera with the DAQ device will not know which failure policy the feature intends.
- **Importance:** 3. Two devices in one feature handle the same broken invariant in opposite ways, and the docstrings describe only one of them.
- **Action:** fix
- **Solutions:**
  - **F2.1** Match the DAQ policy: log an error that includes the partial and final frame counts, then raise `RuntimeError`. Update the test to expect the raise.
  - **F2.2** If the fallback is deliberate, say so in both docstrings, include the counts in the warning, and mark the orphaned partial complete or failed so that holders can tell.

### F3. The `_ExposureEdges` docstring says it uses frameTimes()' edge rule, but frameTimes() uses a different off-edge rule and needs no off-edges at all

- **Where:** acq4/devices/Camera/Camera.py:865–872 (docstring), 895 (`exd < -0.5`), 901–903 (`completePulses`); compare 1048–1049 (`frameTimes` uses `exd < 0.5`)
- **Scope:** in-diff (the conflicting rule at 1048–1049 is outside the diff)
- **Problem:** The docstring claims: "Uses CameraTaskResult.frameTimes()' edge rule: ... (an off-edge, less by more than 0.5)." In `_computeFrameTimes` the off rule is `np.argwhere(exd < 0.5)`, which marks every flat sample as an "off" sample. Those `offTimes` feed only `txLen` and `expLen`, which are never used.

  Frame times come from on-edges alone. Settling frames only after each pulse's falling edge is therefore this class's own choice, and nothing states why. A reader who follows the cross-reference finds two different off-edge rules. They can't tell which one is the bug, or whether the falling-edge wait is load-bearing. They may "fix" one to match the other: either `< 0.5` here, which makes almost every sample an off-edge, or the dead code in `frameTimes`.
- **Importance:** 3. The docstring is the only map between the two implementations (see F1), and half of it is false.
- **Action:** fix
- **Solutions:**
  - **F3.1** Reword the docstring: on-edges follow `frameTimes()`'s rule, and off-edges are used only to wait until a pulse has ended. Add one line on why that wait is wanted, or say plainly that it is conservative.
  - **F3.2** If the falling-edge wait has no reason, settle frames on on-edges and drop `_lastOff`. This changes behaviour and the test `test_pulse_straddling_chunk_boundary_settles_on_its_falling_edge`, so confirm it with the author first.

### F4. The frames SettleSpec reports the exposure channel's delay as the frames' lag, but frames also wait for each exposure pulse to end

- **Where:** acq4/devices/Camera/Camera.py:818–829 (`settleSpecs`, 824–826); consumed at acq4/modules/TaskRunner/TaskRunner.py:53–58
- **Scope:** in-diff
- **Problem:** In precise-timing mode, `settleSpecs()['frames']` is `SettleSpec(exposure.delay, "waits for the exposure channel")`. A frame settles only after the settled exposure prefix passes its falling edge (F3), so its lag behind its own time (the on-edge) is the exposure delay plus the pulse width (plus readout).

  The TaskRunner `!` report prints `updateInterval + delay` as "expected lag". With a 100 ms exposure and 50 ms updates it shows about 52 ms, while frames actually trail by 150 ms or more. Someone tuning the update interval, or debugging why frames lag the curves, is told the wrong number.
- **Importance:** 2. The value is advisory and shown to users, and it is easy to correct.
- **Action:** fix
- **Solutions:**
  - **F4.1** Say in the reason that frames settle after each exposure ends, for example "settles after each exposure pulse ends; waits for the exposure channel". Alternatively, add the commanded exposure time when it is known.
  - **F4.2** If F3.2 is taken, the current value becomes accurate apart from readout.

### F5. Dead code in `_computeFrameTimes` emits numpy RuntimeWarnings on short traces, which partial results now produce routinely, and the new tests blanket-suppress them

- **Where:** acq4/devices/Camera/Camera.py:1048–1055 (`offTimes`, `txLen`, `expLen`, never used), 1020–1023 (`try: ... except: raise`, a no-op that the diff re-indents)
- **Scope:** outside-diff (1020–1023 is touched by the re-indent)
- **Problem:** `expLen = (offTimes[1:len(onTimes)] - onTimes[1:len(offTimes)]).mean()` takes the mean of an empty slice whenever only one on-edge has settled. Before this change that happened only for one-frame recordings. Now any consumer calling `frameTimes()` or `asMetaArray()` on an early partial gets "Mean of empty slice" and "invalid value" warnings.

  The new tests (`test_camera_partial_results.py`, `test_camera_task_mock.py`, outside the paths in scope) respond by ignoring every `RuntimeWarning` in autouse fixtures. That would also hide a real overflow or invalid-value warning from the new incremental code. The no-op `try/except: raise` costs nothing but reading time, and it was re-touched here.
- **Importance:** 2. It hides warnings and confuses the cross-reference in F3. It sits outside the diff but blocks pristine test output for this feature.
- **Action:** fix
- **Solutions:**
  - **F5.1** In a separate `refactor:` commit, delete `offTimes`, `txLen`, `expLen` and the no-op `try/except`. Then narrow or remove the RuntimeWarning suppression in the camera tests.

### F6. `info()['preciseTiming']` is only right after frameTimes() has run since the last cache clear, and the new docstring presents it as a plain fact

- **Where:** acq4/devices/Camera/Camera.py:927–931 (`_clearCaches` resets `_frameTimesPrecise`), 954–961 (`_finish` clears caches), 967–976 (`info()` docstring and body)
- **Scope:** in-diff
- **Problem:** `info()` reports `_frameTimesPrecise`. Every partial update that changes the frames, and `_finish()`, reset it to False. So `getResult().info()['preciseTiming']` is False in precise mode until something calls `frameTimes()` or `asMetaArray()`. The same holds for `info()` on any partial. `storeResult` is correct only because its tuple evaluates `asMetaArray()` before `info()`.

  The order dependence predates this change, but the new docstring ("Adds 'preciseTiming' and 'validFrames'") documents the key without that condition. An analysis-module author reading partials would trust it.
- **Importance:** 2. It is misleading metadata, and the fix is small.
- **Action:** fix
- **Solutions:**
  - **F6.1** Have `info()` call `self.frameTimes()` (under `self.lock`) before reading `_frameTimesPrecise`.
  - **F6.2** Alternatively, add to the docstring that `preciseTiming` is valid only after `frameTimes()`.

### F7. Fixed-count acquisition is detected two different ways in the same class

- **Where:** acq4/devices/Camera/Camera.py:809–811 (`getattr(self._future, "peekAtResult", None)` with its comment), 821 (`if self.fixedFrameCount is not None`)
- **Scope:** in-diff
- **Problem:** `settleSpecs()` decides "frames arrive only at the end" from `self.fixedFrameCount`. `partialResult()` decides the same thing by checking whether the future object happens to have `peekAtResult`.

  The reader has to work out that "a future without peekAtResult" means "fixed count". If the fixed-count path ever uses `acquireFrames(n=...)`, which returns a `FrameAcquisitionFuture` with `peekAtResult`, partials would start publishing frames. `settleSpecs()` would still tell the user that frames will not update until the task ends, and no error would show the disagreement.
- **Importance:** 2. Two encodings of one fact, with an easy fix.
- **Action:** fix
- **Solutions:**
  - **F7.1** Use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`, and drop the `getattr` and its comment.

### F8. The camera's settleSpecs() components include DAQ channel names that are not components of the camera result's settlement()

- **Where:** acq4/devices/Camera/Camera.py:818–829, 918 (`self._initSettlement(["frames"])`); acq4/util/partial_results.py:33–38 (SettlementMixin docstring)
- **Scope:** in-diff
- **Problem:** `Device.settleSpecs()` is documented as "{component: SettleSpec} for this task's partial-result components". For a camera it returns `exposure`, `trigger`, ... plus `frames`. But `CameraTaskResult.settlement()` has only `frames`; the channel counts live on `result.daqResult().settlement()`.

  A programmatic consumer that pairs each spec with `result.settlement()[component]` gets a `KeyError` on `exposure`. Nothing in the camera code says that DAQ components refer to the nested `daqResult()`.
- **Importance:** 2. It is a latent trap for the "programmatic consumers" the PR advertises, with no current victim.
- **Action:** fix
- **Solutions:**
  - **F8.1** Say in `CameraTask.settleSpecs`'s docstring that the DAQ channel components are settled on `daqResult()`.
  - **F8.2** Alternatively, have `CameraTaskResult.settlement()` merge in `daqResult().settlement()`.

### F9. `CameraTaskResult.__init__` repeats `_clearCaches()`' field list

- **Where:** acq4/devices/Camera/Camera.py:917–921, 927–931
- **Scope:** in-diff
- **Problem:** The four cache fields are initialised in `__init__` and reset in `_clearCaches()` as two separate lists. Someone adding a cache to `__init__` can miss `_clearCaches()`. Partial updates and `_finish()` would then serve a stale value, with nothing to flag it.
- **Importance:** 2. Easy, obvious fix.
- **Action:** fix
- **Solutions:**
  - **F9.1** Call `self._clearCaches()` from `__init__` in place of the four assignments.
