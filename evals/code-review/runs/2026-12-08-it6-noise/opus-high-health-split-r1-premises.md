# Premises review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: premises. I looked for the requirements and contracts that push the most complexity into the camera's part of the partial-results change.

### F1. Requiring the partial and final result to be the same object makes CameraTaskResult a mutable, lock-guarded object, and the camera gets nothing back for it

- **Where:** acq4/devices/Camera/Camera.py:629–633, 764–791, 793–816, 906–965, 979–984, 1008–1014
- **Scope:** in-diff
- **Problem:** The rule "the partial result *is* the final result" was designed for the DAQ side. There it avoids copying large sample buffers, and it keeps settled values identical bit for bit because they are written once into one array. Applied to the camera, it brings in:
  - a second lock (`_partialLock`, taken non-blocking) and a double-checked `_resultComplete` flag;
  - `_updatePartial`, which uses `tryLock` and skips the update whenever a consumer holds `result.lock`;
  - `_clearCaches` on every update;
  - `_finish`, plus `_isPrefixOf` and a fallback path (see F3);
  - moving all of `frameTimes()` and `asArray()`'s return under the lock, so that cached `_frameTimes`, `_arr` and `_marr` cannot be cleared halfway through.

  A consumer holding the result also sees `frames()`, `info()` and `frameTimes()` change between calls. None of this is needed for safety. Frames are immutable objects shared by reference, and the DAQ result is already the in-place `TaskResultArray`. So a fresh snapshot per partial, `CameraTaskResult(task, arrived[:n], daqResult, complete=False)`, costs one list slice. It would need no locks, no cache invalidation and no prefix reconciliation. The only in-tree code that depends on identity is the camera dock's dedupe key `(id(result), settlement()['frames'])` (taskGUI.py:120), and keying on the settled count alone would do the same job. Tests asserting `final is res` would have to change.
- **Importance:** 3. This is the largest share of the camera diff, and it is spent on a guarantee no camera consumer uses. It is still an explicit framework-wide contract, so dropping it for one device is a design call, not a local cleanup.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Make camera partials immutable snapshots (a new `CameraTaskResult` per partial, sharing Frame objects and the DAQ `TaskResultArray`). Have `getResult()` build the final object as before. Change the dock to key on settled count. Narrow the contract wording to "DAQ-backed results are the same object".
  - **F1.2** Keep the identity contract, and log it as friction in `docs/architecture-friction.md` (in-place mutation of a non-array result type) so the cost is on record if more device types adopt partials.

### F2. Making partial frames final duplicates frameTimes()' exposure logic incrementally, and the copy already disagrees with the original

- **Where:** acq4/devices/Camera/Camera.py:818–850, 865–903; compare 1040–1090 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** "Frames count as settled only once the DAQ exposure data explaining their timing has settled" drives three pieces of code:
  - `_preciseTimingApplies()`, a second copy of `frameTimes()`' trigger-mode condition;
  - `_ExposureEdges`, an incremental second copy of its edge detection, including the `triggerProtocol`/`ex[0] > 0.5` special case;
  - `_settledFrameCount()`.

  All three must stay in lockstep with `_computeFrameTimes`. They are already out of step:
  - The `_ExposureEdges` docstring says it uses frameTimes' rule, where an off-edge is a fall of more than 0.5 (`exd < -0.5`, line 895). But `frameTimes()` uses `exd < 0.5` (line 1048).
  - More to the point, off-edges have no effect on frame times. `offTimes` only feed `txLen`/`expLen` (1052–1055), and nothing reads those. Frame *i*'s time is `onTimes[i]` once its on-edge has settled. So the "complete pulse" requirement in `completePulses()` (on-edge followed by an off-edge) is stricter than exactness needs. It delays every frame by one exposure, and the `_lastOff` tracking exists only for that.

  On the benefit side: the only in-tree consumer of camera partials, the dock, shows `frames()[-1].data()` and never reads partial frame times. `AnalysisModule.newPartialFrame` does nothing by default. Exact partial frame times are promised to future programmatic consumers only. Camera behaviour is also unverified on hardware (see the stated intent).
- **Importance:** 3. Roughly 80 lines of duplicated timing logic must track a function they already misdescribe, to serve a guarantee no current consumer reads.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Weaken the premise: settle frames as they arrive, and document that partial `frameTimes()` are provisional until `isComplete()`. Delete `_ExposureEdges`, `_settledFrameCount` and `_preciseTimingApplies`. Give `settleSpecs()['frames']` a finite delay in all non-fixed-count cases.
  - **F2.2** Keep exactness but settle on on-edges only (exactly what `frameTimes()` uses). Drop `_lastOff`/off-edge tracking. Correct the docstring so it claims only the on-edge rule.
  - **F2.3** Keep exactness and move the edge rule into one helper that both `_computeFrameTimes` and the incremental tracker call, so the two cannot drift.

### F3. Final frames that do not extend the partial only produce a warning, against the stated loud-failure contract

- **Where:** acq4/devices/Camera/Camera.py:774–785, 949–952
- **Scope:** in-diff
- **Problem:** The stated intent says that when settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object", and the DAQ accumulator does exactly that (`_fail` raises RuntimeError). The camera instead logs a warning and quietly returns a *different* object. A consumer that kept the partial is left holding a stale object that is never marked complete. The case also looks unreachable: the frame future's `_frames` list only ever grows, and `peekAtResult()` returns slices of it. So the check costs code, a dedicated test, and a contract exception, and guards against nothing that can happen.
- **Importance:** 2. It is inconsistent with the contract the rest of the change enforces, but there is no realistic trigger.
- **Action:** fix
- **Solutions:**
  - **F3.1** Raise (log an error, then `RuntimeError`) as the DAQ accumulator does. Or, if F1.1 is adopted, delete `_isPrefixOf` and the fallback entirely.

### F4. `validFrames` is stored metadata that always equals the stored frame count

- **Where:** acq4/devices/Camera/Camera.py:967–977, 852–862
- **Scope:** in-diff
- **Problem:** `info()` now adds `validFrames = len(frames)` to every camera result. That includes the stored `frames` file of tasks that never set `updateInterval`, which goes against "without it nothing changes". On a completed result it can only equal the array's first dimension, so it records nothing the data does not already show. It exists for symmetry with the DAQ `validSamples`. It also made the legacy-equivalence tests pop the key before comparing.
- **Importance:** 2. It is a small permanent format addition that carries no information for cameras.
- **Action:** ask_human
- **Solutions:**
  - **F4.1** Add `validFrames` only to partial (incomplete) results, or drop it and let consumers use `settlement()['frames']` while the task runs and `len(frames())` once it has finished.
