Premises review of acq4/devices/Camera/Camera.py (175c16bf..8fe76c61), lens: premises.

### F1. "The partial result is the final result (same object)" forces a lock protocol, an identity check and a fallback that gives the guarantee up

- **Where:** Camera.py getResult (~765-785), partialResult (~793-815), CameraTaskResult._updatePartial/_isPrefixOf/_finish (~935-965)
- **Scope:** in-diff
- **Problem:** Who relies on it: partial consumers (docks, handlers) that hold the object and expect it to become the final result. The premise costs this file a second mutex (`_partialLock`) with a non-blocking acquire, a `tryLock` in `_updatePartial` that silently skips an update, `_resultComplete` checked in three places, `_clearCaches`, `_isPrefixOf` (an identity comparison, `a is b`, over every frame), and a "returning a new object" branch. That branch means the guarantee is already not absolute: if final frames do not extend the partial ones, the consumer gets a different object, and the warning is the only signal. A weaker contract is a snapshot with a monotonic `settlement()` counter, and the final result is then built fresh from `getResult()`. That would remove `_isPrefixOf`, the fallback branch and `_finish`'s in-place mutation, and `CameraTaskResult` would be immutable again. What the identity buys is that a consumer's reference stays valid and in-place filling is cheap. For cameras, frames are references to `Frame` objects, so a snapshot is already cheap (a list copy). The camera path pays for the premise and gets little from it.
- **Importance:** 4 — the largest source of new concurrency state in this file, for a benefit (object identity) that only pays off for large numeric arrays, not frame lists.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Let `CameraTask` publish a fresh snapshot `CameraTaskResult` per partial and build the final one at `getResult()`; drop `_isPrefixOf`, `_finish` and the fallback. Relax the shared "same object" contract for the camera component only.
  - **F1.2** Keep the premise but state in the docstring that the new-object fallback exists and how consumers detect it, so the loud-failure claim is honest.

### F2. Frame settlement is tied to the whole exposure-pulse edge detection, which duplicates `frameTimes()` logic and has already diverged

- **Where:** `_ExposureEdges` (~865-905), `_settledFrameCount`, `_preciseTimingApplies`, vs `_computeFrameTimes` (~1013-1085)
- **Scope:** in-diff
- **Problem:** The premise is that a frame is settled only when the exposure data explaining its time has settled, and that settled times are bit-identical to the final ones. Meeting it needed a second implementation of the edge rule, `_preciseTimingApplies` (a second copy of the trigger-mode condition in `_computeFrameTimes`), and a settle delay taken from the exposure channel. The docstring says it "uses `frameTimes()`' edge rule", but the off-edge rule differs: the final code uses `exd < 0.5` (which also matches flat samples), and the incremental code uses `exd < -0.5`. This is harmless today because off times only feed `txLen`/`expLen`, which are unused for the frame times. The two implementations can drift, and nothing tests that they agree. The settle condition is also stricter than needed: frame i needs only on-edge i, but `completePulses()` waits for the matching off-edge, which adds one exposure of lag. The "bit for bit" premise for frame times is therefore only as good as this duplicate stays in sync.
- **Importance:** 3 — drift risk and avoidable lag, bounded blast radius (triggered cameras only).
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` use `_ExposureEdges` for on-edges (a single edge detector), and add a test that checks incremental and whole-record on-times for the same record.
  - **F2.2** Settle frame i on on-edge i (not the completed pulse) if the off-edge is not needed, and say in the docstring that the off rule is intentionally not shared.

### F3. The "update only what is not settled; final equals the last partial" premise leaves `info()` and `frameTimes()` recomputing from scratch on every change

- **Where:** `CameraTaskResult._updatePartial`, `_clearCaches`, `frameTimes()`/`asArray()`/`asMetaArray()`
- **Scope:** in-diff
- **Problem:** The task description says settled data is computed incrementally. For frames that is only true of the edge scan. Each new settled frame clears `_arr`, `_marr` and `_frameTimes`, so the next consumer that asks for `asArray()` re-concatenates every settled frame (O(frames) per partial, O(n^2) over a 10 s run at a 50 ms update interval with large frames). The camera dock only needs the newest frame, so the cost falls on any consumer calling `asArray()`/`asMetaArray()` during a run. The premise (settled = final, never rewritten) makes incremental append possible, but it is not used.
- **Importance:** 2 — a cost only if consumers pull full arrays mid-run; the dock does not.
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Document that mid-run `asArray()` is O(settled frames) and that consumers should use `frames()[-1]`.
  - **F3.2** Extend the cached array incrementally in `_updatePartial` (frames are append-only).

### F4. "Cameras that arrive early are held back" requires `peekAtResult()`, a contract only some futures provide

- **Where:** `partialResult` (~808-812), `getattr(self._future, "peekAtResult", None)`; `settleSpecs` fixed-frame-count branch
- **Scope:** in-diff
- **Problem:** The partial path depends on the acquisition future exposing `peekAtResult()`. Futures without it (fixed count) get an empty list, and `getattr` is used instead of a declared interface. `settleSpecs` separately encodes the same fact as `SettleSpec(inf, ...)`, so the same knowledge is held in two places (the `getattr` check and the `fixedFrameCount` check). If another camera's future lacks the method but has no fixed count, frames silently never settle during the run and the dock reports nothing, with no entry in `partialResultErrors`.
- **Importance:** 3 — silent degradation across camera backends, which conflicts with the "loud failures" premise.
- **Action:** fix
- **Solutions:**
  - **F4.1** Make `peekAtResult` part of the future's interface (default returns `[]` on the base class), and derive the `'frames'` SettleSpec from it, with one source of truth.
  - **F4.2** When `peek is None` and no fixed count, log once and report it in `partialResultErrors`.

### F5. Partials only exist when buffered DAQ channels exist, so the camera's partial path is gated by a DAQ premise it does not otherwise need

- **Where:** `CameraTask.partialResult` docstring; `_preciseTimingApplies`; the stated "partials are driven by DAQ chunks" limit
- **Scope:** outside-diff
- **Problem:** Most camera recordings use camera timestamps (`SettleSpec(0.0, "camera timestamps")`), which needs no DAQ data at all. Yet a camera task with no buffered DAQ channels gets no partials, because delivery rides on the DAQ reader thread. The user-visible promise ("camera dock shows the newest settled frame") is therefore conditional on an unrelated DAQ setup. Driving camera partials from frame arrival (a signal the future already has) would remove the dependency, but it is out of the stated scope, which says early stop is out of scope and tasks with no buffered DAQ channels get no updates.
- **Importance:** 2 — a known, documented limit; recorded so the cost of the premise is visible.
- **Action:** log_friction
- **Solutions:**
  - **F5.1** Record in the architecture-friction log that partial delivery is bound to the DAQ reader, and note camera-only tasks as the first case to unbind.
