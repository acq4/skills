# Maintainability review: acq4/devices/Camera/Camera.py

Change: `mini-rig` (175c16bf) .. `claude/partial-task-results` (8fe76c61), scoped to `acq4/devices/Camera/Camera.py` (commit 08fd8fd67, "camera tasks publish settled frames while running").

### F1. A camera result that doesn't match its partial only logs a warning and returns a new object, which contradicts the PR's "loud failures" contract

- **Where:** acq4/devices/Camera/Camera.py:775–785
- **Scope:** in-diff
- **Problem:** When the final frames don't start with the frames already published as settled, `CameraTask.getResult()` logs `"Final frames do not extend the partial result; returning a new object"` at warning level and returns a different `CameraTaskResult`. The PR intent, and the DAQ side it sits next to (`resultAccumulator._fail` logs an error and raises `RuntimeError`), say a mismatch must "log and raise instead of returning a different object". Anyone who kept the object from `partialResult()` (TaskRunner docks, analysis modules, programmatic consumers) is left holding an object whose `isComplete()` stays False and whose "settled" frames turned out not to be final. The only trace is one warning line. Someone debugging a dock that never finishes, or settled frames that disagree with stored data, will trust the stated invariant ("the partial result *is* the final result", "settled means final"). They won't suspect that the camera quietly broke it, and nothing in the task's `partialResultErrors` will point them there.
- **Importance:** 4. It silently breaks the guarantee the whole feature is built on, and the code disagrees with the stated design and with the DAQ implementation next to it.
- **Action:** fix
- **Solutions:**
  - **F1.1** Do what `resultAccumulator._fail` does: log at error level and raise `RuntimeError` when `_isPrefixOf` fails, rather than building a fresh `CameraTaskResult`.
  - **F1.2** If returning a fresh object is a deliberate choice for cameras, say so in the `getResult()` docstring and the PR description, and mark the abandoned partial object (for example, record the reason in its info or in `partialResultErrors`) so consumers can tell it was dropped.

### F2. `frameTimes()`'s timing rules are copied into `_ExposureEdges` and `_preciseTimingApplies`, kept in line only by docstrings, and one of those docstrings is already wrong

- **Where:** acq4/devices/Camera/Camera.py:865–871, 831–837, 845–847; compare 1037–1048, 1045, 1057–1059
- **Scope:** in-diff
- **Problem:** Settlement is only correct while three pieces of logic agree with `CameraTaskResult._computeFrameTimes()`:
  - the edge rule in `_ExposureEdges`;
  - the "triggered" predicate in `_preciseTimingApplies` (`triggerMode != "Normal" or triggerProtocol`, plus `"exposure" in bufferedChannels` where `frameTimes()` checks `daqResult.hasColumn("Channel", "exposure")`);
  - the `startsHigh` rule (`triggerProtocol` and sample 0 high).

  Nothing ties them together except docstrings. The `_ExposureEdges` docstring says it "uses CameraTaskResult.frameTimes()' edge rule ... (an off-edge, less by more than 0.5)". But `frameTimes()` detects off-edges with `exd < 0.5` (line 1048), which also matches every flat sample. A reader who trusts the docstring will think the two were checked against each other. Someone who later fixes or changes `frameTimes()` (that `< 0.5` looks like a latent bug, and `txLen`/`expLen` are computed but never used) has no signal that the copy in `_ExposureEdges` and `_preciseTimingApplies` has to change too. If they drift, frames get marked settled with times that later change, and nothing reports it.
- **Importance:** 3. A false claim about cross-code agreement, plus logic repeated in two places with no check that they agree.
- **Action:** fix
- **Solutions:**
  - **F2.1** Correct the docstring so it claims only what is true: only the on-edge rule and the `startsHigh` rule mirror `frameTimes()`, and the off-edge test is deliberately `< -0.5`.
  - **F2.2** Put the triggered and starts-high predicates in one helper that both `_preciseTimingApplies` and `_computeFrameTimes` call, so the condition exists only once.
  - **F2.3** Add a test that runs `_ExposureEdges` over a recorded exposure trace, in chunks, and asserts that its on-edge indices equal the `inds` that `frameTimes()` computes from the whole trace.

