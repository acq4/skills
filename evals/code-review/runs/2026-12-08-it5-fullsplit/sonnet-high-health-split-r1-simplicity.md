# Simplicity review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

Lens: simplicity. Assumed to work; looked for machinery the problem does not need and state that could be derived.

### F1. A second, hand-rolled incremental copy of the exposure edge rule, which already differs from the original

- **Where:** acq4/devices/Camera/Camera.py:865–906 (`_ExposureEdges`), :845–850 (`_settledFrameCount`), compared with :1030–1042 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** The exposure pulse rule now lives in two places: `_computeFrameTimes` (full-array, unchanged) and `_ExposureEdges` (stateful, incremental: `_scanned`, `_last`, `_onEdges`, `_lastOff`, plus a first-chunk special case and a carried-over sample at each chunk boundary). The docstring says it "uses frameTimes()' edge rule" with off-edge `< -0.5`, but `_computeFrameTimes` still finds off times with `exd < 0.5` (every non-rising sample). They already disagree, so the partial path and the final path can decide differently whether a frame is "settled"; the next edit to either one will widen the gap. The only job of `_ExposureEdges` is to produce one number per partial, "how many pulses are complete in the settled prefix". That is a pure function of the settled prefix of the exposure row, and the settled prefix is already in a buffer the code can read.
- **Importance:** 3. It is the largest piece of added state and the one most likely to drift from the code it mirrors.
- **Action:** fix
- **Solutions:**
  - **F1.1** Extract the edge detection into one module-level function (for example `exposureEdges(ex, startsHigh) -> (onIdx, offIdx)`) that `_computeFrameTimes` and `_settledFrameCount` both call. For the partial path, call it on `data[row, :nSettled]` each partial. That is a single vectorised pass over int32 samples; a 10 s run at 50 ms updates gives 200 passes, so cost is not a reason to keep the incremental class. This removes `_ExposureEdges`, the `_exposureEdges` field on the task, and the chunk-boundary logic.
  - **F1.2** If the incremental version must stay, make `_computeFrameTimes` use it (or the same rule constant) so there is one definition, and fix the docstring to say what the final path actually does.

### F2. Fallback path in getResult() for a partial result that is not a prefix of the final frames

- **Where:** acq4/devices/Camera/Camera.py:777–786 (`getResult`), :928–931 (`_isPrefixOf`)
- **Scope:** in-diff
- **Problem:** `getResult()` checks that the published frames are a prefix of the final frames and, if not, logs a warning, discards the partial object and builds a new `CameraTaskResult`. By construction the check cannot fail: partial frames are `arrived[:n]` taken from the future's append-only `_frames` list, and the final frames are that same list. The fallback needs a separate branch, a method that walks every frame by identity, and a warning path that no test or real run reaches. It also contradicts the stated design that the partial *is* the final result: if it ever fired, dock consumers would be holding an object that is never completed. A check that can't happen but has a quiet recovery is the worst combination; if it matters it should raise, and if it doesn't it should go.
- **Importance:** 2. Small, but it is a whole branch that exists only to be defensive.
- **Action:** fix
- **Solutions:**
  - **F2.1** Delete `_isPrefixOf` and the fallback; always `_finish` an existing partial result, else construct a new one.
  - **F2.2** If the invariant is worth guarding, replace the fallback with a raise, matching the "loud failures" design in the intent.

### F3. `_resultComplete` is stored state that duplicates `resultObj.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804
- **Scope:** in-diff
- **Problem:** The task keeps its own `_resultComplete` boolean, set in the same breath as `result._finish()` (which calls `_setComplete()`). It is the same fact as `self.resultObj is not None and self.resultObj.isComplete()`. Two copies of one fact need to be kept in step; `partialResult()` also tests it twice (before and after taking `_partialLock`), which is the usual symptom of a flag that is guarding a race the lock could close by itself.
- **Importance:** 2. Easy to derive; low payoff.
- **Action:** fix
- **Solutions:**
  - **F3.1** Replace the field with a small property (`_isComplete`) built from `resultObj` and use it at the four read sites. Keep one post-lock check in `partialResult()`.

### F4. Two layers of "skip if busy" locking around one update

- **Where:** acq4/devices/Camera/Camera.py:631, 801–816 (`_partialLock` non-blocking acquire), :937–949 (`_updatePartial` with `self.lock.tryLock()`)
- **Scope:** in-diff
- **Problem:** `partialResult()` takes a task-level non-blocking `_partialLock`, then `_updatePartial()` takes the result's own recursive `lock` with `tryLock()` and silently returns if it cannot. Failure of the inner try-lock is invisible to the caller, so a skipped update returns the result as if it had been refreshed, and which of the two locks protects what (`_exposureEdges` and `resultObj` creation versus `_frames` and caches) has to be reasoned out per field. `getResult()` then takes `_partialLock` blocking and `result.lock` again inside `_finish`. That is two locks and three acquisition styles for one writer thread (the DAQ reader) plus one finisher.
- **Importance:** 2. Not wrong on inspection, but heavier than a single reader/finisher handoff needs.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Use one lock: `result.lock` already exists and is recursive. Create `resultObj` eagerly in `configure()`/`start()` (it needs only the task and an empty frame list), so `_partialLock` and the "create on first call" branch can go. The reader keeps `tryLock` as the single skip rule.

### F5. Probing the future with getattr() when the task already knows which kind it holds

- **Where:** acq4/devices/Camera/Camera.py:810–811 (`partialResult`), compared with :821 (`settleSpecs`)
- **Scope:** in-diff
- **Problem:** `partialResult()` does `getattr(self._future, "peekAtResult", None)` to detect the fixed-count acquisition (whose future has no such method), while `settleSpecs()` branches on `self.fixedFrameCount is not None` for the same case. One fact, tested two different ways, and the duck-typed one is what the test fake `FakeFixedFuture` is built around (a class whose only purpose is to lack a method).
- **Importance:** 1. Nit.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`, so both methods decide from the same property.

### F6. `frameTimes()` / `_computeFrameTimes()` split and re-indentation of the whole body

- **Where:** acq4/devices/Camera/Camera.py:1008–1035
- **Scope:** in-diff
- **Problem:** The body of `frameTimes()` was moved into a new `_computeFrameTimes()` only so the lock could wrap it, and the diff re-indents roughly 25 lines to do so. `_computeFrameTimes` has a single caller, and `self.lock` is already `Mutex(recursive=True)`, so the original method could have taken the lock at its top (`with self.lock:` around the body, or an early `with` plus the existing structure) with no helper. The split adds a name and a hop for the reader without adding a capability.
- **Importance:** 1.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Put `with self.lock:` at the top of `frameTimes()` and keep one method; or leave the original lock scope alone if cache races are judged acceptable on this path.
