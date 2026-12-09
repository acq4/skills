# Premises review: acq4/devices/Camera/Camera.py

Base `mini-rig` 175c16bf4865 .. head `claude/partial-task-results` 8fe76c61063b. Lens: premises. Line numbers are at head.

### F1. Frames are held back until their exposure pulse settles, which needs a second copy of frameTimes()' rules, and no partial consumer reads the times

- **Where:** acq4/devices/Camera/Camera.py:818–829, 831–837, 839–851, 865–903; the rules it mirrors are at acq4/devices/Camera/Camera.py:1036–1046 and 1057–1063; the only consumer is acq4/devices/Camera/taskGUI.py:117–131
- **Scope:** in-diff
- **Problem:** A frame's pixel data is final as soon as the frame arrives. Only its *time* depends on the exposure trace. The premise "a frame counts as settled only once its timing is final" forces all of the following: `_ExposureEdges`, which re-implements frameTimes()' on-edge rule and triggerProtocol first-sample rule incrementally; `_settledFrameCount`; `_preciseTimingApplies`, which restates the trigger-mode condition from `_computeFrameTimes`; the exposure branch of `settleSpecs()`; and about six tests that pin the incremental design (e.g. `test_edge_detection_never_rescans_settled_samples`).

  Nothing in the tree reads frame times during a run:
  - The camera dock is the only consumer of camera partials, and it shows `frames()[-1].data()`.
  - `AnalysisModule.newPartialFrame` is a no-op, and nothing overrides it.
  - TaskRunner is the only caller of `addPartialResultHandler`.

  Costs:
  - (a) One fact now has two copies, kept in step by hand. Suppose someone edits frameTimes, for example to fill in the `pass` branch for Normal mode at 1057–1063, whose comment already proposes using "the last complete exposure signal". They must also update `_preciseTimingApplies`/`_ExposureEdges`. Only a test catches a miss, because `getResult()` checks frame identity, not times.
  - (b) In triggered mode the live image lags by the exposure channel's settle delay.
  - (c) The exposure line may be buffered but carry no pulses (miswired, or the camera ignores it). Then no frame ever settles, and the live view stays blank for the whole run. `settleSpecs()` still says frames update (finite delay), so the TaskRunner `!` report says nothing. The final result quietly falls back to camera timestamps.
- **Importance:** 3 — about 70 lines and a duplicated rule pay for a guarantee that nothing reads today. A plausible future reader (live imaging aligned to the stimulus) keeps this from being a clear-cut removal.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Settle frames on arrival: use `SettleSpec(0.0, ...)` in every mode except fixed-count. Document on CameraTaskResult that `frameTimes()`, the asMetaArray time axis and `info()['preciseTiming']` are final only once `isComplete()`. Delete `_ExposureEdges`, `_settledFrameCount`, `_preciseTimingApplies` and their tests, and add the precise path back when a consumer needs times during a run.
  - **F1.2** Keep the guarantee but keep one copy of each rule. Factor the on-edge extraction (including the triggerProtocol first-sample case) and the "precise timing applies" condition out of `_computeFrameTimes` into helpers that both it and the settled-frame count call.

### F2. Making the camera's partial result the same object as its final result costs a mutable, thread-shared CameraTaskResult, and the camera's own fallback gives that identity up anyway

- **Where:** acq4/devices/Camera/Camera.py:629–631, 764–791, 793–816, 913–961, 963–984, 1008–1010
- **Scope:** in-diff. The contract's wording lives in acq4/devices/Device.py:323–329, `Task.addPartialResultHandler` in acq4/Manager.py, and `AnalysisModule.newPartialFrame`.
- **Problem:** The premise "the partial result is the final result" turns CameraTaskResult from an immutable value into an object that a DAQ reader thread grows while the GUI thread reads it. It brings in:
  - `_resultComplete`, checked twice
  - a non-blocking `_partialLock`
  - `_updatePartial`, which uses tryLock and skips the update when the lock is busy
  - `_clearCaches`, `_isPrefixOf` and `_finish`
  - the `complete=` constructor mode
  - `frameTimes`/`asArray` moved entirely under the lock

  `frames()` and `info()` read `_frames` without the lock. They are safe only because `_updatePartial`/`_finish` assign a new list instead of extending the old one, and that rule is written down nowhere.

  For DAQ arrays, identity saves reallocating and copying a 2-D buffer on every chunk. For the camera it saves nothing:
  - `peekAtResult()` already copies the frame list on every partial.
  - `_clearCaches()` discards every lazy cache on every partial that adds a frame, so no work is reused.

  The only thing that reads camera identity is the dock's repaint dedupe key `(id(result), settled)`. And the camera does not keep the promise anyway: when the final frames do not extend the partial, `getResult()` returns a different object (F3). A consumer therefore cannot rely on identity for cameras.
