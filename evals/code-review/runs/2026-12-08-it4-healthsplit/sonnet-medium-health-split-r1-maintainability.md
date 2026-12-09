# Maintainability review: acq4/devices/Camera/Camera.py (base 175c16b..head 8fe76c6)

### F1. `_ExposureEdges` docstring claims it uses `frameTimes()`' edge rule, but the off-edge rule differs

- **Where:** acq4/devices/Camera/Camera.py:865-870 (docstring), 884-895 (`update`), vs `_computeFrameTimes` offTimes (`exd < 0.5`, about line 1060)
- **Scope:** in-diff
- **Problem:** The docstring says it uses "CameraTaskResult.frameTimes()' edge rule" with an off-edge as "less by more than 0.5". `_computeFrameTimes` actually computes `offTimes` from `exd < 0.5`, which matches every sample that is not a rising edge. The two disagree. The difference is harmless today because `offTimes` only feeds `txLen`/`expLen`, and nothing uses those afterwards. A maintainer who trusts the docstring and later makes `frameTimes()` use `offTimes` for real timing will get partial and final results that disagree. A maintainer who "fixes" `frameTimes()` to `< -0.5` may change behavior. Nothing checks the claimed equivalence.
- **Importance:** 3 — a comment asserts an equivalence that is false for one of the two rules, and it guards the "settled means final" invariant.
- **Action:** fix
- **Solutions:**
  - **F1.1** Reword the docstring to say only the on-edge rule is shared, and that off-edges here are true falling edges (the `frameTimes()` off-rule is looser but unused).
  - **F1.2** Add a test that runs `_ExposureEdges` and `frameTimes()` over the same exposure traces and asserts the same on-edges.

### F2. `partialResult()` returns the possibly stale result silently when it cannot update

- **Where:** acq4/devices/Camera/Camera.py:801-803 (`if self._future is None or not self._partialLock.acquire(blocking=False): return self.resultObj`); `_updatePartial` lock `tryLock` skip, ~:933
- **Scope:** in-diff
- **Problem:** Two different situations, "no frame acquisition yet" and "lock contended, so this partial is skipped", return the same value with no log and no counter. Someone debugging "camera dock stuck on an old frame" cannot tell whether partials were skipped for contention, how often, or that `None` means a different thing from "stale". The docstring says "Returns None before the frame acquisition exists" but the code returns `self.resultObj`, which can be non-None. The skip in `_updatePartial` is also silent, apart from its one-line docstring.
- **Importance:** 3 — silent skip paths in a feature whose purpose is delivering timely data; the docstring contradicts the code.
- **Action:** fix
- **Solutions:**
  - **F2.1** Fix the docstring to match (returns the current, possibly stale, object), and log at debug level when a partial is skipped for contention.
  - **F2.2** Count skipped updates and surface them through the existing partial-result error/report channel.

### F3. Production code probes for `peekAtResult` with `getattr` to accommodate test fakes and fixed-count futures

- **Where:** acq4/devices/Camera/Camera.py:809-811
- **Scope:** in-diff
- **Problem:** `peek = getattr(self._future, "peekAtResult", None)` falls back to `[]` silently. The comment says "fixed-count acquisitions deliver their frames only at the end", but real futures at line ~1368 define `peekAtResult`, so which future type lacks it is not discoverable from here. If a future type gains or loses the method, partials silently become empty and nothing flags it. The duck-typing mostly exists to serve the test fake in camera_fakes.py.
- **Importance:** 2 — a quiet fallback with a plausible but unverified rationale.
- **Action:** fix
- **Solutions:**
  - **F3.1** Branch on `self.fixedFrameCount is not None`, which is already the known condition, rather than probing attributes.

### F4. `_updatePartial` and `info()` give mixed messages about what the object holds mid-run

- **Where:** acq4/devices/Camera/Camera.py:~926-944, `info()` ~:968
- **Scope:** in-diff
- **Problem:** `info()` reads `self._frames` without the lock, while `_updatePartial` swaps `_frames` and clears caches under it. Rebinding is atomic in CPython, so it works, but the class docstring says only that frames "hold only the settled frames" and says nothing about which accessors are safe from other threads. `frames()`/`asArray()` take the lock and `info()` does not, and `asArray()` was also re-indented so its return now sits inside the `with`. A reader cannot tell whether the inconsistency is deliberate.
- **Importance:** 2 — threading intent is unstated.
- **Action:** ask_human
- **Solutions:**
  - **F4.1** Add a one-line comment stating which accessors are lock-free on purpose.

### F5. `getResult()` fallback path is a rare branch with a warning but unclear contract

- **Where:** acq4/devices/Camera/Camera.py:775-781
- **Scope:** in-diff
- **Problem:** When the final frames do not extend the partial result, the code logs and returns a *new* object, so consumers holding the partial object see a stale one that never completes. The warning says "returning a new object" but not that earlier handles are now orphaned. The `resultObj` field comment ("created by the first partialResult() or getResult()") does not mention that it can be replaced.
- **Importance:** 2 — the diagnostic is thin for a case that breaks the "partial is the final result" invariant.
- **Action:** fix
- **Solutions:**
  - **F5.1** Extend the warning with frame counts (partial vs final) and note that previously published objects are orphaned.
