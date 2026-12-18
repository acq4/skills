# Architecture review — acq4/devices/Camera/Camera.py

Change: `mini-rig` (175c16bf) .. `claude/partial-task-results` (8fe76c61), scoped to `acq4/devices/Camera/Camera.py`.
Lens: architecture (where responsibilities sit, coupling, extra synchronization, second mechanisms). Line numbers refer to the head revision.

### F1. The rule for which frames have final times is copied into CameraTask, apart from the code that computes those times

- **Where:** acq4/devices/Camera/Camera.py:831–851 (`_preciseTimingApplies`, `_settledFrameCount`), 865–903 (`_ExposureEdges`), 1012–1090 (`CameraTaskResult._computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** "Settled means final" for cameras depends on two pieces of code agreeing by hand. `CameraTaskResult._computeFrameTimes` decides how frame times are computed: whether exposure timing applies, how edges are detected, and the `triggerProtocol` start-high special case. `CameraTask` holds a second copy of each decision: `_preciseTimingApplies` repeats the trigger-mode/exposure test, and `_ExposureEdges` reimplements edge detection incrementally (its docstring says it "Uses CameraTaskResult.frameTimes()' edge rule"). The copies already differ. `_computeFrameTimes` finds off-edges with `exd < 0.5` (line 1048) and `_ExposureEdges` uses `exd < -0.5`. Also, `_settledFrameCount` requires an off-edge after each on-edge, but a frame's precise time depends only on its on-edge. Neither difference changes a published value today. Still, the next person to change frame timing has to know that a second copy on another class is what makes partial frames safe to publish. Examples of such changes: filling in the empty Normal-mode branch at 1056, or changing how extra frames are extrapolated. If they miss it, partial frames show times that the final result rewrites, and nothing in `getResult()` checks frame times. Only the first-N-frames identity check runs.
- **Importance:** 3 — the camera's settled-equals-final guarantee depends on two copies of one rule that are already out of step.
- **Action:** fix
- **Solutions:**
  - **F1.1** Let `CameraTaskResult` own both decisions. Give it one "precise timing applies" predicate and one edge detector, used by both `_computeFrameTimes` and the settled-frame count (for example `CameraTaskResult._settledFrameCount(arrived)`). `CameraTask.partialResult()` then only asks the result how many frames are final.
  - **F1.2** At least make `_computeFrameTimes` take its on-edges from the same helper `_ExposureEdges` uses, so the edge rule exists once, and fix the docstring that claims the rules match.

### F2. getResult() handles a mismatch by warning and returning a new object, unlike the DAQ path and the stated contract

- **Where:** acq4/devices/Camera/Camera.py:775–785; compare acq4/devices/DAQGeneric/resultAccumulator.py `_fail` / `getResult`
- **Scope:** in-diff
- **Problem:** The intent says: "If settled values, layout or dtype disagree with the final data… `getResult()` logs and raises instead of returning a different object." `ResultAccumulator` does exactly that through `_fail`. `CameraTask.getResult()` does the opposite when the final frames do not extend the published ones: it logs a warning, builds a new `CameraTaskResult` and returns it. Anyone who kept the partial object (which the API documents as "the object getResult() will return") never sees `isComplete()` become True and gets no error. AGENTS.md forbids exactly this, turning a failure into a plausible-looking result. It also means device tasks now report the same failure in two different ways. In addition, the branch looks unreachable. Partial frames are a slice of `peekAtResult()`, a copy of `_FrameAcquisitionFuture._frames`, and the final frames are that same list from `wait()`, so the identity-prefix test cannot fail unless the future breaks its own contract. That makes it defensive code for a state that cannot occur.
- **Importance:** 3 — goes against the PR's own failure policy and the project's error-handling rule; today it is a dead path.
- **Action:** fix
- **Solutions:**
  - **F2.1** On a mismatch, log an error and raise as `ResultAccumulator._fail` does (or share that helper), so both device paths fail the same way.
  - **F2.2** Drop `_isPrefixOf` and the fallback, since the future's design makes a mismatch impossible, and always `_finish()` the existing object.

### F3. Contention on the camera result is handled differently from the DAQ result

- **Where:** acq4/devices/Camera/Camera.py:933–947 (`_updatePartial` uses `tryLock`), 954–961 (`_finish` blocks on `self.lock`), 775 (`getResult` holds `_partialLock` while doing so); compare resultAccumulator.py `_FINISH_LOCK_TIMEOUT`
- **Scope:** in-diff
- **Problem:** The PR sets a policy for a consumer holding the result too long: `ResultAccumulator._finish` waits `_FINISH_LOCK_TIMEOUT` (2 s), then logs and raises, and the intent states that as the rule. The camera adds two more locks (`CameraTask._partialLock` and the result's `Mutex`) with a different policy. While running, a contended update is skipped silently. At the end, `_finish` waits on `result.lock` with no limit. A consumer that holds `result.lock` for a long time therefore stalls `CameraTask.getResult()` without an error, and with it the task's result collection and the camera restart that follows. A DAQ-backed device in the same task would raise instead. Anyone reasoning about how partial results behave under a slow handler now has to learn two policies.
- **Importance:** 2 — a second mechanism for something the PR already solved once; it matters only with a slow consumer.
- **Action:** fix
- **Solutions:**
  - **F3.1** In `_finish`, acquire `result.lock` with the same timeout and failure path as `ResultAccumulator` (share the constant and the `_fail` helper).
  - **F3.2** Or relax the stated contract to "DAQ results only" and document that camera completion waits on consumers.

### F4. The camera result changes shape while consumers read it, with no consistent-snapshot API

- **Where:** acq4/devices/Camera/Camera.py:906–961, 963–975 (`frames()`, `info()` read without the lock), 1004–1010 (`daqResult()` unlocked, `frameTimes()` locked), 979–1002 (`asArray`/`asMetaArray` locked)
- **Scope:** in-diff
- **Problem:** "The partial result *is* the final result" works for `TaskResultArray`: its shape is fixed at allocation and a settled prefix never changes, so a reader that takes `settlement()` and slices gets a consistent view without locks. Applied to `CameraTaskResult`, the same object grows. Each partial replaces `_frames` and clears the cached `_arr`, `_marr` and `_frameTimes`. Some accessors take `result.lock` and some do not. Several calls in a row can therefore describe different frame sets: `res.frames()` then `res.frameTimes()`, or `asMetaArray()` against `settlement()['frames']`, or `info()['preciseTiming']`, which now depends on whether `frameTimes()` ran since the last update. To get a consistent view, a consumer has to know to hold `result.lock` across its calls. That is an undocumented internal attribute, and holding it is also what makes the producer skip updates (F3). This is the camera's share of the cost of the "same object" decision. It falls on every consumer added later: `AnalysisModule.newPartialFrame` implementers and programmatic `addPartialResultHandler` users. Today's camera dock avoids it only because it reads just `frames()[-1]`.
- **Importance:** 3 — the threading contract for a new public API is implicit and easy to get wrong for each new consumer.
- **Action:** ask_human
- **Solutions:**
  - **F4.1** Make `result.lock` part of the documented contract ("hold `result.lock` across reads for a consistent view") and take it in `frames()`, `info()` and `daqResult()` too.
  - **F4.2** Add a snapshot accessor, for example `result.snapshot()` returning an immutable `CameraTaskResult` of the settled frames. Consumers use that during the run.
  - **F4.3** Weaken the "partial is the final object" contract for cameras: `partialResult()` returns a fresh immutable result per update and only `getResult()` returns the long-lived object. This gives up identity, which the camera dock uses only as a repaint key.

### F5. Camera settle specs promise frame updates that only another device's DAQ thread can deliver

- **Where:** acq4/devices/Camera/Camera.py:818–829 (`settleSpecs`, `SettleSpec(0.0, "camera timestamps")`), 793–799; acq4/devices/NiDAQ/nidaq.py:292 (only caller of `emitPartialResults`); acq4/Manager.py:1366–1380
- **Scope:** in-diff (camera spec); fix may be outside-diff
- **Problem:** Camera partials are pulled from DAQ reader threads, so the camera's live updates depend on some other device having buffered DAQ input. `settleSpecs()` reports as if the camera updated on its own: in non-precise mode it declares `frames` with delay 0. In a task with no buffered DAQ channels, for example a camera-only task with `updateInterval` set, no partials are ever emitted. `partialUpdateReport` still sees every spec as `updates`, so the red `!` stays hidden and the user is told nothing. The intent lists "no buffered DAQ channels → no partials" as a known limit. What it does not account for is that the report then gives the wrong answer. Only the task as a whole knows whether anything drives partials, so neither the camera nor any other device can report this correctly.
- **Importance:** 2 — a misleading indicator in a configuration the PR knows about; no data is wrong.
- **Action:** fix
- **Solutions:**
  - **F5.1** In `Manager.Task.settleSpecs()`, when updates are on and no device task can drive emission (no buffered DAQ input), add a task-level `''` spec with `math.inf` and the reason "no buffered DAQ channels". This is outside the diff.
  - **F5.2** Or note the dependency in the camera's frames reason ("updates with DAQ chunks").

### F6. partialResult() detects fixed-frame mode by duck typing the future

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` tells the two acquisition modes apart by whether the future object has a method, even though the task already knows the mode (`self.fixedFrameCount`, which `settleSpecs` uses for the same decision). The partial path now depends on which methods `asynch(...)` futures happen to lack. If that future type ever gains `peekAtResult`, or `acquireFrames` loses it, fixed-count tasks start publishing frames that `settleSpecs` declares as never settling, or free-run tasks stop publishing frames, with no error.
- **Importance:** 2 — small coupling to an incidental detail of the interface; easy to remove.
- **Action:** fix
- **Solutions:**
  - **F6.1** Branch on `self.fixedFrameCount is not None` (publish no frames), and otherwise call `self._future.peekAtResult()` directly.
