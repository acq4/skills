# Code-health review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

### F1. Edge-detection rule is duplicated in `_ExposureEdges` and `frameTimes`, and the docstring claims they match when they don't

- **Where:** acq4/devices/Camera/Camera.py:865-905 (`_ExposureEdges`), acq4/devices/Camera/Camera.py:1020-1050 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` re-implements exposure edge detection incrementally and its docstring says it "uses CameraTaskResult.frameTimes()' edge rule ... an off-edge, less by more than 0.5". But `_computeFrameTimes` finds off-edges with `exd < 0.5`, which also matches every flat sample, not just falling edges. The two copies already disagree. The "settled frame" decision and the final frame times are therefore derived from different rules, with only a comment saying they agree. The comment is wrong and nothing checks it. Changing one copy later will silently break the "settled means final" guarantee. The maintainer has to keep the two in step by hand, and a reader trusts the docstring.
- **Importance:** 4 — duplicated fact, already divergent, backed by an unverified comment
- **Action:** fix
- **Solutions:**
  - **F1.1** Extract one shared edge-finding helper (on/off edge indices from an int32 row, given `startsHigh`) used by both `_computeFrameTimes` and `_ExposureEdges`, and add a test that incremental and whole-record results agree.
  - **F1.2** Reword the docstring to state the real difference and why it is safe (or not), and add a test that pins the agreement.

### F2. Partial-result state is spread across the task and the result with two locks and a "skip if busy" protocol

- **Where:** acq4/devices/Camera/Camera.py:626-632, 793-815 (`partialResult`, `_partialLock`), 935-975 (`_updatePartial`, `_finish`, `lock.tryLock`)
- **Scope:** in-diff
- **Problem:** The change adds `_resultComplete`, `_partialLock` (non-blocking acquire), the result's recursive `lock` (`tryLock` in `_updatePartial`, blocking in `_finish`), and a "frames are not a prefix, return a new object" fallback. A partial that loses a lock race is silently dropped, and the reader must work out that this is safe because a later partial supersedes it. `partialResult()` has several early-return paths that return `self.resultObj`, which may be None or a stale object. Anyone changing the finalisation path has to reason about three interacting guards (`_resultComplete`, `_partialLock`, `lock`). `getResult()` also has a second code path that builds a new object, so "the partial is the final result" is not unconditional.
- **Importance:** 3 — hard to reason about and extend, but it is contained within the camera task
- **Action:** log_friction
- **Solutions:**
  - **F2.1** Use one lock for task-side partial state and drop the result's `tryLock` skip, with `_updatePartial` called only under that lock.
  - **F2.2** Document the lock-ordering and "dropped partial is superseded" invariant in a single comment at `_partialLock`.

### F3. `peekAtResult` is probed with `getattr`, and fixed-count acquisitions are special-cased in the camera task

- **Where:** acq4/devices/Camera/Camera.py:809-812, 826-832
- **Scope:** in-diff
- **Problem:** `partialResult` tests `getattr(self._future, "peekAtResult", None)` to detect fixed-count futures, and `settleSpecs` separately tests `self.fixedFrameCount`. The same fact (whether frames can be observed mid-run) is learned two different ways, and the first is duck typing against a test fake (`camera_fakes.py`) that exists to model the absence. Adding a future type means touching both places.
- **Importance:** 2 — small, but easy to make consistent
- **Action:** fix
- **Solutions:**
  - **F3.1** Base both decisions on `fixedFrameCount`, and give the fixed-count future a `peekAtResult()` that returns `[]`.

### F4. `_preciseTimingApplies` duplicates the trigger condition buried in `_computeFrameTimes`

- **Where:** acq4/devices/Camera/Camera.py:841-847, 1058-1063
- **Scope:** in-diff
- **Problem:** The "triggered or triggerProtocol" test is written out in `_preciseTimingApplies` and again, negated, in the `_computeFrameTimes` branch (`triggerMode == "Normal" and not triggerProtocol`). The docstring says it mirrors `frameTimes()`, but frameTimes does not call it. A change in one place can leave frames counted as settled by one rule and timed by another. This is the same coupling as F1, in the branch condition.
- **Importance:** 3 — second hand-maintained copy of the timing contract
- **Action:** fix
- **Solutions:**
  - **F4.1** Have `_computeFrameTimes` call `self._task._preciseTimingApplies()` instead of repeating the condition.

### F5. `_computeFrameTimes` carries a dead branch and a dead try/except, and the diff only re-indents them

- **Where:** acq4/devices/Camera/Camera.py:1015-1022, 1055-1062
- **Scope:** outside-diff (pre-existing code that the diff touched by re-indenting)
- **Problem:** `try: ... except: raise` does nothing, and the `if triggerMode == "Normal" ...: pass` branch with its comment does nothing. Since the change now relies on this function matching `_ExposureEdges`, these make it harder to see which logic the settled-frame computation has to mirror.
- **Importance:** 1 — pre-existing noise
- **Action:** ignore
- **Solutions:**
  - **F5.1** Remove them in a separate cleanup commit when F1 is done.

### F6. Premise: frames are gated on exposure-channel settlement through a second incremental edge scanner

- **Where:** acq4/devices/Camera/Camera.py:849-905, 836-840
- **Scope:** in-diff
- **Problem:** The requirement "a frame is settled only when the DAQ exposure data explaining its time is settled" is what forces `_ExposureEdges`, `_lastOff`, `completePulses` and the `_exposureEdges` cache on the task. Frame times are then recomputed from scratch on every cache clear anyway. A simpler contract would be that, for precisely timed (triggered) acquisitions, frames settle only at the end (`SettleSpec(inf)`, as already used for fixed-count), or that settlement is simply the existing `frameTimes()` run over the settled prefix. The incremental scanner is the largest new piece in the file and only serves hardware-triggered cameras with exposure recording, which the PR says was not verified on real hardware. Its `completePulses` also assumes on-edges and off-edges pair up by position, which is an unstated invariant.
- **Importance:** 3 — significant new machinery for an unverified, narrow case
- **Action:** ask_human
- **Solutions:**
  - **F6.1** Treat triggered-with-exposure cameras as non-live (frames settle at the end), and drop `_ExposureEdges`.
  - **F6.2** Keep it, but compute pulse completeness by calling the shared helper from F1.1 on the settled prefix and add a hardware-independent test of the pairing invariant.

### F7. Comment and docstring accuracy

- **Where:** acq4/devices/Camera/Camera.py:629 (`self.resultObj = None  # CameraTaskResult; created by ...`), 862-870
- **Scope:** in-diff
- **Problem:** The inline comment on `resultObj` and the `_partialLock` comment ("never held while waiting on the camera") state guarantees without proof: `getResult()` holds `_partialLock` around `_finish`, which takes the result lock. The `_ExposureEdges` docstring claim is covered in F1.
- **Importance:** 2 — a reader will trust these
- **Action:** fix
- **Solutions:**
  - **F7.1** Reduce to what is verifiable, or remove them.
