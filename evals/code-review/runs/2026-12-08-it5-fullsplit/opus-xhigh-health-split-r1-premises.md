# Premises review: acq4/devices/Camera/Camera.py

Change: `mini-rig` 175c16bf..`claude/partial-task-results` 8fe76c61 (merge-base = base). Lens: premises. In scope: `acq4/devices/Camera/Camera.py`. I also read the contracts it depends on: `Manager.Task` partial emission, `DAQGeneric` `ResultAccumulator`, the NI-DAQ chunk reader, the camera dock, and TaskRunner's `!` report.

### F1. Holding frames back until their exposure pulse settles guarantees final frame times, which nothing reads, and it needs a second edge detector

- **Where:** acq4/devices/Camera/Camera.py:818–850, 865–903, 1036–1049; acq4/devices/Camera/tests/test_camera_partial_results.py:31–131, 259–277
- **Scope:** in-diff
- **Problem:** The intent says "frames count as settled only once the DAQ exposure data explaining their timing has settled". This exists so that a partial result's `frameTimes()` / `asMetaArray()` time axis matches the final one.
  - **What it costs:**
    - About 70 production lines: `settleSpecs` branching, `_preciseTimingApplies`, `_settledFrameCount` and `_ExposureEdges`. About 130 test lines on top.
    - A second copy of the exposure edge rule, plus a copy of `frameTimes()`'s trigger-mode test. Both must be kept in line with `_computeFrameTimes` by hand.
    - They have already drifted apart. `_ExposureEdges` says it uses `frameTimes()`'s rule, with an off-edge being "less by more than 0.5". `frameTimes()` actually uses `exd < 0.5` (line 1048).
  - **Who relies on it:** no production code.
    - The only consumer of partial camera results is `CameraTaskGui._showLiveImage` (taskGUI.py:126–133). It shows `frames()[-1].data()`, the pixels only.
    - `AnalysisModule.newPartialFrame` does nothing, and no module overrides it.
    - Every caller of `frameTimes()` / `asMetaArray()` reads the final result: `taskGUI.handleResult`, `Scanner/DeviceGui.py:481` and `storeResult`.
  - **What users pay:** in triggered mode with exposure recorded, the live image waits for the exposure channel's settle delay. It also waits for the pulse's falling edge.
  - **The falling-edge wait is not needed.** `completePulses` waits for it, but `frameTimes()` sets frame *i*'s time to `onTimes[i]`, which is final once the rising edge has settled. Since a frame arrives after its exposure ends, waiting for the falling edge can add up to one more update interval of lag.
  - **The mock never exercised this past the first chunk.** The PR's only camera check outside unit tests was the mock, and the mock builds its whole exposure record once, at the first chunk read (`drivers/nidaq/mock.py` `_fullRecord`, from `mock_camera.py:603` `peekAtResult()`). In chunked mock runs, frames after the first chunk have no exposure pulses.
- **Importance:** 3 — a large, tightly coupled mechanism protects a guarantee that nothing currently reads; the dock it serves needs only pixels.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Weaken the rule for cameras:
    - Count a frame (its pixels) as settled when it arrives, and leave its time out of the settled guarantee. Either partial `frameTimes()` / `asMetaArray()` return None until `isComplete()`, or frame times become a separate component that settles when the task ends.
    - This deletes `_ExposureEdges`, `_settledFrameCount`, `_preciseTimingApplies` and the precise-timing branch of `settleSpecs`.
  - **F1.2** Keep the guarantee but settle on rising edges only, which is all `frameTimes()` needs. Take the on-edge rule from one helper shared with `_computeFrameTimes`. This drops `_lastOff`/bisect and the extra lag, and fixes the false docstring.

### F2. Camera frames claim 0 s lag even when no DAQ reader exists to deliver any partial result

- **Where:** acq4/devices/Camera/Camera.py:818–829; acq4/Manager.py:1366–1380; acq4/devices/NiDAQ/nidaq.py:253–268; acq4/drivers/nidaq/SuperTask.py:346; acq4/modules/TaskRunner/TaskRunner.py:33–63; acq4/devices/Camera/tests/test_camera_partial_results.py:175–187
- **Scope:** in-diff (camera spec); outside-diff (the protocol-level remedy)
- **Problem:** Only NI-DAQ reader threads deliver partial results.
  - **When a reader exists:** only when some DAQ task has buffered *input* channels (`SuperTask.start`: `self._chunkHandler is not None and self.raw`). `raw` holds input channels only.
  - **What the camera claims anyway:** whenever precise timing does not apply, `CameraTask.settleSpecs` declares `frames: SettleSpec(0.0, "camera timestamps")`, whether or not anything will ever call `partialResult()`.
  - **When this goes wrong:** "Update every" is on, and the protocol is either camera-only or a camera triggered by a DAQ output line with no exposure recording and no other recording device. No partial results arrive.
  - **Why the user gets no explanation:** TaskRunner's `!` report (`partialUpdateReport`) appears only when some spec has `updates == False`, so it stays hidden. The user sees no live image and no reason.
  - **The test pins the false claim:** `test_settle_specs` asserts `makeTask(NORMAL, None, …)` gives `SettleSpec(0.0, 'camera timestamps')`.
  - **Root cause:** the premise "partials are driven by DAQ chunks" decides whether updates happen at protocol level. `SettleSpec`, though, is declared per device, and a device that is not a DAQ task cannot know whether a driver exists.
