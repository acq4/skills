# Review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6), premises lens

Scope: the one file in scope. Supporting code read for context: taskGUI.py (camera dock), partial_results.py, resultAccumulator.py. Nothing was edited in the worktree.

### F1. "A frame is settled only once its time is final" buys little, because the only live consumer ignores frame times

- **Where:** acq4/devices/Camera/Camera.py:793-850 (`partialResult`, `settleSpecs`, `_preciseTimingApplies`, `_settledFrameCount`), :865-905 (`_ExposureEdges`); consumer acq4/devices/Camera/taskGUI.py `_showLiveImage` / `handleResult`
- **Scope:** in-diff
- **Problem:** The premise is that frames reach a partial result only after the DAQ exposure data that fixes their timestamps has settled. It costs about 80 lines: an incremental edge detector (`_ExposureEdges`), a duplicate of frameTimes()' precise-timing condition, hold-back logic, and a `frames` SettleSpec tied to the exposure channel's delay. The one live consumer, the camera dock, shows `frames[-1].data()` and never calls `frameTimes()` until `handleResult`. A frame's pixels are final the moment it arrives; only its time is provisional. The hold-back therefore delays the live image by the exposure channel's settle delay plus the exposure pulse. The `!` report in TaskRunner also quotes that lag for triggered cameras. The weaker version has frames settle on arrival (delay 0) and documents `frameTimes()` / `asMetaArray()` as provisional until `isComplete()`. A separate 'frameTimes' component would let a consumer that wants exact times wait for them. The contract is worth keeping only if some consumer needs exact times mid-run. I found none in the repo (the Imaging analysis module takes its frame times from `scanParams`, not from the camera result).
- **Importance:** 4 — the largest single block of new camera-specific complexity serves a guarantee no current consumer uses, and it lengthens live-display lag.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Settle frames on arrival; document times as provisional until complete. Delete `_ExposureEdges`, `_settledFrameCount` and the precise-timing branch of `settleSpecs`.
  - **F1.2** Keep the exact-times guarantee, but as a separate 'frameTimes' settlement component so the pixel stream is not held back.

### F2. Even if the guarantee stays, the hold-back requires a *complete* pulse, which the times do not need

- **Where:** Camera.py:898-905 (`completePulses`, `_lastOff`, `bisect`), :886-897 (`update`)
- **Scope:** in-diff
- **Problem:** In `frameTimes()` the time of frame i is `onTimes[i]` as soon as pulse i has a rising edge in the settled prefix. The off-edge (`offTimes`) feeds only `txLen` and `expLen`, which are computed and never used to set times. Requiring a following off-edge therefore holds each frame back by one extra exposure length. It also adds state (`_lastOff`, `bisect`) and the special `startsHigh` handling around it. The `_ExposureEdges` docstring claims the off-edge follows frameTimes()' rule ("less by more than 0.5"). frameTimes() actually uses `exd < 0.5`, which matches every non-rising sample, so the stated "same rule" is not accurate and the two can drift apart.
- **Importance:** 2 — an easy simplification once F1 is decided; moot if F1.1 is taken.
- **Action:** fix
- **Solutions:**
  - **F2.1** Count settled frames as the number of on-edges in the settled prefix. Drop `_lastOff` and `bisect`, and fix the docstring.

### F3. "The partial result is the final result object" forces a lock and state machine in the camera result, and the code already breaks the contract

- **Where:** Camera.py:629-632, :765-790 (`getResult`), :793-818 (`partialResult`), :922-960 (`_updatePartial`, `_isPrefixOf`, `_finish`, `_clearCaches`); contrast the DAQ side, which raises (`ResultAccumulator.getResult`)
- **Scope:** in-diff
- **Problem:** For DAQ arrays, same-object identity is cheap and meaningful: the numbers are written in place and are bit-identical. For the camera the result holds references to immutable `Frame` objects, so identity protects no data. Keeping the same object costs `_resultComplete`, `_partialLock` with non-blocking acquire, `tryLock` in `_updatePartial`, `_finish`, `_isPrefixOf` and a cache-invalidation path. Cache invalidation means every reader of a live result can see `asArray()` / `frameTimes()` change underneath it. Several silent paths follow from the constraint. `_updatePartial` skips the update when a reader holds the lock. `partialResult` returns the stale object when the lock is contended. `getResult` logs a warning and returns a *new* object when the frames are not a prefix. That last path breaks the very contract the machinery exists for, and it contradicts the stated "loud failure" rule applied to DAQ results. The only identity use I found is the camera dock's `id(result)` repaint dedupe key. The weaker version has `partialResult()` return a small snapshot (copy of the settled frames plus the current partial `daqResult`). `getResult()` would then be exactly the old code, and the snapshot would just not be the final object.
- **Importance:** 3 — complexity and silent-drop paths well beyond what the identity buys here; a contract inconsistent between camera and DAQ.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Return a snapshot object from `partialResult()` and restore `getResult()` to its previous form. Drop `_resultComplete`, `_partialLock`, `_finish`, `_isPrefixOf` and the `tryLock` skip.
  - **F3.2** If identity is kept, make the not-a-prefix case raise like the DAQ side instead of silently substituting an object.

### F4. Camera partials are tied to DAQ chunks and advertise lags that are not true

- **Where:** Camera.py:793-796, :821-829 (`settleSpecs`)
- **Scope:** in-diff
- **Problem:** The premise "partials are driven by DAQ reader chunks" means a camera task with no buffered DAQ channels gets no partials, and fixed-count acquisitions get none until the end. That is disclosed. The consequence is that `partialResult()` must run on the reader thread and never wait on the camera, hence the non-blocking lock and the `peekAtResult()` list copy every chunk (O(frames) per update). The SettleSpecs also under-report: the non-precise case declares delay 0.0 ("camera timestamps"), yet frames appear only at the next DAQ chunk. The precise case declares just the exposure channel's delay, ignoring pulse length and frame transfer. The TaskRunner `!` popover quotes these as "expected lag", so it will mislead.
- **Importance:** 2 — a small honesty and cost issue; the real fix is deciding whether camera-only tasks should publish at all.
- **Action:** log_friction
- **Solutions:**
  - **F4.1** Drive camera partials from the frame stream, so camera-only tasks update.
  - **F4.2** Keep the DAQ-driven design but document the extra lag in the spec reason strings.