### F3. Whether frames can be peeked is decided by `getattr(..., "peekAtResult")`, while `settleSpecs()` decides the same thing from `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:809–811, 821–828
- **Scope:** in-diff
- **Problem:** `partialResult()` decides whether frames can be peeked by duck-typing the future. `settleSpecs()` decides whether frames update by checking `self.fixedFrameCount`. Today these match only because `acquireFrames()` returns a `FrameAcquisitionFuture` and the fixed-count path returns an `asynch` future without `peekAtResult`. If a driver or a later change returns a future without `peekAtResult` from the streaming path, partials silently show zero frames for the whole run, while `settleSpecs()` still tells the TaskRunner `!` report "camera timestamps, delay 0". The report then claims frames update when they never do.
- **Importance:** 2. Two signals for one fact that can fall out of step without any warning; the fix is easy.
- **Action:** fix
- **Solutions:**
  - **F3.1** Branch on `self.fixedFrameCount is not None` in `partialResult()` (return no frames), the same test `settleSpecs()` uses, and call `self._future.peekAtResult()` directly otherwise.

### F4. `info()` documents `validFrames` and `preciseTiming` as always present and meaningful, but both depend on hidden state

- **Where:** acq4/devices/Camera/Camera.py:967–977, 927–931
- **Scope:** in-diff
- **Problem:** The updated docstring says `info()` adds `'preciseTiming'` and `'validFrames'`.
  - **`validFrames`:** while the task runs, the early partials have zero settled frames, so `info()` returns `{}` and `validFrames` is missing. A consumer that follows the PR's "every result records validFrames" will hit a `KeyError` on exactly the partials they see first.
  - **`preciseTiming`:** this is only correct after `frameTimes()` has run. `_clearCaches()` now resets it to False on every partial update, so `info()` called before `asMetaArray()` or `frameTimes()` reports False for a task that does have precise timing.
- **Importance:** 2. The docstring leads callers to assume more than the code guarantees; the fix is small.
- **Action:** fix
- **Solutions:**
  - **F4.1** Include `validFrames: 0` even when there are no frames (or document that it is missing), and either compute frame times inside `info()` before reading `_frameTimesPrecise`, or document that `preciseTiming` is only valid after `frameTimes()`.

### F5. A run whose exposure line records no pulses silently shows no frames

- **Where:** acq4/devices/Camera/Camera.py:839–850, 823–826
- **Scope:** in-diff
- **Problem:** When precise timing applies, `_settledFrameCount` caps settled frames at `completePulses()`. If the exposure channel is configured but records no pulses (miswired, wrong line, camera not exporting exposure), every partial shows zero frames for the whole run. Holding the frames back is the right call. But `settleSpecs()` still advertises a finite delay ("waits for the exposure channel"), and nothing is logged, so someone debugging "the camera dock never updates" has nothing to go on.
- **Importance:** 2. A silent fallback that costs debugging time; it's cheap to surface.
- **Action:** ignore
- **Solutions:**
  - **F5.1** When frames have arrived but the settled exposure prefix shows no pulses after some threshold (for example, the frame count passes a few frames with `completePulses() == 0`), log once or add an entry to the task's partial-result errors.

### F6. The moved `frameTimes` body still has a no-op `try/except: raise`

- **Where:** acq4/devices/Camera/Camera.py:1020–1023
- **Scope:** in-diff
- **Problem:** The re-indented block wraps the camera-time extraction in `try: ... except: raise`, which does nothing and suggests error handling that isn't there. The unused `txLen`/`expLen` and the `pass` branch nearby are similar (pre-existing, unchanged lines).
- **Importance:** 1. It was already there and the diff only moved it; noticing it is enough.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Drop the `try/except: raise` wrapper next time this function is changed for a real reason.
