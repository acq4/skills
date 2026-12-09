### F1. `_ExposureEdges` docstring claims to use frameTimes' edge rule, but the off-edge rule differs

- **Where:** acq4/devices/Camera/Camera.py:865-905 (`_ExposureEdges`), compared with `_computeFrameTimes` (`inds = np.argwhere(exd < 0.5)`)
- **Scope:** in-diff
- **Problem:** The docstring says it uses `frameTimes()`' rule, "an off-edge, less by more than 0.5" (`exd < -0.5`). `frameTimes()` actually computes off-edges with `exd < 0.5`, which also matches every sample with no change, so it is a different rule. A maintainer will trust the comment and assume the two agree, then change one and not the other. The edge detection now exists twice, in an incremental version and a whole-array version, with nothing tying them together. The comment is wrong, and the settled-frame count is built on it. If the two disagree, the code settles frames against a different pulse count than the final `frameTimes()` uses.
- **Importance:** 4 — a false comment about a correctness-critical invariant, and duplicated logic with no check that the copies agree.
- **Action:** fix
- **Solutions:**
  - **F1.1** Correct the docstring to say where the rule differs from `frameTimes()` and why that is acceptable. Better, have `_computeFrameTimes` use the same edge helper, so the rule exists once.
  - **F1.2** Add a test that runs `_ExposureEdges` and `frameTimes()` over the same exposure traces and asserts they agree on on-edges and off-edges.

### F2. Partial updates are skipped silently when a lock is busy, and the cause is hard to trace

- **Where:** acq4/devices/Camera/Camera.py: `CameraTask.partialResult` (`acquire(blocking=False)` then `return self.resultObj`), `CameraTaskResult._updatePartial` (`if not self.lock.tryLock(): return`)
- **Scope:** in-diff
- **Problem:** When the lock is busy, both methods return without logging. `partialResult` can return `None`, or a stale object, with no sign of why. The only explanation is a docstring fragment ("Skipped while the lock is held"). Someone debugging "the camera dock stopped updating" cannot tell a skipped update from a stalled camera. The stated design also says delivery lag is deliberate and reported, but this path reports nothing.
- **Importance:** 3 — the behaviour is deliberate and later partials catch up, but nothing is left behind for debugging.
- **Action:** fix
- **Solutions:**
  - **F2.1** Log at debug level, or count skipped updates in an attribute that `partialResultErrors` or the settlement report can expose.

### F3. Silent fallback when the future has no `peekAtResult`

- **Where:** acq4/devices/Camera/Camera.py: `peek = getattr(self._future, "peekAtResult", None)` and `arrived = peek() if peek is not None else []`
- **Scope:** in-diff
- **Problem:** The only comment is "fixed-count acquisitions deliver their frames only at the end". Any other future type, or a renamed method, silently yields zero frames in every partial. The "frames" settle spec is also set from `fixedFrameCount`, not from whether `peekAtResult` exists, so the two conditions can drift apart. The duck-typing check reads as accidental coupling to which future class was created.
- **Importance:** 2 — works today. The coupling is implicit and its failure is silent.
- **Action:** fix
- **Solutions:**
  - **F3.1** Branch on `self.fixedFrameCount is not None`, which is the same condition `settleSpecs` uses. Let a missing method on a non-fixed future raise.

### F4. `_updatePartial` change detection relies on object identity of an object that is filled in place

- **Where:** acq4/devices/Camera/Camera.py: `changed = daqResult is not self._daqResult` in `CameraTaskResult._updatePartial`
- **Scope:** in-diff
- **Problem:** Elsewhere the design says the DAQ result is the same object, filled in place. The identity check is then true only on the first call, so the "changed" flag really means "frame count grew". A reader will think cached frame times are refreshed whenever the DAQ data changes. They are not, and nothing says whether that is intended. `_clearCaches` and `_setSettled` run only on a frame-count change, so the cached `frameTimes` and `asMetaArray` carry an unstated assumption about when they go stale.
- **Importance:** 2 — probably correct, because frames settle only after the exposure data they depend on. The reasoning lives nowhere in the code.
- **Action:** fix
- **Solutions:**
  - **F4.1** Simplify to `changed = len(frames) > len(self._frames)` and add a one-line comment saying why the cache depends only on the settled frame count.

### F5. Dead `try/except: raise` carried into the rewritten `_computeFrameTimes`

- **Where:** acq4/devices/Camera/Camera.py: `_computeFrameTimes`, `try: times = np.array(...) except: raise`
- **Scope:** in-diff (the block was re-indented and moved by the diff, though it existed before)
- **Problem:** A bare `except: raise` does nothing and suggests something is handled there. Together with the `if ... else: return None, False` branch, which sits inside a "first approximation" comment, it makes the function harder to read. The `framePeriod is not None` check and the empty `pass` branch with a long comment are similar leftovers.
- **Importance:** 1 — pre-existing noise, worth a cleanup only because the lines were touched.
- **Action:** ignore
- **Solutions:**
  - **F5.1** Remove the `try/except: raise` wrapper.

### F6. `resultObj` is set in two places with a half-built state and a separate `_resultComplete` flag

- **Where:** acq4/devices/Camera/Camera.py: `CameraTask.__init__`, `partialResult`, `getResult`
- **Scope:** in-diff
- **Problem:** `resultObj` now means "result so far, possibly incomplete", and `_resultComplete` is tracked next to `CameraTaskResult.isComplete()`. The same fact is stored twice. `partialResult` and `getResult` also read `self.resultObj` and `_resultComplete` outside the lock in places, and the "never held while waiting on the camera" comment only covers `_partialLock`. Someone adding a third reader has to know which of the two is authoritative.
- **Importance:** 2 — a duplicated state flag, with the fallback path (`result = None` after a prefix mismatch, which creates a new object) the only place where the "same object" promise is quietly broken.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Replace `_resultComplete` with `self.resultObj is not None and self.resultObj.isComplete()`.
