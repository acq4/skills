# Architecture review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: architecture. Scope: `acq4/devices/Camera/Camera.py`. To see how the camera code is called and what it calls, I read `DAQGeneric/resultAccumulator.py`, `DAQGeneric.py`, `NiDAQ/nidaq.py`, `Manager.Task`, `util/partial_results.py`, `Camera/taskGUI.py`, TaskRunner and the camera tests.

### F1. On a partial/final mismatch the camera warns and returns a new object, while every other device logs and raises

- **Where:** acq4/devices/Camera/Camera.py:776–784 (`getResult`), 949–952 (`_isPrefixOf`); compare acq4/devices/DAQGeneric/resultAccumulator.py `_finish`/`_fail`
- **Scope:** in-diff
- **Problem:** The change sets up one contract for all devices: the published partial is the object `getResult()` returns, and if the settled part disagrees with the final data, `getResult()` "logs and raises instead of returning a different object" (stated intent; `ResultAccumulator._fail`). `CameraTask.getResult` does the opposite. It logs a warning, builds a fresh `CameraTaskResult` and returns that. A test pins this (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`). So the same job, checking partial against final, now has two policies. The camera's policy loses three things the DAQ path gives:
  - The object docks and analysis modules already hold is orphaned. `isComplete()` stays False on it forever, so a consumer keyed on the live object never sees completion.
  - The failure only goes to the log, which breaks the AGENTS.md rule to let failures surface.
  - The check is weaker. `_isPrefixOf` compares frame identity only. For a camera, what "settled" promises is that the frame *times* are final (`asMetaArray`'s Time axis, derived from the exposure trace). The DAQ path checks settled values bit for bit; the camera path never checks that settled frame times still match the final ones. This matters together with F2: if the times rule drifts, wrong partial times go unnoticed.

  The mismatch cannot happen unless something is broken (the partial is a prefix slice of the same future's list). That is exactly when the project wants a loud failure.
- **Importance:** 3 — the camera follows a second error policy for a check every other device handles one way, and that contradicts the stated intent.
- **Action:** fix
- **Solutions:**
  - **F1.1** On mismatch, log an error and raise `RuntimeError`, as `ResultAccumulator._fail` does. Extend the check to compare `frameTimes()[0][:n]` of the settled frames before `_finish` with the times after it.
  - **F1.2** If returning a new object is wanted, weaken the cross-device contract in the stated intent and in `Task.addPartialResultHandler`'s docstring. Also complete the orphaned partial (mark it complete or failed) so consumers holding it are not left waiting.

### F2. The rule for when frame times are final lives in `CameraTask`, hand-copied from the rule in `CameraTaskResult._computeFrameTimes`, and the two already differ

- **Where:** acq4/devices/Camera/Camera.py:831–849 (`_preciseTimingApplies`, `_settledFrameCount`), 865–903 (`_ExposureEdges`), versus 1037–1083 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `CameraTaskResult` owns the daqResult and computes frame times from it. Deciding how many of those times are final is a question about that same computation, but the answer is split across the task and a helper class:
  - `_preciseTimingApplies` re-states `frameTimes()`'s trigger-mode condition. Its own docstring says it is "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel".
  - `_ExposureEdges` re-implements `frameTimes()`'s edge detection. Its docstring claims it "Uses CameraTaskResult.frameTimes()' edge rule", but the off-edge thresholds already differ: `exd < -0.5` at line 895 against `exd < 0.5` at line 1048.

  Nothing ties the two copies together. Anyone who changes `frameTimes()` has to find and update the mirror in another class, or frames are published as settled whose times later change. Two examples: implementing the frame-time guess that is still a `pass` in Normal mode (1057–1062), or fixing the off-edge threshold. F1 shows the final check would not catch that.
- **Importance:** 3 — when the computation changes, settlement goes silently wrong, and the person who pays is whoever next touches camera timing.
- **Action:** fix
- **Solutions:**
  - **F2.1** Move settlement into `CameraTaskResult`, for example `settledFrameCount(nArrived)` next to `_computeFrameTimes`. Make the "precise timing applies" predicate and the edge detector one piece of code that both use: `_computeFrameTimes` runs the detector over the whole trace, and the partial path runs it incrementally. `CameraTask.partialResult` then only passes in the frames that have arrived.

### F3. Publishing one mutable `CameraTaskResult` shared across threads adds locking machinery that buys the camera nothing

- **Where:** acq4/devices/Camera/Camera.py:629–632, 764–791, 793–815, 918–961 (`complete=` flag, `_clearCaches`, `_updatePartial` with `tryLock`, `_isPrefixOf`, `_finish`), 963–976 (unlocked `frames()`/`info()`)
- **Scope:** in-diff
- **Problem:** Decision challenged (the implementer's, from the stated intent): "The partial result *is* the final result. Device tasks publish the object `getResult()` will return, filled in place."

  For DAQ arrays this avoids copying large buffers. A camera result holds only a list of `Frame` references and a reference to the DAQ result, so a snapshot per partial costs almost nothing. Yet sharing one object forces the camera to add, and keep correct:
  - a second lock, `_partialLock`, taken non-blocking on the reader thread;
  - a double-checked `_resultComplete` flag;
  - `tryLock` on the result's lock so a GUI reader cannot stall the DAQ reader (updates are silently skipped while a reader holds it);
  - `_clearCaches`, which must mirror every cache field in `__init__`;
  - the prefix check and its mismatch branch (F1);
  - a dual-lifecycle constructor (`complete=`).

  `CameraTaskResult` used to be fixed once constructed. Now any new accessor or cached value must follow this lock discipline. `frames()`, `info()` and `daqResult()` already read state that the reader thread replaces. For example, `info()` reads `_frameTimesPrecise`, which `_clearCaches` resets. Consumers also read it outside the handler's lifetime: TaskRunner forwards partials through a queued signal, so the camera dock reads the object on the GUI thread after `fn` has returned, beyond `addPartialResultHandler`'s "only until fn returns". This makes `CameraTaskResult` harder to change for whoever extends camera results or adds analysis on them.
- **Importance:** 3 — significant concurrency machinery in a result class, for a guarantee that matters for DAQ buffers but not for frame lists.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Let the camera publish a new, fully constructed `CameraTaskResult(task, arrived[:n], daqResult, settled=n)` on each partial, and build the final result fresh in `getResult()`. This drops `_updatePartial`, `_finish`, `_isPrefixOf`, `tryLock`, and most of `_partialLock`. The cost is that the camera leaves the "partial is the final object" contract, which the docs would have to state per device. The camera dock already keys on `(id(result), settled)`, so it keeps working.
  - **F3.2** Keep the shared object, but put every accessor under the result's lock and document the lock discipline in `CameraTaskResult`'s docstring, so later accessors follow it.

### F4. Fixed-frame-count mode is detected by probing the future for an attribute instead of using `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` infers fixed-count mode from which future class `start()` happened to create (`asynch(...)` versus `FrameAcquisitionFuture`). `configure`, `start`, `stop` and the new `settleSpecs` all branch on `self.fixedFrameCount`. So the same mode has two signals, and the behaviour now depends on the shape of a future's interface. If a future type ever gains or drops `peekAtResult`, partials change silently and `settleSpecs` stops agreeing with them.
- **Importance:** 2 — small, with an obvious one-line fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`.

### F5. Camera per-run state is set only in `__init__`, while the rest of the change resets per-run state in `configure()`

- **Where:** acq4/devices/Camera/Camera.py:629–632, 646 (`configure`); compare DAQGeneric.py `configure` → `self._resultAcc.reset()`, nidaq.py `configure`, Manager.py `execute` → `_resetPartialResults`
- **Scope:** in-diff
- **Problem:** The change resets per-run partial state at the start of every run: `ResultAccumulator.reset()` in `DAQGenericTask.configure`, the NiDAQ task's `configure`, and `Task._resetPartialResults()` in `execute`. That assumes a `Task` can be executed again. `CameraTask` subclasses `DAQGenericTask` but keeps `resultObj`, `_resultComplete` and `_exposureEdges` from `__init__`. On a second execute the DAQ half resets and the camera half does not:
  - `partialResult()` and `getResult()` return the first run's completed object.
  - `_ExposureEdges` resumes from the previous run's scan index.

  Not resetting `resultObj` predates this change. The change adds more state with the same lifetime and leaves one object with two lifecycle conventions.
- **Importance:** 2 — re-execution is rare, but the fix is small and makes the camera follow the convention the change itself sets.
- **Action:** fix
- **Solutions:**
  - **F5.1** Reset `resultObj`, `_resultComplete` and `_exposureEdges` at the top of `CameraTask.configure()`, under `_partialLock`.
