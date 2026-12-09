# Premises review: claude/partial-task-results (8fe76c61) vs mini-rig (175c16bf)

Lens: premises. Paths in scope: acq4/devices/Camera/Camera.py. Line numbers are at head.

### F1. The rule that the partial result is the final result gives the camera nothing and accounts for most of its locking

- **Where:** acq4/devices/Camera/Camera.py:629–631, 764–816, 906–960, 1008–1010; contract text at acq4/devices/Device.py:323–329 and acq4/Manager.py:1341–1351; the only consumer is acq4/devices/Camera/taskGUI.py:117–124; related evidence at acq4/devices/Laser/Laser.py:916–917
- **Scope:** in-diff (the contract text is in other PR files outside the paths in scope)
- **Problem:** partialResult() and getResult() must return the same object. To do that, CameraTask keeps `resultObj`, `_resultComplete` and `_partialLock`, with a non-blocking acquire and a double-checked fast path. CameraTaskResult picks up even more for the same reason:
  - a `complete=False` construction mode
  - `_updatePartial`, which uses tryLock and silently drops an update while any reader holds `result.lock`
  - `_clearCaches`, `_isPrefixOf` and `_finish`
  - a fallback that returns a new object after all
  - `frameTimes()` and `asArray()` now run entirely under the lock, and `info()` copies `_frames` before using it, because the reader thread changes the object while the GUI thread reads it.

  The object is really just a holder that gets swapped. Each partial replaces `_frames` with a new slice (`arrived[:n]`) and points `_daqResult` at the same live TaskResultArray. A new `CameraTaskResult(self, arrived[:n], daqResult, complete=False)` on every call would hold the same data at the same O(n) list-copy cost, with no lock.

  Nobody relies on the identity:
  - The camera dock uses `id(result)` only as a de-duplication key (taskGUI.py:120).
  - No module overrides `AnalysisModule.newPartialFrame`.
  - `addPartialResultHandler` tells programmatic consumers to read the object "only until fn returns", so they can never see the identity anyway.
  - The camera does not guarantee identity itself (getResult, lines 776–779, returns a new object on a mismatch).

  The rule still costs something outside the camera. It is the stated reason LaserTask publishes no partials at all ("getResult() returns a new object"). Any future device whose result is assembled from parts faces the same choice: rebuild this machinery or publish nothing. For DAQ results the identity pays for itself, because it lets settled values be filled into one large buffer without a copy. For assembled results like the camera's it buys nothing.
- **Importance:** 3 — about 60 lines of state and locking, plus an API promise binding on future devices, with no current beneficiary. It is a headline principle of the PR, so the author has to decide.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Weaken the contract to: "partialResult() returns an object of getResult()'s type whose settled part equals the final result's; DAQ devices return the same object."
    - CameraTask.partialResult() builds a new snapshot on each call. The incremental `_exposureEdges` state lives on the task, so it is unaffected.
    - getResult() builds the final result once, as before.
    - Delete `_partialLock`, `_resultComplete`, `_updatePartial`, `_isPrefixOf`, `_finish` and `_clearCaches`.
    - Key the dock's de-duplication on the settled frame count only, and reset it in handleResult().
    - This also lets LaserTask publish partials.
  - **F1.2** Keep the identity, and log the friction in docs/architecture-friction.md: devices with assembled results must copy this in-place machinery or opt out, as Laser does.

### F2. Holding frames back until their exposure-based times are final adds a second edge detector for a guarantee nothing reads

- **Where:** acq4/devices/Camera/Camera.py:818–851, 865–903, compared with 1012–1080 (`_computeFrameTimes`, especially 1048 and 1069); consumer at acq4/devices/Camera/taskGUI.py:126–132
- **Scope:** in-diff
- **Problem:** When the camera is triggered and exposure is recorded, a frame counts as settled only once its whole exposure pulse lies in the settled exposure data. That requires:
  - `_ExposureEdges`: an incremental second copy of `_computeFrameTimes`' edge detection, with its own special case for the first sample, a sample carried between chunks, and a bisect.
  - `_preciseTimingApplies`: a restatement of frameTimes' branch condition. It checks `bufferedChannels` membership where frameTimes checks `hasColumn`.
  - A frames SettleSpec chained to the exposure channel's.

  The two detectors must agree, but only tests on synthetic traces check that. Unlike the DAQ path, getResult() never compares published frame times with final ones, and the PR says the camera path has not been run on hardware.

  The only consumer in the repo, the camera dock, shows `frames[-1].data()` and never reads times. So the cost is paid for a hypothetical analysis module, and users pay it as live-image lag: a frame that has already arrived waits for the DAQ chunk that holds the end of its exposure pulse.

  The rule is also stricter than its own premise needs. Frame i's final time is the i-th rising edge (`times[: len(onTimes)] = onTimes[...]`, line 1069), which is final as soon as that rising sample is settled. Waiting for a later falling edge (`completePulses`) adds about one exposure length of lag, and frameTimes has nothing like it.

  The docstring says the falling-edge rule ("less by more than 0.5") is frameTimes' rule. That is false: frameTimes uses `exd < 0.5` (line 1048), and only to compute txLen and expLen, which it never uses.
