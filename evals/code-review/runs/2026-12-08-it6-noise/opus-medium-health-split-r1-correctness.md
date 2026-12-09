# Correctness review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Looked at: `CameraTask.getResult/partialResult/settleSpecs/_settledFrameCount`, `_ExposureEdges`, the `CameraTaskResult` partial/finish/lock changes. Followed them into `FrameAcquisitionFuture.peekAtResult`/`_resolveOnStop`, `ResultAccumulator.partialResult/_onChunk`, the camera task GUI's `handlePartialResult`, and `tests/test_camera_partial_results.py`.

What checks out:
- `_ExposureEdges` finds on-edges at the same indices as `frameTimes()` does, across chunk boundaries and with `triggerProtocol` starting high.
- `min(arrived, completePulses)` means every settled frame's time is `onTimes[i]` taken from settled samples. Edges in the unsettled tail of the array, which is filled in place, can only come after those, so they cannot shift a settled time.
- `peekAtResult()` and `wait()` share the same Frame objects, so the identity check in `_isPrefixOf` works.
- The reader thread never blocks: `_partialLock` and `result.lock` are both taken with try-lock.
- Tests cover chunked settlement, a pulse straddling a chunk boundary, partial times equalling final times, legacy equivalence, the busy-lock skip and the fixed-count case. I found no missing test for the main behaviour.

### F1. Final frames that do not extend the partial get a warning and a different object, not the "loud failure" the intent describes

- **Where:** acq4/devices/Camera/Camera.py:774–785
- **Scope:** in-diff
- **Problem:** The stated intent says that if settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object". The camera path logs a warning and returns a new `CameraTaskResult`. Every consumer that kept the partial object (TaskRunner dock, `AnalysisModule.newPartialFrame`, programmatic handlers) is left with an object that never completes: `isComplete()` stays False and its frames stay stale. Nothing tells them to switch. The check also compares only frame identity, not settled frame times. Example: precise timing applies but the final `daqResult` comes back without the exposure column (DAQ result failure). The settled frames' times then fall back silently from exposure-pulse times to camera timestamps, which breaks "settled means final" without a sound. A test (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`) locks in the soft behaviour, so this looks deliberate, but it contradicts the PR description.
- **Importance:** 3. The camera result breaks the contract the rest of the PR enforces, and consumers holding the partial object end up with stale data.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Raise, matching the DAQ result path, when the final frames do not extend the settled frames. Also raise when the times of the settled frames differ from the final `frameTimes()` prefix.
  - **F1.2** If the soft path is intended, call it out as an exception in the PR description, and mark the abandoned partial object somehow (for example, flag it as superseded) so consumers can tell.

### F2. The `_ExposureEdges` docstring says it uses `frameTimes()`'s edge rule, but the off-edge rule differs

- **Where:** acq4/devices/Camera/Camera.py:866–871 (docstring), compared with the `frameTimes` off-edge line `inds = np.argwhere(exd < 0.5)[:, 0] + 1` (about line 1047)
- **Scope:** in-diff
- **Problem:** The docstring says an off-edge is "less by more than 0.5", as in `frameTimes()`. `frameTimes()` actually uses `exd < 0.5`, which matches every sample that is not a rising edge. `_ExposureEdges` uses `< -0.5`. Final frame times never use off-times (they only feed the unused `txLen`/`expLen`), so the times still agree. But settlement depends on off-edges and the final computation ignores them, which is the opposite of what the docstring claims. A later reader who "fixes" one rule to match the other on the strength of this docstring could change settlement or final behaviour.
- **Importance:** 2. The claim in the comment is false; behaviour is unaffected today.
- **Action:** fix
- **Solutions:**
  - **F2.1** Reword the docstring: on-edges follow `frameTimes()`. An off-edge (a drop of more than 0.5) is used only to decide that a pulse is complete, as a conservative settle signal.

### F3. The frames' `SettleSpec` delay understates the lag in precise-timing mode

- **Where:** acq4/devices/Camera/Camera.py:819–830
- **Scope:** in-diff
- **Problem:** In precise mode the frames' delay is set to the exposure channel's delay. A frame actually settles only after its pulse's falling edge has settled and the frame itself has arrived from the camera (readout and transfer). The real lag is therefore at least exposure time plus readout on top of the DAQ chunk delay. The TaskRunner "!" report will show a smaller expected lag for frames than the user sees.
- **Importance:** 2. The lag shown in the UI is misleading, but no data is wrong.
- **Action:** fix
- **Solutions:**
  - **F3.1** Add the configured exposure time (from `camCmd['params']` or the device state), or a stated readout allowance, to the exposure channel's delay, and mention it in the reason string.
