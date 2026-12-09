# Maintainability review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

### F1. `_ExposureEdges` says it uses `frameTimes()`' edge rule, but its off-edge rule is different, and nothing connects the two copies

- **Where:** acq4/devices/Camera/Camera.py:865–906 (`_ExposureEdges`), 1036–1048 (`_computeFrameTimes` edge detection)
- **Scope:** in-diff
- **Problem:** The class docstring says it "Uses CameraTaskResult.frameTimes()' edge rule" and defines an off-edge as a sample that falls by more than 0.5 (`exd < -0.5`). `_computeFrameTimes` actually uses `exd < 0.5` for `offTimes`, which matches every sample that does not rise, so the two rules do not agree. Pulse detection now exists in two places that have to agree (the settled frame count assumes it matches the frame times that will be computed), and the docstring is the only link between them. `_computeFrameTimes` has no pointer back to `_ExposureEdges`. Someone who trusts the docstring will assume the rules are the same, and someone who changes the edge logic in `frameTimes()` will not know there is a second copy to update. The settled-frame gate in `_settledFrameCount` would then quietly drift away from the times it is supposed to guard.
- **Importance:** 3 — the comment makes a claim the code contradicts, about logic that is duplicated on purpose and has to stay in step.
- **Action:** fix
- **Solutions:**
  - **F1.1** Make the docstring accurate: on-edge detection and the `startsHigh` rule match `frameTimes()`, while the off-edge test is `< -0.5` because only completed pulses count. Add a one-line note in `_computeFrameTimes` saying that `_ExposureEdges` copies its on-edge rule.
  - **F1.2** Move the on-edge rule (int32 cast, `diff > 0.5`, first-sample rule under `triggerProtocol`) into one small helper and call it from both places, so they cannot drift apart.

### F2. When the final frames do not extend the partial, the camera returns a different object, which the stated contract says never happens

- **Where:** acq4/devices/Camera/Camera.py:775–785
- **Scope:** in-diff
- **Problem:** The intent says that if settled data disagrees with the final data, "`getResult()` logs and raises instead of returning a different object", and that the partial result *is* the final result. In the camera path, a non-prefix mismatch only logs a warning and then builds a new `CameraTaskResult`. A consumer still holding the partial object sees `isComplete()` stay False forever, with only a warning in the log to explain it. Anyone reading the PR description, or the DAQ side that does raise, will expect the camera to follow the same rule and will debug elsewhere first. The `getResult()` docstring ("the object partialResult() returned, if any") also hides this branch.
- **Importance:** 3 — this fallback contradicts the documented contract and leaves partial-result holders stranded with nothing but a log line.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Raise like the DAQ path does, after logging, so the camera follows the stated "loud failure" rule.
  - **F2.2** If returning a new object is intended for cameras, say so in the `getResult()` docstring and in the PR's contract, and mark the abandoned partial object somehow (for example, complete it with a flag) so its holders are not left waiting.

### F3. Contention makes `partialResult()` return stale data without saying so

- **Where:** acq4/devices/Camera/Camera.py:793–816 (`partialResult`), 933–947 (`_updatePartial`)
- **Scope:** in-diff
- **Problem:** There are two non-blocking paths that drop an update and leave no trace. `partialResult()` returns the previous `resultObj` unchanged if `_partialLock` is busy, and its docstring does not mention this. `_updatePartial` does nothing if a consumer holds `result.lock` (for example, while it computes `asMetaArray()`). Its docstring does mention this, but no log or counter records it. Someone investigating "frames lag behind the DAQ" or "settlement()['frames'] stalls while a dock is repainting" has nothing to go on, and could reasonably assume every call that returned an object refreshed it.
- **Importance:** 2 — the next partial catches up, but the behavior is surprising and invisible.
- **Action:** fix
- **Solutions:**
  - **F3.1** Add to the `partialResult()` docstring that it returns the previous state unchanged when another partial or `getResult()` holds the state, or when a consumer holds the result's lock.
  - **F3.2** Log skipped updates at debug level so lag can be traced.