- **Importance:** 3 — the report exists to explain components that will not update, and in a plausible setup it is wrong and stays silent.
- **Action:** fix
- **Solutions:**
  - **F2.1** At protocol level (`Manager.Task.settleSpecs`, or the NiDAQ task's `settleSpecs`), add a `''` spec with infinite delay, "no DAQ input channel is recorded; no partial results", when no device task installs a chunk reader. This is accurate for every device that is not a DAQ task.
  - **F2.2** In scope and conservative: report `frames` with infinite delay unless the camera itself records a buffered input channel. The cost is a false warning when another device's reader does deliver partials.

### F3. Keeping one CameraTaskResult object from the first partial to the final result needs a mutable, lock-guarded result, and nothing relies on that identity

- **Where:** acq4/devices/Camera/Camera.py:629–632, 764–816, 913–961, 1008–1010; acq4/devices/Camera/taskGUI.py:117–124; acq4/devices/Camera/tests/test_camera_partial_results.py:280–307
- **Scope:** in-diff
- **Problem:** On the DAQ side, the premise "the partial result *is* the final result" pays for itself: large arrays are filled in place and never copied. `CameraTaskResult` holds only references (a list of frames and the live DAQ `TaskResultArray`), so there is nothing to save by not copying.
  - **What conforming costs** (about 60 lines plus extra concurrency surface):
    - `_resultComplete`, and a `_partialLock` that is checked twice and acquired without blocking.
    - `_updatePartial`, which skips the update when `tryLock` fails and detects changes by identity (`daqResult is not self._daqResult`).
    - `_clearCaches`, `_finish`, `_isPrefixOf` with its fallback (F4), and a `complete=` constructor mode.
    - `frameTimes()` now does its whole computation under the recursive lock.
    - Docks on the GUI thread must follow the "read only the settled part" rule for an object the reader thread keeps changing.
  - **Who relies on identity:** no production code. The camera dock uses `id(result)` only as a dedupe key, nothing calls `isComplete()`, and only tests assert `final is res`.
- **Importance:** 3 — moderate complexity and threading risk bought only for uniformity; changing it means relaxing a contract shared across devices, so it needs a decision.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Return a snapshot instead:
    - `partialResult()` returns a fresh `CameraTaskResult(self, settledFrames, daqPartial, complete=False)` each call, and `getResult()` builds the completed result as before.
    - Delete `_updatePartial`, `_finish`, `_isPrefixOf`, `_clearCaches`, `_resultComplete` and `_partialLock`. `_ExposureEdges` is only touched from emissions, which `Manager.Task._partialEmitLock` already serializes.
    - Key the dock's dedupe on the settled frame count alone.
    - Say in `DeviceTask.partialResult`'s contract that a device may return a snapshot whose settled part equals the final result.

### F4. When the final frames do not extend the partial ones, getResult() warns and returns a different object, contrary to the stated loud-failure contract

- **Where:** acq4/devices/Camera/Camera.py:775–785, 1323–1331, 1362–1369; acq4/devices/Camera/tests/test_camera_partial_results.py:310–318
- **Scope:** in-diff
- **Problem:** The intent says that on any disagreement "getResult() logs and raises instead of returning a different object", and `ResultAccumulator._fail` does exactly that. The camera does something else:
  - It logs a warning and returns a new object.
  - The partial object already handed out is left incomplete forever (`isComplete()` stays False and its settlement never changes) for anyone holding it.

  The branch also appears unreachable:
  - `FrameAcquisitionFuture` only ever appends to `_frames`, and `peekAtResult()` returns a copy of it.
  - `_resolveOnStop` and `stopWhen` resolve with that same list.
  - So the partial frames are always a prefix of the final ones. The only test reaches the branch by overwriting a fake future's private `_frames`.
- **Importance:** 2 — unreachable today, but it is a loophole in the contract that keeps a branch, a log message and a test alive.
- **Action:** fix
- **Solutions:**
  - **F4.1** Delete the prefix check and fallback, and rely on the future's append-only list. Note that invariant once, at `peekAtResult`. F3.1 removes this branch as well.
  - **F4.2** If the guard stays, fail loudly as `ResultAccumulator._fail` does, so camera and DAQ results follow one contract.

### F5. 'validFrames' is a permanent stored field that always equals the frame count

- **Where:** acq4/devices/Camera/Camera.py:967–977; acq4/devices/Camera/tests/test_camera_partial_results.py:190–205
- **Scope:** in-diff
- **Problem:** Every stored camera recording now carries `info['validFrames'] = len(frames)`.
  - **It is redundant:** it always equals the length of the MetaArray's Time axis, and during the run it equals `settlement()['frames']`.
  - **The stated reason does not apply to cameras:** the intent justifies `validSamples` as groundwork for early stop. On the DAQ side an early stop could leave an allocated but unfilled tail. The camera array is built from the list of frames, so `validFrames` cannot differ from the array length even then.
  - **It still costs something:** it adds nothing, yet it is a file-format commitment, and tests must strip it before comparing with legacy output (`_checkSameAsLegacy`).
- **Importance:** 2 — small, but it is permanent metadata that carries no information.
- **Action:** ask_human
- **Solutions:**
  - **F5.1** Drop `validFrames` from `CameraTaskResult.info()`, and limit the "every result records validSamples" contract to DAQ channels.
