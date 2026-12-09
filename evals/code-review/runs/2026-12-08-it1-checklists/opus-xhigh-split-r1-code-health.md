# Code-health review: acq4/devices/Camera/Camera.py

Change: `mini-rig` 175c16bf4865ef90eb7ad8f97aedd5739e20091d .. `claude/partial-task-results` 8fe76c61063b6a874f7cd31ecf585bdf91723002, limited to `acq4/devices/Camera/Camera.py`. Lens: code health. For context I also read the code around the change: `DAQGeneric/resultAccumulator.py`, `DAQGeneric.py`, `Laser.py`, the `Manager.Task` partial-result code, `Camera/taskGUI.py`, `MockCamera/mock_camera.py` and the camera tests.

### F1. Frame settlement copies frameTimes()' rules by hand into a second class

- **Where:** acq4/devices/Camera/Camera.py:831–837, 839–850, 865–903 (the copies); 1028–1046, 1057–1059 (the originals in `_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** The promise that settled frames have final times holds only while three facts stay the same in two places:
  - The "triggered" test: `_preciseTimingApplies` (833–836) and frameTimes (1057–1059).
  - "Exposure is recorded", spelled three ways: `"exposure" in self.bufferedChannels` (837), `daqResult.hasColumn(...)` (843) and `daqResult.hasColumn(...)` again in frameTimes (1030).
  - The on-edge rule, including the triggerProtocol sample-0 case: `_ExposureEdges.update` (885–894) and frameTimes (1037–1046).

  The copies live on CameraTask and the originals on CameraTaskResult. Nothing checks at runtime that they agree. ResultAccumulator compares published settled values with the final data (resultAccumulator.py:206), but CameraTask.getResult never compares settled frame times with the final ones. Take the next person who edits frameTimes, for example to fill in the `pass` branch for Normal trigger mode that its own comment suggests (1060–1063). They have to know to change `_ExposureEdges` and `_preciseTimingApplies` as well. If they don't, partials publish frame times that change later, and only `test_partial_frame_times_are_final_times`, which covers PRECISE mode only, would notice. The test module adds a third copy of the edge rule (`completePulses`).
- **Importance:** 3. The PR's main promise ("settled means final") rests here on a copy kept in step by hand, with no runtime check.
- **Action:** fix
- **Solutions:**
  - **F1.1** Write the shared pieces once, as a `_triggered(camCmd)` predicate and an on-edge helper that takes the previous sample, and have both frameTimes and `_ExposureEdges` call them.
  - **F1.2** Move the settled-frame count onto CameraTaskResult next to frameTimes. The rule and its incremental form then sit together, and CameraTask only asks the result.
  - **F1.3** In getResult, compare the settled frames' partial times with the final frameTimes() and fail loudly, as ResultAccumulator does for DAQ values.

### F2. `_ExposureEdges` waits for a falling edge that frameTimes() never uses, and its docstring says it matches frameTimes

- **Where:** acq4/devices/Camera/Camera.py:868–870 (docstring), 879, 895–897, 901–903 (`_lastOff`, `completePulses`); 1048–1055 (frameTimes' off-edges); 823–826 (frames SettleSpec)
- **Scope:** in-diff
- **Problem:** The docstring says the class uses frameTimes()' edge rule, where an off-edge is a drop of more than 0.5. That is not what frameTimes does:
  - frameTimes takes `exd < 0.5` (1048), which marks every sample that doesn't rise, not just falling edges.
  - Those offTimes go only into `txLen` and `expLen` (1052, 1055), which nothing reads. This dead code was already there before the change.
  - A triggered frame's time is `onTimes[i]` (1069), so it is final as soon as its on-edge is in the settled prefix.

  Requiring an off-edge after it costs three things:
  - Extra state: `_lastOff`, a list that stores every on-edge index, and `bisect`.
  - Every frame is held back by one exposure width.
  - settleSpecs reports only the exposure channel's own delay (826), so the lag shown in the TaskRunner report is too low.

  The false claim of parity misleads whoever next reads either function. `test_pulse_straddling_chunk_boundary_settles_on_its_falling_edge` fixes the extra delay in place as if it were required.
- **Importance:** 3. A comment claims an equivalence that nothing checks and that is false, and it stands guard over machinery the result doesn't need.
- **Action:** fix
- **Solutions:**
  - **F2.1** Count on-edges only. Drop `_lastOff`, the index list and `bisect`, and turn `completePulses` into an on-edge count with a matching name.
  - **F2.2** If the falling edge is needed for a reason frameTimes doesn't show, write that reason in the docstring, drop the parity claim, and add the exposure width to the frames SettleSpec.
  - **F2.3** While there, seed `_last` on the first chunk (0 with `startsHigh`, otherwise `ex[0]`) so `update()` has one code path instead of the special first-chunk branch (886–893).

### F3. Camera getResult handles a mismatch the opposite way from the DAQ accumulator, and its docstring promises more than it does

- **Where:** acq4/devices/Camera/Camera.py:765, 775–785, 954–961; compare acq4/devices/DAQGeneric/resultAccumulator.py:173–175, 190–191, 206–207
- **Scope:** in-diff
- **Problem:** The PR states one contract for every device result. The partial result is the final result, and if they disagree, getResult logs and raises instead of returning a different object. ResultAccumulator does exactly that, and it waits for its lock only for a bounded time. CameraTask.getResult behaves differently:
  - On a mismatch it logs a warning and returns a new CameraTaskResult. The object every partial handler already received is never completed.
  - `_finish` waits on `result.lock` with no time limit.
  - Its own docstring (765) says it returns the object partialResult() returned.

  As a result, consumers (TaskRunner docks, analysis modules, code that registers handlers) cannot rely on getting the same object back unless they know which device they are holding. The branch also guards against something FrameAcquisitionFuture does not do. Its frame list only grows, and it resolves with that same list (Camera.py:1328–1368), so partial frames are always a prefix of the final ones. `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` tests this behaviour on purpose, so it is a choice to confirm rather than a slip.
- **Importance:** 3. The same contract has two implementations with opposite failure policies.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Fail the way ResultAccumulator does (log, raise RuntimeError, bounded lock wait), ideally through one shared helper.
  - **F3.2** Keep the fallback, and say so in getResult's docstring, in `DeviceTask.partialResult`'s docstring and in the PR's stated contract.

### F4. Premise: camera frames count as settled only once their times are final

- **Where:** acq4/devices/Camera/Camera.py:793–850, 865–903; the only consumer is acq4/devices/Camera/taskGUI.py:126–132
- **Scope:** in-diff
- **Problem:** The PR applies "settled means final" to frame *times*, not just frame pixels. That decision is what forces F1 and F2:
  - `_ExposureEdges`, `_settledFrameCount`, `_preciseTimingApplies` and the SettleSpec derived from the exposure channel, about 60 lines in all.
  - Frames whose pixels are already final get held back.

  Nothing in the tree reads frame times mid-run. The only consumer of camera partials, `CameraTaskGui._showLiveImage`, shows `frames[-1].data()` and never reads times. No analysis module overrides `AnalysisModule.newPartialFrame` for cameras. Without this premise:
  - Frames settle on arrival in every mode, as the untriggered branch already does (827–828).
  - frameTimes() reports imprecise timing until the result is complete.
  - That code and the duplication in F1 go away.
  - The live image stops lagging by a DAQ chunk plus an exposure.
- **Importance:** 3. This is the requirement behind most of the complexity the change adds to this file, and nothing reads the times it protects.
- **Action:** ask_human
- **Solutions:**
  - **F4.1** Settle `'frames'` on arrival, and have frameTimes()/asMetaArray() of an incomplete result report imprecise timing.
  - **F4.2** Keep the premise, and record in CameraTaskResult's docstring which consumer needs final frame times mid-run.

### F5. Fixed-count mode is detected two ways: `getattr(self._future, "peekAtResult")` and `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:809–811 vs 821; acq4/devices/MockCamera/mock_camera.py:602–603 makes the same decision with `fixedFrameCount`
- **Scope:** in-diff
- **Problem:** partialResult guesses fixed-count mode from whether the future has a `peekAtResult` method. settleSpecs and MockCameraTask ask `self.fixedFrameCount`. If the fixed-count future ever gains `peekAtResult`, or the continuous one loses it, partials and settleSpecs disagree without any error. The test fakes have copied the guess (camera_fakes.py:53–54, "no peekAtResult()").
- **Importance:** 2. The fix is easy and obvious.
- **Action:** fix
- **Solutions:**
  - **F5.1** Use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()` and drop the explanatory comment.

### F6. The new per-run state isn't reset in configure(), unlike the DAQ and laser tasks in the same change

- **Where:** acq4/devices/Camera/Camera.py:629–632, 646–717; compare acq4/devices/DAQGeneric/DAQGeneric.py:297 and acq4/devices/Laser/Laser.py:843
- **Scope:** in-diff
- **Problem:** DAQGenericTask.configure resets its accumulator, and LaserTask.configure clears `_laserResult`, so a Manager Task that runs again starts clean. CameraTask sets `_resultComplete` and `_exposureEdges` only in `__init__`. If the same Task ran again, partialResult and getResult would return the first run's camera result next to a fresh DAQ result, and `_ExposureEdges` would carry the old scan position. `resultObj` already behaved this way before the change, and reusing tasks isn't supported yet (testpulse.py:144, "Can't reuse tasks yet"). The cost lands on whoever turns reuse on: they now have more stale state to find.
- **Importance:** 2
- **Action:** fix
- **Solutions:**
  - **F6.1** Reset `resultObj`, `_resultComplete` and `_exposureEdges` at the start of CameraTask.configure().

### F7. `_clearCaches()` repeats the cache setup in `__init__`

- **Where:** acq4/devices/Camera/Camera.py:918–921, 927–931
- **Scope:** in-diff
- **Problem:** The list of lazy caches is written out twice. A cache added in one place but not the other would stay stale across partial updates and `_finish`.
- **Importance:** 2
- **Action:** fix
- **Solutions:**
  - **F7.1** Call `self._clearCaches()` from `__init__` instead of repeating the assignments.

### F8. `_resultComplete` is a second copy of `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** getResult sets the flag and completes the result together, so the flag repeats something the result already tracks through SettlementMixin. It does no harm today.
- **Importance:** 1
- **Action:** ignore
- **Solutions:**
  - **F8.1** Replace it with a small property that returns `self.resultObj is not None and self.resultObj.isComplete()`.
