# Correctness review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

Scope: `acq4/devices/Camera/Camera.py` only. I read the surrounding Camera, DAQGeneric `ResultAccumulator`, `partial_results.py`, the `Manager.emitPartialResults` caller, the camera task GUI handler, the camera fakes and the camera tests. I could not run the tests: the `acq4-torch` interpreter fails at pytest-qt start-up (`PyQt5` has no `QtCore`), so everything below comes from reading and tracing.

Traced and found correct:

- `_ExposureEdges` against the legacy `frameTimes()` on-edge rule. This covers the first-call `startsHigh` case, the chunk-straddling diff via `_last`, index bases, and `bisect_left(onEdges, lastOff)` as the count of on-edges followed by an off-edge. A settled frame `i < n <= completePulses` always has `onTimes[i]` known, so its final time is `onTimes[i]`. The extrapolated-time branch only touches frames beyond the detected pulses, and those never settle early.
- Cache handling in `_updatePartial`. It does not clear caches when only the in-place DAQ array changed. That is safe, because the times of settled frames depend only on settled samples, and unsettled samples are zeros (`np.zeros` in `_allocate`) so they add no spurious earlier on-edges.
- `getResult()` ordering (`resultObj` is set before `_resultComplete`). `_isPrefixOf` guarantees the `_setSettled` count never decreases. Lock use: `_partialLock` is never held while waiting on the camera, `getResult` takes it only after `_future.wait`, and the reader uses non-blocking acquire plus `tryLock`. I found no lock-order inversion.
- Performance: per partial it costs an O(n frames) list copy and an incremental edge scan. That is negligible at realistic rates (hundreds to thousands of frames at 20 Hz). The camera dock paints only `frames()[-1]` during the run, so `asArray()` is not re-concatenated per partial.
- The `asArray` change that moves `return` inside the lock, and `frameTimes()` now taking the recursive lock, are both fine.

No bug that changes final data or deadlocks was found. The remaining findings are minor.

### F1. `_ExposureEdges` docstring misstates the rule it claims to share with `frameTimes()`

- **Where:** acq4/devices/Camera/Camera.py:866-871 (docstring), compare `_computeFrameTimes` `inds = np.argwhere(exd < 0.5)`
- **Scope:** in-diff
- **Problem:** The docstring says it uses "`CameraTaskResult.frameTimes()`' edge rule", including an off-edge being a drop "by more than 0.5". `frameTimes()` actually builds `offTimes` from `exd < 0.5`, which is nearly every non-rising sample. The two rules differ. The difference is harmless today, because `offTimes` only feeds `txLen`/`expLen`, which are computed and never used, so `_ExposureEdges` uses a stricter off-edge purely as a conservative gate. A future reader who trusts the comment, or who starts using `offTimes` in `frameTimes()`, would assume the two agree. The tests' `completePulses()` helper also encodes `< -0.5`, so no test would notice a divergence.
- **Importance:** 2 — a comment claiming equivalence that is not true; no behavioural effect now.
- **Action:** fix
- **Solutions:**
  - **F1.1** Reword the docstring: on-edges follow `frameTimes()`' rule exactly; the off-edge test is deliberately stricter and is only a gate for "pulse is complete".

### F2. Camera settle spec understates how far frames lag in triggered mode

- **Where:** acq4/devices/Camera/Camera.py:817-826 (`settleSpecs`), 841-851 (`_settledFrameCount`)
- **Scope:** in-diff
- **Problem:** `specs["frames"]` copies the exposure channel's delay ("waits for the exposure channel"). In precise mode a frame is actually held until its pulse's falling edge has settled and the frame has arrived from the camera, so the real lag is exposure delay + exposure length + readout/arrival latency. At a 10 Hz trigger with a 50 ms update interval, the TaskRunner "expected lag" report would say a few tens of ms when frames show up about a frame period late. This is informational only and no data is wrong, but it is the number users read to decide whether partial frames are worth it.
- **Importance:** 2 — misleading diagnostic, not a data bug.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Say in the `reason` string that frames also wait for a complete exposure pulse and for the frame to arrive, so the lag is at least one frame period.
  - **F2.2** Leave it, and document that the delay is a lower bound.

### F3. Camera falls back to a different result object with only a warning, unlike the DAQ side's "loud failure"

- **Where:** acq4/devices/Camera/Camera.py:774-785 (`getResult`)
- **Scope:** in-diff
- **Problem:** The stated intent says that when settled values disagree with the final data, `getResult()` logs and raises instead of returning a different object. For cameras, if the final frame list does not extend the published prefix, it logs a warning and returns a new `CameraTaskResult`. Docks that already hold the partial object and showed its frames keep a result that no longer matches what is stored, with no error and nothing in `partialResultErrors`. Only frame identity is checked, never frame values. I found no ordinary path that triggers this: the future's frame list is append-only, and `_resolveOnStop` appends in order. So it is a defensive branch only, but it contradicts the stated contract, and the test (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`) pins the soft behaviour.
- **Importance:** 2 — contract mismatch on an effectively unreachable path.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Raise (and `logger.error`) like `ResultAccumulator._fail`, and change the test to expect it.
  - **F3.2** Keep the fallback, but also append a message to the task's `partialResultErrors` so the "!" indicator reports it.

### F4. A zero-frame camera result has no `validFrames`

- **Where:** acq4/devices/Camera/Camera.py:964-975 (`info`)
- **Scope:** in-diff
- **Problem:** The intent says every result records `validSamples` (cameras: `validFrames`). `info()` returns `{}` when there are no frames, so a final result with zero frames does not carry it. Nothing is written to disk in that case, because `asMetaArray()` is None and `storeResult` skips None, so in practice nothing is lost. A programmatic consumer reading `info()` would see a different shape (`{}` versus a dict with `validFrames`) for the empty case.
- **Importance:** 1 — inconsistency with the stated contract; no effect on stored data.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Return `{"validFrames": 0}` for the empty case, if the legacy `{}` is not relied on.

### F5. Nothing exercises a real concurrent reader against GUI-thread accessors

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py (`test_reader_does_not_wait_for_a_busy_result`)
- **Scope:** in-diff
- **Problem:** The tests are thorough against the frozen legacy oracle and across chunk schedules. Interleaving is covered only by holding `res.lock` from a helper thread. Nothing runs `partialResult()` repeatedly on one thread while another calls `frameTimes()`, `asMetaArray()` and `info()` on the partial. That is the combination the in-place DAQ buffer and the `tryLock` skip rely on. The invariants look right when traced, but a regression in cache clearing or lock use would not be caught.
- **Importance:** 2 — a reasoned-correct design with no stress test.
- **Action:** log_friction
- **Solutions:**
  - **F5.1** Add a short threaded test: a writer thread advances `SyntheticDaq` and frames, a reader thread calls `frameTimes()`/`asMetaArray()`, and the test asserts that every observed `frameTimes()` result is a prefix of the final one.
