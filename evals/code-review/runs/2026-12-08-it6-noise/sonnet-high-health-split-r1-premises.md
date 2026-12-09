# Premises review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

### F1. "Settled means final" is applied to derived frame times, which needs a second implementation of exposure-edge detection

- **Where:** acq4/devices/Camera/Camera.py:818-862 (settleSpecs, _preciseTimingApplies, _settledFrameCount), 865-905 (_ExposureEdges), 1027-1050 (frameTimes edge logic it must match)
- **Scope:** in-diff
- **Problem:** The premise "a settled value is final" is stretched from stored data (frames, which are immutable once they arrive) to a derived quantity, `frameTimes()`. In triggered modes with an exposure channel, `frameTimes()` replaces camera timestamps with exposure-pulse on-edges. To keep that output stable for settled frames, the change holds frames back until the exposure data covers them. The cost is a new stateful incremental scanner (`_ExposureEdges`), a predicate (`_preciseTimingApplies`) that duplicates the branch condition inside `frameTimes()`, and a settle delay for 'frames' that depends on the exposure channel's downsampling. None of it shares code with `frameTimes()`, so the two edge-detection implementations, plus the trigger-mode and `startsHigh` conditions, must be kept in agreement by hand. Anyone changing the pulse rule in `frameTimes()` must also change `_ExposureEdges`, and nothing enforces that. Consumers that gain from the premise are the camera dock (tick marks and x-values from `frameTimes()`) and any analysis module that calls `asMetaArray()` on a partial. The newest-frame display does not need it. A weaker version would be: frames settle on arrival (delay 0), and `frameTimes()` is documented as provisional until `isComplete()`. A middle version would add a separate 'frameTimes' settlement component, so frames show up immediately and only the times wait.
- **Importance:** 3 — the premise is defensible, but it forces about 60 lines of parallel logic. The two copies can drift apart unnoticed.
- **Action:** log_friction
- **Solutions:**
  - **F1.1** Make `_computeFrameTimes` take its on-edges from `_ExposureEdges` run over the whole array, so one implementation serves both the partial and final paths.
  - **F1.2** Drop the premise for frames: settle at arrival with delay 0, and flag `frameTimes()` as provisional until complete.
  - **F1.3** Keep frames immediate and add a separate 'frameTimes' settlement component that carries the exposure delay.

### F2. getResult() fallback returns a different object, contradicting the stated "loud failure" contract and the "partial is the final result" premise

- **Where:** acq4/devices/Camera/Camera.py:773-782, 949-952 (_isPrefixOf)
- **Scope:** in-diff
- **Problem:** The stated intent says that when the final data disagrees with what was published, `getResult()` logs and raises rather than returning a different object. The camera path does the opposite. If the final frames do not extend the partial's frames, it logs a warning and builds a new `CameraTaskResult`. Any consumer holding the partial object then keeps a result that never completes and silently disagrees with the stored one. The fallback also looks unreachable by construction. `peekAtResult()` returns a copy of the monitor's append-only list, and `wait()` returns that same list, so the partial frames are always a prefix of the final frames. The branch therefore adds an O(n) identity scan on every `getResult()` and a code path that is untested and inconsistent with the other devices' contract. A weaker, simpler premise is to trust the append-only invariant. A consistent one is to raise as the DAQ accumulator does.
- **Importance:** 3 — it is a contract inconsistency on a guard that should not fire. If it does fire, it fires in the way the design says it must not.
- **Action:** fix
- **Solutions:**
  - **F2.1** Raise on a non-prefix, matching the DAQ "loud failure" behaviour, and remove the new-object branch.
  - **F2.2** Delete `_isPrefixOf` and the fallback, relying on the append-only frame list and documenting that invariant in one line.

### F3. "Never block the DAQ reader" is enforced with three overlapping synchronization mechanisms and silently skipped updates

- **Where:** acq4/devices/Camera/Camera.py:628-631, 764-790 (_resultComplete, _partialLock), 793-815 (non-blocking acquire), 933-947 (_updatePartial tryLock)
- **Scope:** in-diff
- **Problem:** The premise that `partialResult()` must never wait on the camera or on a consumer is implemented with a `_resultComplete` flag, a `_partialLock` that is taken non-blocking, and `CameraTaskResult.lock` taken with `tryLock`. A held lock makes the update a silent no-op. A consumer calling `asMetaArray()` or `frameTimes()` on the result holds `result.lock` for the whole O(frames) concatenation, so on a long run with a busy dock the settled count can lag behind what has settled. This sits uneasily with the intent that every partial reaches every dock. The settlement count stays truthful, so nothing is wrong, but the freshness cost is invisible. The three guards also need to be reasoned about together (a first-partial skip, `_resultComplete` set under `_partialLock`, `getResult` taking the same lock blocking). The intent says `stop()` joins the reader before `getResult()` runs. If that holds for camera tasks, `partialResult()` and `getResult()` never overlap and the `_partialLock` and `_resultComplete` machinery protects nothing. That needs to be confirmed. If it does not hold, the reason should be written down, since it is a hazard a reader cannot see.
- **Importance:** 3 — extra locking complexity is justified by a premise that may not apply to the code path, and the stale-skip behaviour is undocumented.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** If the reader is always joined before `getResult()`, drop `_partialLock` and `_resultComplete` and keep only the `tryLock` on the result.
  - **F3.2** Have consumers copy the frame list under the lock and compute outside it, so the reader's `tryLock` rarely fails.
  - **F3.3** Add a one-line comment saying a skipped update is caught by the next partial, and test that a held lock does not lose frames.

### F4. _ExposureEdges docstring claims to follow frameTimes()' edge rule, but the rules differ

- **Where:** acq4/devices/Camera/Camera.py:868-870 vs 1048
- **Scope:** in-diff
- **Problem:** The docstring says the off-edge is "less by more than 0.5", the same as `CameraTaskResult.frameTimes()`. `frameTimes()` actually uses `exd < 0.5`, which counts every non-rising sample as an off time. Only on-edges feed frame times (the off-time means are not used after they are computed), so behaviour matches, but the stated contract is false. A later reader who trusts it may "align" one copy with the other and change the settle rule. This is the same hazard as F1, appearing as a false comment.
- **Importance:** 2 — a small, easy fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Reword the docstring to say only the on-edge rule is shared with `frameTimes()`. State that the off-edge here means a real falling edge, as needed to know that a pulse has completed.

### F5. 'validFrames' metadata duplicates len(frames())

- **Where:** acq4/devices/Camera/Camera.py:966-977
- **Scope:** in-diff
- **Problem:** The premise that every result records a valid-count lets `info()` carry 'validFrames', which always equals `len(frames())`. Unlike DAQ `validSamples`, nothing here can make the two differ, because frames are append-only and the camera does not preallocate. It is permanent metadata, and it will be written into stored info and so has to be maintained for symmetry with the DAQ.
- **Importance:** 1 — harmless, but it is a promise made for uniformity, not for need.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Leave it, since it keeps the schema uniform with the DAQ results.
