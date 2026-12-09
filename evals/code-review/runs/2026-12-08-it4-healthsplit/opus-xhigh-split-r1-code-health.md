# Code-health review: acq4/devices/Camera/Camera.py

Range: `mini-rig` 175c16bf .. `claude/partial-task-results` 8fe76c61. Lens: code health. Line numbers are at head.

### F1. The settle logic keeps hand-made copies of frameTimes()' timing rules

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 865–903 (`_ExposureEdges`), 818–829 (`settleSpecs`), which copy 1037–1046 and 1057–1059 (`_computeFrameTimes`); acq4/devices/Camera/tests/test_camera_partial_results.py:31–43 (`completePulses`)
- **Scope:** in-diff
- **Problem:** Whether a frame counts as settled depends on three facts that `_computeFrameTimes()` decides: which trigger modes take times from the exposure channel, what counts as a rising edge, and the triggerProtocol rule that sample 0 can be an edge. The change copies each fact instead of sharing it:
  - `_preciseTimingApplies` restates the trigger-mode condition. It also tests `"exposure" in bufferedChannels` where frameTimes tests `daqResult.hasColumn`.
  - `_ExposureEdges.update` restates the edge threshold and the sample-0 case.

  The only link between the copies is two docstrings: "True if frameTimes() will take frame times from the exposure channel" and "Uses frameTimes()' edge rule". The test of settled counts checks against `completePulses`, a third copy of `_ExposureEdges`' rule, not against frameTimes(). Only `test_partial_frame_times_are_final_times` ties partial times to frameTimes(), and only in PRECISE mode. frameTimes() has unfinished work flagged in its own code: the Normal-mode guess at 1060–1063, and `txLen`/`expLen`, which are computed and never used. Someone who changes it gets no signal that the settle logic must change too. The failure would be silent: frames published as settled with times that change in the final result, which breaks the camera's "settled means final" guarantee.
- **Importance:** 3 — the failure would be silent and would break the camera's core guarantee. But frameTimes() has been stable for years, and the frozen legacy oracle makes any change to its output visible.
- **Action:** fix
- **Solutions:**
  - **F1.1** Make frameTimes() and the settle logic share code. Use one predicate for "times come from the exposure channel", taking camCmd and whether exposure was recorded. Use one rising-edge function, called by `_computeFrameTimes` and by `_ExposureEdges.update` (which passes in the previous sample it carried over).
  - **F1.2** At minimum, extend `test_partial_frame_times_are_final_times` to triggerProtocol mode and the camera-timestamp modes. Check settled counts against frameTimes()' own output instead of `completePulses`.

### F2. getResult() handles a partial/final frame mismatch differently from the DAQ side, and the mismatch cannot happen

- **Where:** acq4/devices/Camera/Camera.py:775–785 (getResult), 949–952 (`_isPrefixOf`), 954–961 (`_finish`); compare acq4/devices/DAQGeneric/resultAccumulator.py:173–175, 190–191, 200–207; acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** The stated contract ("Loud failures"), as ResultAccumulator implements it, covers the case where the final data cannot complete the published object. getResult() logs an error and raises, so the object consumers got while the task ran *is* the result. CameraTask breaks this contract in two ways:
  - It logs a warning and returns a new CameraTaskResult.
  - `_finish` waits on `result.lock` with no timeout. ResultAccumulator gives up after `_FINISH_LOCK_TIMEOUT`.

  So one cross-device contract has two policies. Anyone reading TaskRunner or AnalysisModule code ("the live object the final frame will carry") has to know that cameras are the exception. The branch also guards a state that cannot occur:
  - FrameAcquisitionFuture only appends frames, and `_resolveOnStop` drains the queue without reordering.
  - `peekAtResult()` returns a snapshot that is a prefix of the final list.
  - Fixed-count partials hold no frames.

  So `_isPrefixOf`, the warning, the new-object path, and a test that pins the divergent behaviour all exist for an impossible case. Maintainers have to read and keep this path, and it teaches the wrong policy to anyone who copies it.
- **Importance:** 3 — an inconsistent failure policy plus dead defensive code. It is unreachable today, so users see no harm.
- **Action:** fix
- **Solutions:**
  - **F2.1** Drop the mismatch branch. getResult always calls `_finish` on `self.resultObj`, creating an empty one if no partial was ever taken. Then remove `_isPrefixOf` and `test_final_frames_that_do_not_extend_the_partial_give_a_new_object`.
  - **F2.2** If the guard stays, make it fail the way ResultAccumulator does: log an error, raise RuntimeError, and time out on the result lock.

### F3. Holding frames back for exposure timing serves a guarantee no partial consumer reads yet

