# Maintainability review: acq4/devices/Camera/Camera.py, mini-rig (175c16bf) .. claude/partial-task-results (8fe76c61)

### F1. `_ExposureEdges` says it uses frameTimes()' edge rule, but its off-edge rule exists only in `_ExposureEdges`, and nothing explains why settlement waits for the falling edge

- **Where:** acq4/devices/Camera/Camera.py:865–871, 895–903, 839–850; compare 1048–1055
- **Scope:** in-diff
- **Problem:** The class docstring says it "Uses CameraTaskResult.frameTimes()' edge rule", and defines that rule to include an off-edge where the value falls by more than 0.5. frameTimes() has no such rule. Its off-times use `exd < 0.5` (line 1048), which matches every sample that does not rise. Those off-times feed only `txLen` and `expLen`, which nothing reads. Frame times come from on-edges alone, so a frame's time is final as soon as its on-edge has settled. Waiting for a later falling edge (`completePulses()`, and `_settledFrameCount()`, whose docstring says "have final times") is a deliberate extra delay; `test_pulse_straddling_chunk_boundary_settles_on_its_falling_edge` pins it. The code never says why. A maintainer who trusts the docstring will think the falling edge affects frame times. They might "align" `_ExposureEdges` with frameTimes' `< 0.5`, which makes every flat sample an off-edge and quietly removes the wait. Or they might "fix" frameTimes' `< 0.5` because they think settlement depends on it. A maintainer who reads frameTimes first will conclude the falling-edge wait does nothing and delete it, without knowing what it was meant to protect. The test helper `completePulses` in test_camera_partial_results.py repeats the same wrong attribution ("Pulses ... that frameTimes() would see as complete").
- **Importance:** 3. The docstring is false about the function it cites, and the logic it describes decides when frames are published.
- **Action:** fix
- **Solutions:**
  - **F1.1** Reword the docstring. On-edges and the startsHigh rule follow frameTimes(). The `< -0.5` off-edge rule belongs to this class. Add one line saying why a frame waits for its pulse's falling edge.
  - **F1.2** If no such reason holds up, settle frames on settled on-edges and drop the off-edge tracking.

### F2. getResult()'s fallback returns a different object, which contradicts its own docstring and the PR's loud-failure rule, and the published partial is never completed

- **Where:** acq4/devices/Camera/Camera.py:765, 775–785
- **Scope:** in-diff
- **Problem:** The docstring says getResult() returns "the object partialResult() returned, if any". When `_isPrefixOf()` fails, it logs a warning and returns a new CameraTaskResult instead. DAQ results that disagree with their published settled values log an error and raise (`ResultAccumulator._fail`). The stated intent says every result behaves that way ("raises instead of returning a different object"). TaskRunner docks and analysis modules already hold the abandoned partial, and it never gets `_setComplete()`, so its `isComplete()` stays False forever. Picture someone debugging a camera dock stuck on a stale partial, or a consumer waiting on `isComplete()` of the object it was given. The docstring tells them this cannot happen, and the warning gives no frame counts. With the real FrameAcquisitionFuture the path looks unreachable: `peekAtResult()` copies the same list that `wait()` resolves with, and frames are only appended. So a reader cannot tell whether this is a supported outcome or a guard. Only `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` shows it is intended, by swapping the fake future's frame list.
- **Importance:** 3. The docstring is wrong on this path, and the camera's failure policy silently differs from the one documented for every other device.
- **Action:** fix
- **Solutions:**
  - **F2.1** Handle it the way the DAQ side does: log an error with the settled and final frame counts, then raise. Every device then follows one policy.
  - **F2.2** If cameras are meant to return a new object, say so in getResult()'s docstring. Put the counts in the warning, and say that the earlier partial is left incomplete.

### F3. Whether frames arrive during the run depends on `getattr(future, "peekAtResult")`, a silent fallback that settleSpecs() does not share

