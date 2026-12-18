# Premises review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: which requirements and contracts force the most complexity into the camera part of the change, and does what they buy justify it. Line numbers refer to the head version of `acq4/devices/Camera/Camera.py`.

Who consumes a camera partial in the tree today:
- `CameraTaskGui.handlePartialResult` / `_showLiveImage` (`acq4/devices/Camera/taskGUI.py:117-133`). It reads `settlement()['frames']` and draws `frames()[-1].data()`, and it uses `id(result)` in a dedupe key. It never calls `frameTimes()`, `asArray()` or `asMetaArray()` on a partial.
- `AnalysisModule.newPartialFrame`. It is a no-op, and nothing in the tree overrides it.
- `Task.settleSpecs()` feeds the TaskRunner `!` report (`TaskRunner.py:46-53`), which shows the `frames` SettleSpec delay and reason.
- Tests.

### F1. Holding frames back until the exposure trace settles buys "final frame times" for partials, but nothing reads partial frame times

- **Where:** acq4/devices/Camera/Camera.py:810-812, 818-829, 831-850, 865-903 (`_ExposureEdges`), 1008-1012; acq4/devices/Camera/tests/test_camera_partial_results.py:31-130, 175-188, 259-278 (most of the file); camera_fakes.py `SyntheticDaq`/`pulseTrace`
- **Scope:** in-diff
- **Problem:** The intent says "frames count as settled only once the DAQ exposure data explaining their timing has settled". The only thing this protects is the value of `frameTimes()` / `asMetaArray()`'s Time axis on a *partial* result. The Frame objects and their pixel data are final the moment they arrive, and the final result holds the very same Frame objects (`_isPrefixOf` checks identity). No code in the tree reads frame times from a partial: the camera dock shows only the newest frame's pixels, and no analysis module implements `newPartialFrame`. The contract still costs a lot:
  - A second, incremental implementation of the exposure-edge rule (`_ExposureEdges`, about 40 lines). Its docstring says it mirrors `frameTimes()`, and the two copies already disagree: `frameTimes()` finds off-edges with `exd < 0.5` (line ~1048, which matches every non-rising sample), while `_ExposureEdges` uses `exd < -0.5`. The two rules have to be kept in step by hand, and they have already drifted.
  - `_preciseTimingApplies` restates by hand the condition under which `frameTimes()` goes precise, which is a second copy of the same kind.
  - `_settledFrameCount` and the per-task `_exposureEdges` state tie camera settlement to the DAQ channel's row index and settlement count.
  - A `frames` SettleSpec that depends on the exposure channel's spec. If that channel has no spec, for example when the NiDAQ task reports only `''` because the interval is too long, the spec is `math.inf` and the camera shows no live frames at all.
  - Roughly half of `test_camera_partial_results.py`, plus the synthetic pulse-trace fakes.

  The holdback also hurts the one real consumer. In triggered or `triggerProtocol` mode, the common mode for imaging protocols, the live image trails by the exposure channel's settle delay plus a full exposure pulse. It disappears entirely whenever the exposure channel doesn't update. Frames that have no matching pulse (more frames than pulses) never show up live at all. The guarantee serves only a hypothetical future consumer that wants precise times mid-run. That consumer could just as well check `isComplete()` or `info()['preciseTiming']`.
- **Importance:** 4 — about 80 production lines plus a duplicated rule that has already drifted plus most of the camera tests, all to guarantee something no consumer reads, at the cost of a worse live image in the main imaging mode.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Weaken the camera contract to "settled frames are the final Frame objects; precise frame times are available only once `isComplete()`". Every arrived frame counts as settled. For partials, `frameTimes()` returns camera timestamps with `precise=False`, and `info()['preciseTiming']` already reports that. Delete `_ExposureEdges`, `_settledFrameCount`, `_preciseTimingApplies`, `_exposureEdges` and the exposure branch of `settleSpecs` (`frames` becomes `SettleSpec(0.0, "camera timestamps")`, or `inf` for a fixed count), along with their tests. Update the intent's Camera bullet to match.
  - **F1.2** If precise partial times are wanted, compute them on demand in the consumer: run `frameTimes()` on the settled DAQ prefix when a consumer asks. Don't keep a parallel incremental edge detector. Either way, fix the `exd < 0.5` off-edge rule in `frameTimes()` so a single rule exists.

### F2. "The partial result is the final result" (same object, filled in place) brings in locking, skip-on-busy and prefix checks that buy nothing for cameras