- **Where:** acq4/devices/Camera/Camera.py:806–813, 818–850, 865–903; consumers acq4/devices/Camera/taskGUI.py:126–131, acq4/modules/TaskRunner/analysisModules/AnalysisModule.py:24
- **Scope:** in-diff
- **Problem:** Most of the camera's new machinery exists so that `frameTimes()`/`asMetaArray()` return final times on a *partial* result. That covers `_ExposureEdges`, `_preciseTimingApplies`, `_settledFrameCount`, the three-way `settleSpecs`, the synthetic exposure-trace fakes, and about half of the camera partial tests. The pixel data are final as soon as a frame arrives. The only partial consumer in the tree, `CameraTaskGui._showLiveImage`, reads `frames()[-1].data()` and never reads times. `AnalysisModule.newPartialFrame` is a no-op that nothing overrides.

  Without this premise, partialResult would publish every arrived frame, as camera-timestamp mode already does. 'frames' would settle with delay 0 except for fixed counts, and F1 and F4 would disappear. The price is a carve-out in the "settled means final" contract: times of the newest frames could change until `isComplete()`. Whether that carve-out is acceptable is a product decision.
- **Importance:** 3 — this is the largest simplification available in this file. It trades against a uniform contract the author chose on purpose.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Ask whether partial frame times must be final now. If not, settle frames on arrival and document that frame times are final only once the result is complete.
  - **F3.2** Alternatively, settle 'frames' (pixels) on arrival and add a separate 'frameTimes' component that waits for exposure data. The live view is then not held back, but the timing machinery stays.

### F4. `_ExposureEdges` waits for falling edges that frame times do not depend on, and its docstring credits that off-edge rule to frameTimes(), which uses a different one

- **Where:** acq4/devices/Camera/Camera.py:866–871, 879, 895–897, 901–903, against 1048 and 1069–1071; acq4/devices/Camera/tests/test_camera_partial_results.py:93–102
- **Scope:** in-diff
- **Problem:** frameTimes() sets frame i's time to the i-th rising edge (1069–1071). Once that edge is among the settled samples, the time is final. `completePulses()` also waits for a later falling edge. That adds `_lastOff`, `bisect` and an off-edge threshold, but changes no frame time. The docstring says the class uses "CameraTaskResult.frameTimes()' edge rule", with an off-edge being a drop of more than 0.5. frameTimes() actually takes off-edges at `exd < 0.5` (1048), which matches every sample that is not a rising edge. So the copies have already drifted. A maintainer who trusts the docstring will reason wrongly about equivalence, or "fix" one side to match the other. `test_pulse_straddling_chunk_boundary_settles_on_its_falling_edge` locks in the extra wait as if frame times needed it.
- **Importance:** 3 — the docstring is false on the helper that the guarantee rests on, and the extra state does nothing.
- **Action:** fix
- **Solutions:**
  - **F4.1** Count rising edges only (`completePulses` returns `len(self._onEdges)`). Drop the off-edge tracking and update the falling-edge test.
  - **F4.2** If the falling-edge wait is intended, for example to pair frames only with exposures that have ended, say so in the docstring and drop the claim that this is frameTimes()' rule.

### F5. partialResult() detects fixed-count mode by checking the future for `peekAtResult`

- **Where:** acq4/devices/Camera/Camera.py:809–811; compare 821 (`settleSpecs`), 711 and 730 (configure/start), acq4/devices/MockCamera/mock_camera.py:602; acq4/devices/Camera/tests/camera_fakes.py:53–64
- **Scope:** in-diff
- **Problem:** The task already knows its mode through `self.fixedFrameCount`, and both `settleSpecs` and MockCameraTask branch on it. partialResult instead calls `getattr(self._future, "peekAtResult", None)`. That ties behaviour to the shape of whichever future type is stored, needs a comment to explain it, and forces the fake `FakeFixedFuture` to leave the method out on purpose. If either future type gains or loses a method by that name, partials change silently.
- **Importance:** 2 — small, with a one-line fix.
- **Action:** fix
- **Solutions:**
  - **F5.1** Use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()` and drop the comment.

### F6. `CameraTask._resultComplete` duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** CameraTaskResult now has its own completion flag (SettlementMixin `_complete`, set by `_finish` or by the complete constructor). CameraTask keeps a parallel `_resultComplete` and sets it in the same locked block. Readers have to convince themselves the two flags never diverge, and any new completion path has to update both.
- **Importance:** 2 — minor duplication with an obvious fix.
- **Action:** fix
- **Solutions:**
  - **F6.1** Replace the flag with `self.resultObj is not None and self.resultObj.isComplete()`, in a small helper if it reads better.

### F7. Camera result state survives configure(), but the inherited DAQ result is reset there

- **Where:** acq4/devices/Camera/Camera.py:629–633, 646–717; acq4/devices/DAQGeneric/DAQGeneric.py:297
- **Scope:** in-diff
- **Problem:** `DAQGenericTask.configure()` now calls `self._resultAcc.reset()` ("Discard the result for a new run"), and CameraTask inherits it. CameraTask's own per-run state (`resultObj`, `_resultComplete`, `_exposureEdges`) is set only in `__init__`. If a task were configured again, the DAQ half would start fresh. partialResult()/getResult() would still return the previous run's completed camera result, and `_exposureEdges` would keep its old scan position and exposure row. This is latent: tasks are not reused today (testpulse.py says "Can't reuse tasks yet"), and the uncleared `resultObj` predates this change. Still, the two halves of one result now follow different reset rules.
- **Importance:** 2 — a latent trap with a three-line fix.
- **Action:** fix
- **Solutions:**
  - **F7.1** Reset `resultObj`, `_resultComplete` and `_exposureEdges` at the start of `CameraTask.configure()`, next to the inherited reset.
