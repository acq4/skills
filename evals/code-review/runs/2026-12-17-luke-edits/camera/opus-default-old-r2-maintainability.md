# Maintainability review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: maintainability. Line numbers are in the head revision.

### F1. `getResult()` silently swaps in a new result object when frames disagree, contradicting its own docstring and the stated "loud failures" contract

- **Where:** acq4/devices/Camera/Camera.py:765, 775–785
- **Scope:** in-diff
- **Problem:** If the final frames are not an extension of the frames already published, `getResult()` logs a warning and builds a fresh `CameraTaskResult`. The docstring on the line above says it returns "the object partialResult() returned, if any", and the stated intent says that when settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object". The DAQ side does this (`resultAccumulator.getResult` logs an error and raises `RuntimeError`); the camera does the opposite. Anyone holding the partial object (the camera dock, `AnalysisModule.newPartialFrame` consumers, programmatic handlers) keeps an object whose `isComplete()` stays False and that never gets its final frames. Nothing tells them, and the only trace is a warning in the device log. Someone debugging "my analysis shows a truncated record" would trust the docstring and the PR description, assume it is the same object, and look elsewhere. AGENTS.md also forbids turning a failure into a plausible-looking result. The branch is untested; no test reaches the warning. As far as I can tell it should be unreachable: `peekAtResult()` and `wait()` return the same `Frame` objects in order, and fixed-count futures publish no frames. So the fallback only hides a broken invariant.
- **Importance:** 4 — a silent fallback breaks the documented invariant that the partial result is the final result, and a consumer has no way to detect it.
- **Action:** fix
- **Solutions:**
  - **F1.1** Log an error and raise (as `ResultAccumulator.getResult` does) when `_isPrefixOf` fails, and remove the "returning a new object" path.
  - **F1.2** If keeping a fallback is deliberate, document it in the `getResult()` docstring and in the stated intent, and mark the abandoned partial so its holders can tell (for example `_setComplete()` on it plus an error flag in `info()`).

### F2. `_ExposureEdges` says it uses `frameTimes()`'s edge rule, but its off-edge rule and the "complete pulse" requirement are not what `frameTimes()` does

- **Where:** acq4/devices/Camera/Camera.py:865–903 (docstring 866–871, `completePulses` 901–903); compare 1036–1055
- **Problem:** The class docstring says it "Uses CameraTaskResult.frameTimes()' edge rule … (an off-edge, less by more than 0.5)". `frameTimes()` actually defines off-edges as `exd < 0.5` (line 1048), which counts every non-rising sample. Its off-times also feed only `txLen`/`expLen`, which nothing uses (dead code moved by this diff into `_computeFrameTimes`). Frame times come from on-edges alone. So the "on-edge followed by an off-edge" settling rule is this change's own conservative choice, not a rule shared with `frameTimes()`. The test helper `completePulses` in `tests/test_camera_partial_results.py` makes the same false claim ("that frameTimes() would see as complete"). The next person will believe two pieces of code share one rule. They will either "fix" `frameTimes()` to `< -0.5` thinking it is a typo that breaks the settled count, or change `frameTimes()`'s edge detection without realizing the settled-frame count is a separate copy that must stay compatible. Nothing checks that the two agree except the tests' copy of the same assumption. The reason for waiting for the off-edge (instead of settling a frame at its on-edge) is not written down anywhere.
- **Importance:** 3 — a false cross-reference on the code that decides which frames are final; a future edit to either side will be based on a wrong model.
- **Action:** fix
- **Solutions:**
  - **F2.1** Reword the docstring: on-edges match `frameTimes()` (int32 diff > 0.5, `+1` index, `startsHigh` sample 0). A frame settles once its pulse has also ended (diff < −0.5), and say why. Fix the test helper's docstring the same way.
  - **F2.2** Also remove the dead `offTimes`/`txLen`/`expLen` computation and the empty `Normal`-mode `pass` branch from `_computeFrameTimes`, so readers stop taking its off-edge rule as meaningful.

### F3. Whether frame times are precise is decided by two independent copies of the trigger condition

- **Where:** acq4/devices/Camera/Camera.py:831–837, 1057–1065
- **Problem:** `_preciseTimingApplies()` claims to report "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel", but it re-derives the condition (`triggerMode != "Normal"` or `triggerProtocol`, plus an exposure channel) instead of sharing it with `frameTimes()`, which has its own inverted copy. If someone changes when `frameTimes()` uses the exposure channel, for example to add the Normal-mode guess its comment describes, `_settledFrameCount` and `settleSpecs` will silently report the wrong settling behavior. Frames would then be published with times that later change, or held back for no reason. Nothing ties the two together.
- **Importance:** 3 — two copies that must agree, on the logic behind the "settled means final" guarantee for cameras.
- **Action:** fix
- **Solutions:**
  - **F3.1** Have `_computeFrameTimes` branch on `self._task._preciseTimingApplies()` (or a shared helper) instead of re-testing `camCmd`.

### F4. Fixed-count acquisitions are detected by whether the future has a `peekAtResult` method

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Problem:** `partialResult()` uses `getattr(self._future, "peekAtResult", None)` to tell a streaming `FrameAcquisitionFuture` from the `asynch(driverSupportedFixedFrameAcquisition)` future. Meanwhile `settleSpecs()`, a few lines below, uses `self.fixedFrameCount is not None` to decide the same thing. A reader has to work out from the comment that the method is missing on one future type. If a generic `peekAtResult` is ever added to the base future, or the method is renamed, fixed-count tasks will start (or streaming tasks will stop) publishing frames, with no error.
- **Importance:** 2 — indirect and fragile, but commented, and the fix is obvious.
- **Action:** fix
- **Solutions:**
  - **F4.1** Branch on `self.fixedFrameCount is None` and call `self._future.peekAtResult()` directly, matching `settleSpecs()`.

### F5. `_resultComplete` duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Problem:** The task keeps its own `_resultComplete` flag next to the `SettlementMixin` completion state on `resultObj`, and sets them in different places (`_finish`/constructor and `getResult`). A maintainer has two sources of truth to keep in step. One would expect "complete" to mean `self.resultObj.isComplete()`, and the code would read more simply that way.
- **Importance:** 2 — redundant state; easy to collapse.
- **Action:** fix
- **Solutions:**
  - **F5.1** Replace `_resultComplete` with `self.resultObj is not None and self.resultObj.isComplete()`.

### F6. `partialResult()` silently returns stale or `None` when another thread holds the lock, and its docstring doesn't say so

- **Where:** acq4/devices/Camera/Camera.py:793–802, 933–936
- **Problem:** The docstring says it "Returns None before the frame acquisition exists". It also returns the previous object, or `None` if no partial has been built yet, whenever `_partialLock` is taken: another DAQ reader thread (multi-board tasks) or `getResult()`. Separately, `_updatePartial` skips the whole update, including the new `daqResult`, whenever a consumer holds `result.lock`, for example a dock calling `asMetaArray()`. Neither case logs anything. Someone debugging why camera partials lag behind DAQ partials, or why the first partial is `None`, will find no trace and a docstring that names only one cause.
- **Importance:** 2 — the behavior is reasonable, but the reader is left to discover it.
- **Action:** fix
- **Solutions:**
  - **F6.1** In the `partialResult()` docstring, say that a contended update is skipped and the last published state (possibly `None`) is returned; the next chunk catches up.