- **Where:** acq4/devices/Camera/Camera.py:809–811, 821–822
- **Scope:** in-diff
- **Problem:** partialResult() uses duck typing: a future without `peekAtResult` yields no frames. settleSpecs() answers the same question with `self.fixedFrameCount is not None`. The comment explains the fixed-count case, but the code never checks for it.
  - If `peekAtResult` is renamed (mock_camera.py also calls it), or a camera's acquisition future stops providing it, every partial carries zero frames. settleSpecs() still promises `SettleSpec(0.0, "camera timestamps")`. Nothing is logged, nothing goes into `Task.partialResultErrors`, and the TaskRunner `!` report does not list frames, because `spec.updates` is True.
  - If fixed-count acquisitions move to FrameAcquisitionFuture (`acquireFrames(n=...)`), partials start publishing frames while settleSpecs() still says they arrive only at the end.

  A maintainer has to work out for themselves that the getattr stands in for "fixed frame count".
- **Importance:** 3. A future mismatch would fail silently, and partial-result consumers would see nothing to explain it.
- **Action:** fix
- **Solutions:**
  - **F3.1** Use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`. This is the same check settleSpecs() uses. A missing method then raises, and `Task.emitPartialResults()` records that in `partialResultErrors`.

### F4. frameTimes() gives no hint that two new functions copy its rules, and only one trigger mode checks that the copies match

- **Where:** acq4/devices/Camera/Camera.py:831–837, 865–871; compare 1041–1046, 1057–1059
- **Scope:** in-diff (this change moved frameTimes' body into `_computeFrameTimes` and re-indented it)
- **Problem:** `_preciseTimingApplies()` restates frameTimes()' "triggered, or triggerProtocol" check, and `_ExposureEdges` restates its on-edge and startsHigh rules. Their docstrings say so, but `_computeFrameTimes`, which is the reference implementation, says nothing. The next person to change how frameTimes() finds exposure pulses or decides on precise timing won't know settlement has to change too. If the two drift apart, partial frames carry times that differ from the final ones, which is exactly what "settled means final" rules out. The only test comparing partial and final frame times, `test_partial_frame_times_are_final_times`, runs in PRECISE mode only. In triggerProtocol/startsHigh mode, settlement is checked only against the test's own re-implementation (`completePulses`), never against frameTimes().
- **Importance:** 2. The coupling holds today, but it is documented in one direction only and only partly tested.
- **Action:** fix
- **Solutions:**
  - **F4.1** Move the trigger check and the on-edge rule into module-level helpers, and have both `_computeFrameTimes` and the settlement code call them.
  - **F4.2** Or add one line in `_computeFrameTimes` that points to `_preciseTimingApplies` and `_ExposureEdges`, and run the partial-vs-final frame-time test in triggerProtocol mode as well.

### F5. `info()['preciseTiming']` depends on whether frameTimes() has run since the last update, and the rewritten docstring doesn't say so

- **Where:** acq4/devices/Camera/Camera.py:967–977, 927–931, 943–945, 959
- **Scope:** in-diff
- **Problem:** info() reports `self._frameTimesPrecise`. That is a cache: only frameTimes() sets it, and `_clearCaches()` resets it to False on every partial update and again in `_finish()`. The new docstring ("Adds 'preciseTiming'") presents it as a plain fact about the result. Someone writing a newPartialFrame or partial-result handler who reads `result.info()['preciseTiming']` gets False on a precisely timed run, unless they called frameTimes() or asMetaArray() after the latest update. storeResult() gets the right value only because its dict literal calls `asMetaArray()` before `info()`. The order dependence predates this change, and the legacy-oracle tests pin it. What is new is that partial results expose it through a new API, and every chunk resets it.
- **Importance:** 2. It is an easy trap for authors of partial-result consumers, and fixing the docstring takes one line.
- **Action:** fix
- **Solutions:**
  - **F5.1** Add to the docstring that 'preciseTiming' is valid only after frameTimes() or asMetaArray() has run on the current contents.
