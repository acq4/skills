# Code-health review: acq4/devices/Camera/Camera.py

Range: mini-rig 175c16bf..claude/partial-task-results 8fe76c61, limited to `acq4/devices/Camera/Camera.py`.

The simplest version I sketched: `partialResult()` builds the `CameraTaskResult` once and fills it in place. It sets `settlement()['frames']` to the number of arrived frames whose times are final. That number is "all arrived" when frame times come from the camera. When they come from the exposure channel, it is the number of on-edges in the settled exposure prefix, found with the same edge code `frameTimes()` uses. `getResult()` completes that same object, and `settleSpecs()` reports `'frames'`. The codebase already has everything this needs: `SettlementMixin`, `peekAtResult()` and the settled DAQ result. What it lacks is a shared piece for frame timing: the "do times come from exposure?" rule and the edge rule both live only inside `frameTimes()`.

The actual change has four pieces my sketch does not:
- a second, incremental copy of the edge rule (`_ExposureEdges`);
- a second copy of the precise-timing rule (`_preciseTimingApplies`);
- a warn-and-return-a-new-object fallback in `getResult()`;
- a `getattr` check of the future's type.

It also adds layered non-blocking locks. I judged those worth their cost, because the reader thread must never wait. Splitting out `frameTimes()`/`_computeFrameTimes()` and moving `asArray()`'s return under the lock are also fine.

### F1. `_ExposureEdges` is a second copy of `frameTimes()`' edge rule, and its docstring says the two match when they don't

- **Where:** acq4/devices/Camera/Camera.py:865–903 (`_ExposureEdges`), 839–851 (`_settledFrameCount`), 1036–1055 (edge code in `_computeFrameTimes`)
- **Scope:** in-diff (copy and docstring); the original in `_computeFrameTimes` is outside the diff
- **Problem:** For cameras, the rule that says when a frame is settled lives in a separate class written from scratch. It does not reuse the code that produces the frame times. The class docstring says it "Uses CameraTaskResult.frameTimes()' edge rule … an off-edge, less by more than 0.5". But `frameTimes()` finds off-edges with `exd < 0.5` (line 1048), not `exd < -0.5` (line 895). Its frame times also never use off-edges: `offTimes` only feeds `txLen`/`expLen`, and nothing reads either. So `completePulses()`' "on-edge followed by an off-edge" rule cannot be traced back to `frameTimes()` at all. It is a separate, more conservative policy, and nothing explains why. Camera partials rely on "settled frame times are final times", and the result never checks this. The DAQ path, by contrast, raises when settled values differ from the final data. So if someone later edits one copy without the other, settled frames can quietly get different final times. A reader also has to compare two edge detectors by hand to trust the camera partials. An incremental scan is a reasonable choice (a test pins "never rescans"). Keeping the rule in two places is the part that doesn't pay for itself.
- **Importance:** 4: "settled means final" for cameras now depends on two copies of the edge rule that already differ, plus a docstring that is wrong, and nothing checks it
- **Action:** fix
- **Solutions:**
  - **F1.1** Move on/off-edge detection into one function, e.g. `_exposureEdges(ex, startsHigh) -> (onInds, offInds)`. Have both `_computeFrameTimes` and `_ExposureEdges.update` call it on their own slice, and fix the docstring to say what the rule actually is.
  - **F1.2** If the off-edge requirement is meant as a policy (a frame counts only once its exposure has ended), say so in `completePulses()`' docstring. Stop claiming it matches `frameTimes()`.
  - **F1.3** Add a test or debug check that settled frame times equal the final `frameTimes()` values, the counterpart of the DAQ accumulator's "differs from its published settled values" check.

### F2. `_preciseTimingApplies()` is a second copy of the branch condition inside `frameTimes()`

- **Where:** acq4/devices/Camera/Camera.py:831–837, 1057–1067
- **Scope:** in-diff (copy); the original in `_computeFrameTimes` is outside the diff
- **Problem:** Its docstring says it is "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". It answers that by writing the trigger test out again: `triggerMode != "Normal" or triggerProtocol`, plus `"exposure" in bufferedChannels`. `frameTimes()` makes the same decision a different way: it checks whether the result has an `exposure` column, its `triggerMode == "Normal" and not triggerProtocol` branch does nothing (`pass`), and it also needs `len(onTimes) > 0`. Both `settleSpecs()` and `_settledFrameCount()` depend on this copy. The `Normal`-mode branch carries an open "Can we make a good guess…" comment, so it is a likely place for future work. Whoever fills it in will change frame timing without touching the settle rule, and the camera partials will then publish frame times that later change.
- **Importance:** 3: a duplicated decision whose two copies already differ in form, with a known spot where someone is likely to change one of them
- **Action:** fix
- **Solutions:**
  - **F2.1** Put the trigger test in one predicate, e.g. `CameraTask._framesTimedByExposure()`. Have `_computeFrameTimes` use it to choose the precise branch, and have `_preciseTimingApplies` call it.

### F3. When frames don't match, the camera's `getResult()` warns and returns a new object, unlike the policy the rest of the change follows

- **Where:** acq4/devices/Camera/Camera.py:774–785, 949–952
- **Scope:** in-diff
- **Problem:** The stated design says: "If settled values, layout or dtype disagree with the final data … `getResult()` logs and raises instead of returning a different object". `ResultAccumulator.getResult()` follows that and raises `RuntimeError`. The camera does the opposite. If the final frames don't extend the published ones, it logs a warning, builds a fresh `CameraTaskResult` and returns it, and a test pins this (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`). Any consumer still holding the partial object (docks, analysis modules) sees a result that is never completed, and the only sign is a log line. Two producers now handle the same contract in opposite ways, so readers and consumers can't rely on one rule.
- **Importance:** 3: goes against the stated "loud failures" design and the DAQ path, and the cost falls on partial-result consumers
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Log at error level and raise, matching `ResultAccumulator`, and update the test.
  - **F3.2** If falling back is deliberate for cameras (for example, because the acquisition thread can drop frames), state that exception in `getResult()`' docstring and the PR description, and mark the abandoned partial object so its holders can tell.

### F4. `partialResult()` tells fixed-count acquisitions apart by checking for a method on the future, when `fixedFrameCount` already says so

- **Where:** acq4/devices/Camera/Camera.py:809–811, 820–821
- **Scope:** in-diff
- **Problem:** `peek = getattr(self._future, "peekAtResult", None)` stands in for "is this a fixed-count acquisition?". `settleSpecs()` asks the same question directly with `self.fixedFrameCount is not None`. That makes two signals for one fact. The duck-typed check also stops being correct as soon as the fixed-count future gains a `peekAtResult()`, or any future loses it.
- **Importance:** 2: small and easy to fix, and it makes the class consistent
- **Action:** fix
- **Solutions:**
  - **F4.1** Use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()` and drop the `getattr`.