- **Importance:** 3 — about 60 lines of threading state pay for a guarantee no camera consumer uses. The contract spans devices and is documented, so changing it is a design decision, not a cleanup.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Have `partialResult()` return a fresh `CameraTaskResult(self, arrived[:n], daqResult, complete=False)` with 'frames' settled at n, and go back to having `getResult()` build the final object. Reword the Device/Task/AnalysisModule contract to "an object shaped like getResult()'s whose settled part equals the final result"; DAQ tasks may keep returning the live array. The dock keys its repaint on the settled count alone and resets it in `handleResult`. This removes `_resultComplete`, `_partialLock`, `_updatePartial`, `_isPrefixOf`, `_finish` and `_clearCaches`.
  - **F2.2** If identity stays a contract for every device, make the camera keep it: raise instead of returning a new object (F3.1), and write the swap-don't-extend rule next to `_frames`.

### F3. When final frames don't match the partial, the camera logs a warning and returns a new object; the stated contract is to log and raise

- **Where:** acq4/devices/Camera/Camera.py:775–785; acq4/devices/Camera/tests/test_camera_partial_results.py (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`)
- **Scope:** in-diff
- **Problem:** The intent's "Loud failures" rule says getResult() logs and raises rather than return a different object, and `ResultAccumulator._finish` does exactly that. The camera instead logs a warning and returns a new, complete object. Any consumer that kept the partial then holds an object that is never marked complete (`isComplete()` stays False), whose frames were published as settled but are not the stored ones. The branch cannot be reached with `FrameAcquisitionFuture`: its frame list is only ever appended to, and every partial is a prefix of it. So this is a second, softer policy that only its own test keeps alive. With two policies for one contract, it is harder to say what a partial-result consumer may assume.
- **Importance:** 2 — cannot happen today, but it contradicts the stated contract and the fix is easy and obvious.
- **Action:** fix
- **Solutions:**
  - **F3.1** Log an error and raise `RuntimeError`, as `ResultAccumulator._fail` does, and change the test to expect the raise.
  - **F3.2** Nothing to do if F2.1 is taken.

### F4. The settled-frame count waits for each pulse's falling edge, which frameTimes() never uses, though the docstring says it does

- **Where:** acq4/devices/Camera/Camera.py:865–903 (docstring 866–871, `_lastOff` 879 and 895–897, `completePulses` 901–903); acq4/devices/Camera/Camera.py:1048–1055
- **Scope:** in-diff
- **Problem:** frameTimes() gives frame i the time of on-edge i. Off-edges feed only `txLen`/`expLen`, which nothing uses, and frameTimes finds them with `exd < 0.5`, not `< -0.5`. So the `_ExposureEdges` docstring is wrong when it says the class "Uses CameraTaskResult.frameTimes()' edge rule ... (an off-edge, less by more than 0.5)": frameTimes has no such rule. Requiring a complete pulse adds the off-edge scan, `_lastOff` and the bisect, yet it makes no settled time any more final. Its only effect is to delay settling by up to one exposure length when the DAQ settle delay is longer than camera readout. This matters only if F1 keeps the hold-back.
- **Importance:** 2 — little code, but it makes a false claim about code elsewhere that a later editor will trust.
- **Action:** fix
- **Solutions:**
  - **F4.1** Settle `min(nArrived, len(onEdges))`, drop the off-edge tracking, and reword the docstring to describe the on-edge rule only. Update `test_pulse_straddling_chunk_boundary_settles_on_its_falling_edge` and the `completePulses` test helper to match.
  - **F4.2** If waiting for the falling edge is deliberate, say why in the docstring and drop the claim that frameTimes uses that rule.

### F5. `validFrames` adds stored metadata that always equals the frame count

- **Where:** acq4/devices/Camera/Camera.py:967–977
- **Scope:** in-diff
- **Problem:** `info()` now puts `validFrames = len(frames)` into every stored camera recording. `storeResult` writes it twice: in the frames MetaArray's info and in the file info. For DAQ channels, `validSamples` leaves room for a future early stop that leaves a preallocated array only partly filled. A camera result is a list of frames, so the length of its Time axis already is the number of valid frames, and `validFrames` can never say anything different. It is a permanent file-format key that carries no information, and the tests that compare against the legacy result already have to pop it.
- **Importance:** 2 — trivial to drop, but the stated intent lists it.
- **Action:** ask_human
- **Solutions:**
  - **F5.1** Drop the key, and the test pops with it; the frame count is the length of the Time axis.
  - **F5.2** Keep it, and say in the docstring that it always equals the number of frames, so readers don't go looking for a case where it differs.
