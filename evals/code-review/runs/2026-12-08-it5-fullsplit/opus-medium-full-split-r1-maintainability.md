# Maintainability review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: maintainability. Assumes the code works and asks what the next reader, debugger or editor would get wrong.

### F1. When final frames don't extend the partial result, getResult() swaps in a new object with only a warning, though the PR says this case raises

- **Where:** acq4/devices/Camera/Camera.py:774–785 (`CameraTask.getResult`)
- **Scope:** in-diff
- **Problem:** The stated intent says that when settled values disagree with the final data, "`getResult()` logs and raises instead of returning a different object". The camera does the reverse: it logs `"Final frames do not extend the partial result; returning a new object"` and returns a fresh `CameraTaskResult`. Every consumer that kept the partial object (TaskRunner camera dock, analysis modules, programmatic handlers, which the PR says get "the object `getResult()` will return") keeps a result that never gets `isComplete()`, and nothing ties it to the replacement. Someone debugging a dock that stays stuck on partial frames finds only a warning-level log line, and a reader who trusts the PR's contract will assume this case can't happen at all. The device behaves differently from the DAQ tasks, and neither the code nor its docstring (`"the object partialResult() returned, if any"`) says so.
- **Importance:** 4: a silent fallback that breaks the documented contract (the partial result *is* the final result) and leaves consumers holding a stale object.
- **Action:** fix
- **Solutions:**
  - **F1.1** Log and raise, as the DAQ tasks do, so the camera follows the documented contract.
  - **F1.2** If replacing the object is deliberate for cameras, say so in the `getResult` docstring and the PR description, and mark the abandoned partial (e.g. flag it in its info) so holders can tell.

### F2. The `_ExposureEdges` docstring claims to use frameTimes()' edge rule, but its off-edge rule differs

- **Where:** acq4/devices/Camera/Camera.py:865–871 (`_ExposureEdges` docstring), 891–893 (`exd < -0.5`); compare `_computeFrameTimes` (about lines 1040–1046), which finds off-edges with `exd < 0.5`
- **Scope:** in-diff
- **Problem:** The docstring says the class "Uses CameraTaskResult.frameTimes()' edge rule" and defines an off-edge as a drop of more than 0.5. `frameTimes()` really uses `np.argwhere(exd < 0.5)`, which matches every sample that isn't rising, not just falling edges. The two implementations are meant to agree: frames count as settled only when their times are final. A reader who trusts the comment will believe they agree. Anyone who later "fixes" or edits either one, believing it mirrors the other, can quietly break the match between settled and final frames. It also hides a latent oddity in `frameTimes()` (its off-times are currently used only for `txLen`/`expLen`, which are computed and never used).
- **Importance:** 3: an unchecked claim of equivalence between two pieces of code that must stay consistent.
- **Action:** fix
- **Solutions:**
  - **F2.1** Narrow the docstring to what is shared: the on-edge rule and the `startsHigh` first-sample rule. State that the off-edge here is a real falling edge, used only to decide when a pulse is complete.
  - **F2.2** Move the on-edge detection into one helper that both `frameTimes()` and `_ExposureEdges` call, so the claim is enforced rather than asserted.

### F3. Why a frame waits for an off-edge is never explained

- **Where:** acq4/devices/Camera/Camera.py:840–850 (`_settledFrameCount`), 898–900 (`completePulses`), 820–826 (`settleSpecs`)
- **Scope:** in-diff
- **Problem:** `_settledFrameCount` claims to return "how many of the frames have final times". In `frameTimes()` a frame's precise time is its on-edge, so the time is final once the on-edge has settled. Yet `completePulses()` also requires a later off-edge. That rule may be right (frames are read out after the exposure ends), but nothing in the code says so. A maintainer may "simplify" it to count on-edges, or fail to update it if the timing rule changes. `settleSpecs()` likewise reports the frames' delay as the exposure channel's delay alone, which leaves out the extra wait of up to one exposure for the off-edge. The "expected lag" in the TaskRunner `!` report will therefore read low.
- **Importance:** 2: missing rationale for a non-obvious rule; a one-line comment fixes it.
- **Action:** fix
- **Solutions:**
  - **F3.1** Add one line to `completePulses`/`_settledFrameCount` saying why a pulse must be complete before its frame counts as settled, and mention the extra exposure-length lag in the frames `SettleSpec.reason`.

### F4. The fixed-count case is detected two different ways

- **Where:** acq4/devices/Camera/Camera.py:809–811 (`getattr(self._future, "peekAtResult", None)`), 821 (`self.fixedFrameCount is not None`)
- **Scope:** in-diff
- **Problem:** `settleSpecs()` decides "frames arrive only at the end" from `fixedFrameCount`. `partialResult()` decides the same thing by checking whether the future object happens to have a `peekAtResult` attribute. The comment links the missing attribute to fixed-count acquisitions, but that link holds only because `asynch(driverSupportedFixedFrameAcquisition)` returns a different future type. If someone adds `peekAtResult` to that future, or a third future type, the two methods disagree. The `!` report would say frames never update while partials publish them, or the reverse, and nothing would point at the cause.
- **Importance:** 2: an easy change that removes a hidden coupling.
- **Action:** fix
- **Solutions:**
  - **F4.1** Branch on `self.fixedFrameCount is not None` in `partialResult()` too, and call `self._future.peekAtResult()` directly otherwise.

### F5. Skipped partial updates leave no trace

- **Where:** acq4/devices/Camera/Camera.py:802–803 (`_partialLock.acquire(blocking=False)` returns the stale result), 934–936 (`_updatePartial` returns when `self.lock.tryLock()` fails)
- **Scope:** in-diff
- **Problem:** Two non-blocking paths drop an update without any sign. If the task's partial lock is busy, the caller gets back the old result. If a consumer holds the result's lock (for example while running `asMetaArray()`), `_updatePartial` doesn't apply the new frames or the new `daqResult`. Both choices are deliberate and the docstrings mention them. But the caller can't tell an update that was skipped from one where no frames arrived. Anyone working out why the camera dock lags behind the DAQ curves has no counter or log to look at.
- **Importance:** 2: deliberate, partly documented, and the next partial catches up; it costs only debugging time.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Count skipped updates on the task (or log them at debug level) so lag can be traced to lock contention.

### F6. `_clearCaches` repeats the field initialisation in `__init__`

- **Where:** acq4/devices/Camera/Camera.py:917–927
- **Scope:** in-diff
- **Problem:** `__init__` still sets `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise` by hand, right before the new `_clearCaches()` that resets the same four fields. If someone adds a cache to one and forgets the other, partial updates will serve stale derived data.
- **Importance:** 1: small duplication; fine to notice.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Have `__init__` call `self._clearCaches()` in place of the four assignments.