- **Importance:** 3 — about 70 lines and two edge detectors that must stay in step, paid for in display lag, for a guarantee no current consumer uses.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Settle frames as soon as they arrive, when their image data is already final. Document that frameTimes() and asMetaArray() on an incomplete result use provisional camera-timestamp times, as a stated exception to "settled means final". Then delete `_ExposureEdges`, `_preciseTimingApplies`, `_settledFrameCount` and the exposure branch of settleSpecs().
  - **F2.2** If partial frames must carry final times, keep the gate but count settled rising edges instead of complete pulses. Take the rising-edge rule from one helper shared with `_computeFrameTimes`, and fix the docstring.

### F3. The camera's settle spec says frames will update in tasks where nothing produces partials

- **Where:** acq4/devices/Camera/Camera.py:818–829 (line 828); acq4/Manager.py:1366–1380; acq4/devices/NiDAQ/nidaq.py:270–292, 322–324; acq4/drivers/nidaq/SuperTask.py:346; acq4/modules/TaskRunner/TaskRunner.py:33–47
- **Scope:** in-diff (the natural fix is in Manager.Task.settleSpecs or the NiDAQ task, both in the PR but outside the paths in scope)
- **Problem:** Partials come only from NiDAQ chunk handlers: nidaq.py:292 is the only caller of emitPartialResults. The reader thread starts only if the task has buffered input (`self.raw`, SuperTask.py:346).

  Two common cases get no partials at all:
  - A camera protocol that records no DAQ input, so there is no NiDAQ subtask.
  - A triggered camera whose exposure line is not recorded, so the NiDAQ subtask has outputs only and its settleSpecs() returns `{}`.

  In both cases the camera still reports `frames: SettleSpec(0.0, "camera timestamps")`, and a test pins that value. TaskRunner's report then sees every component updating and hides the `!` button. The user gets no live image and no explanation, which is exactly what the button exists to explain.

  A per-device spec cannot say "depends on another device producing chunks", and that dependency is what the camera's partials rest on.
- **Importance:** 3 — the warning stays silent in a case the PR already lists as a known limit.
- **Action:** fix
- **Solutions:**
  - **F3.1** Fix it at task level, in Manager.Task.settleSpecs or the NiDAQ task: when no subtask will run a chunk reader, report every component as `SettleSpec(inf, "no buffered DAQ input drives partial results")`.
  - **F3.2** Camera-only stopgap: when the camera records no buffered input, say so in the frames reason, e.g. "updates only while another device records DAQ input".

### F4. `validFrames` always equals the number of frames, so it carries no information

- **Where:** acq4/devices/Camera/Camera.py:967–977
- **Scope:** in-diff
- **Problem:** The PR wants every result to carry `validSamples`/`validFrames`, as permanent metadata for a future early-stop feature. For a DAQ row that could mean something, because a full-length array might hold fewer valid samples. A camera result can never differ: `validFrames` is `len(frames)`, which is exactly the length of the stored array's Time axis, even after an early stop, since a stopped result simply has fewer frames. During a run, `settlement()['frames']` already gives the same number. So a redundant key is added permanently to every stored camera file's info, and the comparisons against the frozen legacy result have to pop it before comparing (test_camera_partial_results.py:197, 204).
- **Importance:** 2 — small, permanent change to the file format for nothing, and easy to drop.
- **Action:** fix
- **Solutions:**
  - **F4.1** Drop `validFrames` from CameraTaskResult.info().
  - **F4.2** Keep it for symmetry with `validSamples`, and say in the docstring that it equals the frame count by construction.

### F5. The camera's fallback contradicts the PR's "loud failures" rule and guards a state the frame future cannot reach

- **Where:** acq4/devices/Camera/Camera.py:775–785, 949–952
- **Scope:** in-diff
- **Problem:** The PR says that when results disagree, getResult() "logs and raises instead of returning a different object". The camera logs a warning and returns a different object instead.

  The guarded state cannot happen with the real FrameAcquisitionFuture:
  - peekAtResult() copies `_frames`, which is only ever appended to.
  - wait() resolves with that same list.
  - Fixed-count futures have no peekAtResult, so their partials are empty.

  So the published frames are always a prefix of the final frames. The branch and `_isPrefixOf` exist only for a test that swaps in a new `future._frames` (test_camera_partial_results.py:314).
- **Importance:** 2 — a few lines, but the PR describes behaviour the camera does not have.
- **Action:** fix
- **Solutions:**
  - **F5.1** Drop `_isPrefixOf` and the fallback, and always finish the existing object. Both go away anyway under F1.1.
  - **F5.2** Keep the check but make it match: either raise, as the stated rule says, or have the PR description say the camera warns and returns a new object.
