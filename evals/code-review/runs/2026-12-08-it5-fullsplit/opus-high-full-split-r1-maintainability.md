# Maintainability review: acq4/devices/Camera/Camera.py

Range: mini-rig 175c16bf..claude/partial-task-results 8fe76c61, limited to `acq4/devices/Camera/Camera.py`.
Lens: maintainability. I assumed the code works and asked what the next reader, debugger or editor would get wrong.

### F1. `getResult()` falls back to returning a different object, which contradicts its docstring and the PR's own "loud failures" rule

- **Where:** acq4/devices/Camera/Camera.py:764–791 (docstring at 765, fallback at 776–781)
- **Scope:** in-diff
- **Problem:** The docstring says `getResult()` returns "the object partialResult() returned, if any". The stated intent says that when the final data disagrees with what was published, `getResult()` "logs and raises instead of returning a different object". `DAQGenericTask.getResult()` follows that rule. The camera does not: when the final frames do not extend the partial frames, it logs one warning and returns a new `CameraTaskResult`. Anything that kept the partial object (a TaskRunner dock, an analysis module, a programmatic handler) now holds an object whose `isComplete()` stays False and whose frames never update. Nothing reaches that consumer, and the warning gives no frame counts. Someone debugging "the camera dock froze on a half-finished result" has to find a generic warning in the log and then work out that the docstring is wrong. A test (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`) pins this behaviour, so the difference from the DAQ path was deliberate, but the code does not say why.
- **Importance:** 3. The docstring and the PR's stated guarantee are both false on this path, and the failure is invisible to the consumer it affects.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Follow the DAQ rule: log, then raise, as `DAQGenericTask.getResult()` does, and update the test.
  - **F1.2** If returning a new object is what the camera should do, say so and why in the docstring ("…unless the final frames do not extend it; then a new, complete object"), and put the partial and final frame counts in the warning.

### F2. `_ExposureEdges` says it uses `frameTimes()`' edge rule, but its off-edge rule is different

- **Where:** acq4/devices/Camera/Camera.py:865–871 (docstring), 895 (`exd < -0.5`), compared with 1048 (`frameTimes()`: `np.argwhere(exd < 0.5)`)
- **Scope:** in-diff
- **Problem:** The class docstring says it "Uses CameraTaskResult.frameTimes()' edge rule" and defines an off-edge as a drop "by more than 0.5". `frameTimes()` actually builds `offTimes` from `exd < 0.5`. That matches every sample that does not rise, not just falling edges. The on-edge rule matches; the off-edge rule does not. A reader who trusts the docstring will think the settlement count and the final timing share one rule, so a later edit to either side will look safe when it is not. The test oracle's docstring (`completePulses` in test_camera_partial_results.py, "Pulses … that frameTimes() would see as complete") repeats the claim, so the tests will not catch this. At the moment it does no harm, because `frameTimes()` uses `offTimes` only for `txLen`/`expLen`, and nothing reads either value. That gap is exactly what makes the false claim easy to miss.
- **Importance:** 3. A comment states an equivalence the code does not have, at exactly the spot where the two copies must agree.
- **Action:** fix
- **Solutions:**
  - **F2.1** Narrow the docstring: the on-edge rule (and the *startsHigh* sample-0 rule) matches `frameTimes()`; off-edges are true falling edges (`< -0.5`), which `frameTimes()` does not compute. Fix the test oracle's docstring the same way.
  - **F2.2** Separately, and outside this diff, log as friction that `frameTimes()`' `offTimes` uses `exd < 0.5` and feeds only unused values.

### F3. Both duplicated rules point at `frameTimes()`, but `frameTimes()` does not point back

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 865–903 (`_ExposureEdges`), 1012–1100 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** Two pieces of new code restate decisions that `_computeFrameTimes()` makes: when exposure-based "precise" timing applies (trigger mode, `triggerProtocol`, an exposure channel present), and how exposure edges are found. Their docstrings name `frameTimes()`, which helps someone reading the new code. But the code most likely to change is `frameTimes()`, the old heuristic, and nothing there mentions the copies. Someone who changes the trigger condition or the edge threshold in `frameTimes()` will not know that frames can now count as "settled" with times that later change. Only the cross-checking tests (`test_partial_frame_times_are_final_times`, `test_final_matches_legacy`) would catch the drift, and only for the modes they cover.
- **Importance:** 2. The coupling is real but runs one way, and a one-line note fixes it.
- **Action:** fix
- **Solutions:**
  - **F3.1** Add a short comment in `_computeFrameTimes()` at the trigger-mode branch and at the edge detection: "partial-result settlement (`_preciseTimingApplies`, `_ExposureEdges`) mirrors this rule".
  - **F3.2** Have `_computeFrameTimes()` call `task._preciseTimingApplies()` for its branch condition, so only one copy of the trigger rule exists.

### F4. Partial updates are dropped silently when a lock is busy, and nothing records it

- **Where:** acq4/devices/Camera/Camera.py:801–802 (`_partialLock.acquire(blocking=False)` returns the stale `resultObj`), 933–937 (`_updatePartial` returns when `self.lock.tryLock()` fails)
- **Scope:** in-diff
- **Problem:** Never blocking the reader thread is the right design, and the `_updatePartial` docstring says updates are skipped. But a consumer that holds `result.lock` for a long time (for example a slow `asMetaArray()` on the GUI thread) makes every partial skip with no log, counter or flag. The camera's settled count then stops moving until the lock is released. The PR says the DAQ path reports a listener that holds the result too long; the camera keeps no such trace. Someone debugging "the camera dock stops updating mid-run" has nothing to look at.
- **Importance:** 2. The behaviour is intended and documented in code, but it leaves no trace for whoever debugs it.
- **Action:** fix
- **Solutions:**
  - **F4.1** Count skipped updates on the result (or log at debug level on the first skip of each run), so a frozen camera partial can be diagnosed.

### F5. `completePulses()` says what it counts but not why a frame waits for the falling edge

- **Where:** acq4/devices/Camera/Camera.py:901–903, used at 849–851 (`_settledFrameCount`)
- **Scope:** in-diff
- **Problem:** `frameTimes()` sets a frame's time from its on-edge alone. `_settledFrameCount` holds a frame back until an off-edge follows that on-edge. The docstring ("Number of on-edges followed by an off-edge") says what is counted but gives no reason for the stricter rule. A maintainer could easily "simplify" it to `len(self._onEdges)`, believing that equivalent to the timing rule, and change when frames settle. Also, the name `_settledFrameCount` reads as a pure query, but it advances the incremental edge state.
- **Importance:** 2. The rationale cannot be recovered from the code, and the obvious simplification would change behaviour.
- **Action:** fix
- **Solutions:**
  - **F5.1** Add one line to `completePulses()` saying why the off-edge is required, for example that a pulse is not known to be a whole exposure until it ends.