- **Where:** acq4/devices/Camera/Camera.py:629-632, 764-791, 793-816, 913-961 (`complete=` flag, `_clearCaches`, `_updatePartial`, `_isPrefixOf`, `_finish`), 979-984, 1008-1012 (lock restructure); acq4/devices/Camera/taskGUI.py:120 (`id(result)` key); test_camera_partial_results.py:280-319
- **Scope:** in-diff (the contract itself is cross-device: Device.py, Manager.py, TaskRunner)
- **Problem:** For DAQ devices, in-place filling of one `TaskResultArray` avoids copying large sample buffers. For the camera there is nothing to save. A partial is a list of references to Frame objects, and the code already copies that list twice per partial (`peekAtResult()` returns `self._frames[:]`, then `arrived[:n]`), while the DAQ part is the shared DAQ result object anyway. Yet keeping a single mutable `CameraTaskResult` drives most of the new code in this file:
  - `_resultComplete`, plus a non-blocking `_partialLock` with a double check, in both `getResult` and `partialResult`.
  - `_updatePartial`, which silently skips an update when any reader holds `result.lock` (`tryLock`). The `frameTimes()` / `asArray()` lock was restructured to support this.
  - Cache invalidation (`_clearCaches`) on every frame growth, plus `_finish`.
  - `_isPrefixOf` and a fallback that, when final frames don't extend the partial, logs a warning and returns a *different* object. That fallback contradicts both halves of the stated intent: the result is supposed to be the same object, and failures are supposed to "log and raise instead of returning a different object". It is also defensive code for a state that can't occur, because the future hands back slices of one append-only list (see F3).

  The contract's own premise fails in its main consumer. `Task.addPartialResultHandler` lets a handler read the live object "only until fn returns". But TaskRunner forwards the result over a queued signal (`TaskRunner.py:197, 1276-1278`), so the camera dock reads it on the GUI thread after the handler has returned, while the reader thread is still mutating it. Identity is used only for the dock's dedupe key `(id(result), settled)`, and the count alone would do that job.
- **Importance:** 3 — about 60 lines of concurrency and lifecycle code in the camera result exist only to keep object identity that no camera consumer needs, and the main consumer doesn't follow the contract that justifies it.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** For cameras, publish an immutable snapshot per partial: `CameraTaskResult(self, frames[:n], daqResult, complete=False)` (cheap: a list of references). Build `getResult()` fresh as before. Delete `_resultComplete`, `_partialLock`, `_updatePartial`, `_isPrefixOf`, `_finish`, `_clearCaches` and the `tryLock` path, and key the dock on the settled count. Relax the intent and `DeviceTask.partialResult()` docstring to say that DAQ-backed results are the final object and other devices may publish snapshots.
  - **F2.2** Keep identity but drop the parts that only guard impossible or unused states: remove the `_isPrefixOf` fallback (or make it raise, as the intent says), and drop skip-on-busy, because nobody takes `result.lock` on a partial.

### F3. If the same-object contract stays, the "new object with a warning" fallback should go or raise

- **Where:** acq4/devices/Camera/Camera.py:774-785, 949-952; test_camera_partial_results.py:310-319
- **Scope:** in-diff
- **Problem:** `FrameAcquisitionFuture.peekAtResult()` returns slices of an append-only `self._frames`, and `wait()` returns that same list. The fixed-count future produces no partial frames at all. So the settled frames are always an identity prefix of the final frames, and the fallback guards a state that can't occur. If it ever did occur, it would quietly hand consumers a different object after they had been told to hold the partial one. That breaks the intent's "Loud failures" rule and the AGENTS.md rule against turning a failure into a plausible-looking default. It also carries a dedicated test.
- **Importance:** 2 — small, but it contradicts the stated contract and is dead in practice.
- **Action:** fix
- **Solutions:**
  - **F3.1** Remove `_isPrefixOf`, the fallback branch and its test, and always `_finish()` the existing object. This goes away anyway under F2.1.
  - **F3.2** Or raise as the intent describes, instead of warning and substituting.

### F4. `validFrames` in camera metadata always equals the number of stored frames

- **Where:** acq4/devices/Camera/Camera.py:967-977 (written to disk through `asMetaArray()` → `storeResult`)
- **Scope:** in-diff
- **Problem:** The intent makes `validSamples` permanent metadata so that a future early stop can record a truncated record. The camera's `validFrames` is `len(frames)` of the same result, and the stored array's Time axis already has that length. It can never carry information the file lacks, yet it becomes another key in every stored camera `.ma` file and another assertion in the legacy-equivalence tests (`test_camera_partial_results.py:197, 204, 249, 334`).
- **Importance:** 2 — permanent file-format addition that carries no information.
- **Action:** ask_human
- **Solutions:**
  - **F4.1** Drop `validFrames` from `info()` and from the intent's "Every result records" bullet. Consumers use `len(frames())` or `settlement()['frames']`.
  - **F4.2** Keep it only if an early-stop design will need it to differ from the frame count, and say so in the docstring.
