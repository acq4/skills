# Correctness review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

What I traced and found sound: the settled-frame logic matches the final result. `_ExposureEdges` puts on-edges at the same indices as `frameTimes()`, including the `triggerProtocol` / `ex[0] > 0.5` case. `completePulses()` counts on-edges followed by an off-edge. `n <= completePulses <= len(onTimes)` means every published frame takes its time from a settled on-edge, and the final computation gives that frame the same time. This still holds when the unsettled zero tail creates a false edge at the boundary, because that edge comes after every settled on-edge. Non-precise mode is final as soon as a frame arrives, since its only dependency is `times[0]`. `peekAtResult()` copies an append-only list, so partial frames are always an identity prefix of the resolved frames. The locks do not invert: `emitPartialResults` runs after the chunk listeners, outside `ResultAccumulator._lock`. `_partialLock` is never held while blocking on the DAQ, and in `partialResult()` the `finally` only runs after a successful acquire.

### F1. Frames `SettleSpec` understates the lag in precise-timing mode

- **Where:** acq4/devices/Camera/Camera.py:819–831, 840–850
- **Scope:** in-diff
- **Problem:** `settleSpecs()` reports `delay = exposure.delay` for `'frames'`. `_settledFrameCount()` only settles a frame once its pulse has *ended* in the settled exposure data, and once the frame itself has arrived after readout. Measured from the frame's on-edge, the real lag is therefore at least exposure time + exposure-channel delay, plus any readout that lasts longer. TaskRunner's "won't update / expected lag" report will show a lag shorter than what users see, and the gap grows with long exposures (e.g. 500 ms exposures report about 0 s).
- **Importance:** 2 — the advisory number is wrong, but no data is affected.
- **Action:** fix
- **Solutions:**
  - **F1.1** Add the configured exposure time (from the camera params) to the delay, or change the reason text to say "plus one exposure + readout".

### F2. A prefix mismatch in `getResult()` returns a new object instead of failing loudly

- **Where:** acq4/devices/Camera/Camera.py:775–785
- **Scope:** in-diff
- **Problem:** The stated contract says that if settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object". `ResultAccumulator` does that for the DAQ channels. The camera path logs a warning and returns a new `CameraTaskResult`. Any consumer that kept the partial object (a dock, an analysis module or a programmatic handler) then holds an object whose `isComplete()` never becomes True and whose frames stop at the last partial, and nothing raises. In practice this is hard to reach, because the future's frame list is append-only. Still, the branch exists to handle a broken invariant, and it handles it differently from the rest of the PR.
- **Importance:** 2 — the path is unlikely, but it breaks the stated "same object, loud failure" guarantee.
- **Action:** fix
- **Solutions:**
  - **F2.1** Log an error and raise `RuntimeError`, as `ResultAccumulator._fail` does, instead of building a new object.
  - **F2.2** Alternatively, keep the fallback and also mark the abandoned partial complete with a failure flag, so holders find out.

### F3. `frameTimes()` / `asMetaArray()` on an early partial emits numpy RuntimeWarnings

- **Where:** acq4/devices/Camera/Camera.py:1039–1065 (unchanged code, now reached for partials); trigger at 832–850
- **Scope:** outside-diff
- **Problem:** In precise mode a partial can settle exactly one frame while only one on-edge has settled. `frameTimes()` then computes `expLen = (offTimes[1:1] - onTimes[1:...]).mean()`, which warns "Mean of empty slice" / invalid value. It also computes `framePeriod = (times[-1]-times[0])/(len(times)-1)`, which is 0/0 and warns "invalid value encountered" and gives nan, although the result is never used. Before this change this only happened for one-frame final results. Now any consumer that calls `frameTimes()` or `asMetaArray()` on the first partials hits it. The camera dock is not affected because it only uses `frames()`, but analysis modules and programmatic handlers are. The warnings come out on the DAQ reader or GUI thread, and test output stops being clean.
- **Importance:** 2 — the noise is real, but the values in the returned times are correct.
- **Action:** fix
- **Solutions:**
  - **F3.1** Compute `expLen` / `txLen` only when the slices are non-empty, and compute `framePeriod` from frame times only when `len(times) > 1`, or wrap these in `np.errstate`.

### F4. `_finish()` blocks without a timeout while holding `_partialLock`

- **Where:** acq4/devices/Camera/Camera.py:778–785, 955–962
- **Scope:** in-diff
- **Problem:** `getResult()` calls `result._finish()`, which takes `with self.lock` and waits with no timeout (pyqtgraph `Mutex.lock` retries forever). If another thread holds the partial result's lock for a long time, for example a consumer running `asMetaArray()` on a large partial, `getResult()` hangs. The stated contract, which the DAQ path implements, is that a holder who keeps the result too long makes `getResult()` log and raise.
- **Importance:** 1 — holders release the lock quickly in practice; this is an inconsistency, not an observed hang.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Use `self.lock.tryLock(timeout)` in `_finish` and raise if it fails, to match `_FINISH_LOCK_TIMEOUT`.
