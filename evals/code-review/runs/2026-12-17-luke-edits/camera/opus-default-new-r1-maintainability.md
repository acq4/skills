# Maintainability review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: maintainability. Line numbers are in the head revision.

### F1. On a mismatch, `getResult()` logs a warning and quietly returns a different object, which breaks the "partial is final" contract that its own docstring states

- **Where:** acq4/devices/Camera/Camera.py:765, 775–785, 906–911
- **Scope:** in-diff
- **Problem:** The stated intent says that when settled data disagree with the final data, `getResult()` "logs and raises instead of returning a different object", and the DAQ side does exactly that (`resultAccumulator._fail` logs an error and raises `RuntimeError`). The camera does the opposite. When `_isPrefixOf(frames)` fails it logs a `warning` ("Final frames do not extend the partial result; returning a new object") and builds a fresh `CameraTaskResult`. The `getResult` docstring ("the object partialResult() returned, if any") and the class docstring ("getResult() completes the same object") both promise identity, and neither mentions this exit. Someone debugging a dock or analysis module that holds the partial object would see a result that stopped updating and never reached `isComplete()`, while `storeResult` wrote other frames. The only trace is a warning that gives no counts and doesn't say which frame differed. The next maintainer reading the docstrings will assume "same object" always holds and will build on it.
- **Importance:** 4: the code contradicts the stated loud-failure contract, documents a guarantee it breaks, and turns a failure into a plausible-looking result. AGENTS.md forbids that ("do not convert a failure into a plausible-looking default").
- **Action:** fix
- **Solutions:**
  - **F1.1** Remove the fallback. Log an error and raise `RuntimeError`, as the accumulator's `_fail` does. Put the partial and final frame counts and the first mismatching index in the message. Delete the "returning a new object" branch so the docstrings become true.
  - **F1.2** (Worse) Keep the fallback but weaken the `getResult`/class docstrings to say a new object may be returned. Every consumer would then need to handle a result that changes identity, and the silent stale-partial symptom would remain.

### F2. The settling rules copy `frameTimes()`'s rules, with prose as the only link, and one of those claims is already false

- **Where:** acq4/devices/Camera/Camera.py:831–837, 865–871, 881–899, 1037–1059
- **Scope:** in-diff
- **Problem:** `_ExposureEdges` says it "Uses CameraTaskResult.frameTimes()' edge rule: ... (an off-edge, less by more than 0.5)". But `_computeFrameTimes` detects off-edges with `exd < 0.5` (line 1048), not `exd < -0.5`, so its "off-edges" include every flat sample. The two rules already differ. Similarly, `_preciseTimingApplies` claims to say "if CameraTaskResult.frameTimes() will take frame times from the exposure channel". It re-derives the trigger test (`triggerMode != "Normal" or triggerProtocol`) that `_computeFrameTimes` writes out separately at 1057–1059, and it checks `bufferedChannels` instead of `daqResult.hasColumn("exposure")` and `len(onTimes) > 0`. Nothing checks that either copy stays in sync. Whoever next edits frame-time extraction (for example, fixing the `< 0.5` off-edge bug, or adding a trigger mode) will trust the docstrings, change only `frameTimes()`, and settle frames under a rule that no longer matches how their times are computed. That breaks "settled means final" without any error.
- **Importance:** 3: false documentation that ties two copies of the same rule together, with drift already present.
- **Action:** fix
- **Solutions:**
  - **F2.1** Make one definition. Give the task a single `_cameraTriggered()` (or have `_computeFrameTimes` call `self._task._preciseTimingApplies()`). Extract the on-edge/start-high detection into one helper that both `_ExposureEdges.update` and `_computeFrameTimes` call, so the "same rule" claim holds by construction and the docstrings can stop asserting it.
  - **F2.2** If the copies stay, delete the "Uses frameTimes()' edge rule" and "True if frameTimes() will…" claims. Describe each rule on its own terms and add a test that compares the two on the same exposure trace. This is worse because it guards the duplication rather than removing it.

### F3. Nothing explains why a frame waits for its exposure pulse's off-edge before it counts as settled

- **Where:** acq4/devices/Camera/Camera.py:850, 901–903
- **Scope:** in-diff
- **Problem:** `_settledFrameCount` caps settled frames at `completePulses()`, "Number of on-edges followed by an off-edge". `frameTimes()` sets frame *i*'s time from on-edge *i* alone (its off-times feed only `txLen`/`expLen`, which nothing uses). So by the time-finality definition in the class docstring, a frame looks settled as soon as its on-edge is settled. Neither docstring says why the off-edge is needed. A maintainer can't tell whether it guards against something real (a pulse still in progress, the frame not yet transferred) or is just extra caution. They will either be afraid to touch it or "simplify" it away without knowing what it protected.
- **Importance:** 2: unexplained extra lag in the settling rule; an easy, obvious fix.
- **Action:** fix
- **Solutions:**
  - **F3.1** If the off-edge isn't needed for final times, count on-edges only and delete `_lastOff`.
  - **F3.2** Otherwise, state the reason in one line in `completePulses`/`_settledFrameCount`.

### F4. `_updatePartial`'s "changed" check looks like it detects new DAQ data, but it never fires after the first call

- **Where:** acq4/devices/Camera/Camera.py:933–945
- **Scope:** in-diff
- **Problem:** `changed = daqResult is not self._daqResult` tests object identity. `DAQGenericTask.partialResult()` returns the same `TaskResultArray`, filled in place, on every call, so the test is True only on the transition from `None`. The caches (`_frameTimes`, `_marr`, `_arr`) are actually invalidated only when the frame count grows. A reader will think new exposure data invalidates the cached frame times, and could rely on that when changing `frameTimes()` to depend on more than the settled frames' own pulses. The docstring "Replace the settled frames with *frames*, which extend them" also suggests it checks the extension, but it only compares lengths.
- **Importance:** 2: a misleading condition that invites a wrong mental model of cache invalidation.
- **Action:** fix
- **Solutions:**
  - **F4.1** Drop the identity test. Assign `self._daqResult` once (or whenever it differs), and invalidate only when `len(frames)` grows. Make the docstring say: "invalidates caches when more frames settle; DAQ data is updated in place."

### F5. `partialResult()`'s docstring states thread details as if they were a contract, and leaves out that a contended call returns stale state

- **Where:** acq4/devices/Camera/Camera.py:794–802, 839–840, 631
- **Scope:** in-diff
- **Problem:** "Called on DAQ reader threads, so there are no partials unless the task records buffered DAQ channels" describes how `Manager.Task` drives partials today, not what this method promises. `_settledFrameCount`'s "Reader thread." and the `_partialLock` comment do the same. Meanwhile the docstring says nothing about the behaviour a caller does need to know. When `_partialLock` is busy (another reader thread for a multi-board task, or `getResult()` finishing), the method returns the previous `resultObj` without updating it, and `_updatePartial` skips silently when the result lock is held. Someone calling `partialResult()` from a new place, such as a test or the GUI thread, would expect a fresh snapshot and would read the thread note as a requirement.
- **Importance:** 2: documentation that pins incidental facts and omits the real contract.
- **Action:** fix
- **Solutions:**
  - **F5.1** Delete the thread sentences (the base `DeviceTask.partialResult` already covers the calling context). State: "never blocks; if another update or getResult() is in progress, returns the result as last updated."

### F6. `info()['preciseTiming']` depends on whether `frameTimes()` was called first, and the cache clearing now resets it mid-run

- **Where:** acq4/devices/Camera/Camera.py:927–931, 967–977
- **Scope:** in-diff
- **Problem:** The edited docstring now says `info()` "Adds 'preciseTiming'", which reads as "whether these frames have precise times". The value is really the cached `_frameTimesPrecise`. It is `False` until someone calls `frameTimes()`/`asMetaArray()`, and `_clearCaches()` now resets it on every partial update and in `_finish()`. A partial-result consumer, or any caller other than `storeResult` (which calls `asMetaArray()` before `info()`), gets `preciseTiming: False` for a triggered acquisition and would conclude that timing fell back to camera timestamps.
- **Importance:** 2: a documented key whose value depends on hidden call order.
- **Action:** fix
- **Solutions:**
  - **F6.1** Have `info()` take `frameTimes()[1]` under the lock instead of reading the cache field.
  - **F6.2** Alternatively, document that `preciseTiming` is valid only after `frameTimes()`/`asMetaArray()`. This is worse because it keeps the order dependency.

### F7. `_computeFrameTimes` has no docstring, needs the result lock without saying so, and returns an unlabelled tuple

- **Where:** acq4/devices/Camera/Camera.py:1008–1026
- **Scope:** in-diff
- **Problem:** The new `_computeFrameTimes` must run under `self.lock`: it reads and writes the caches that `_updatePartial`/`_finish` replace. Nothing says so, whereas the accumulator in the same feature documents "Requires self._lock". Neither it nor `frameTimes()` says it returns `(times, precise)`, with `times` relative to the first frame or `None`. The moved block also carries the leftover `try: ... except: raise` and a wrong comment ("generate MetaArray of images"). A future caller could invoke `_computeFrameTimes` directly from a new path without taking the lock.
- **Importance:** 2: a new private helper with an unstated precondition; the fix is easy.
- **Action:** fix
- **Solutions:**
  - **F7.1** Add a short docstring to `frameTimes()` describing the return tuple. Either fold `_computeFrameTimes` back into it (it has one caller) or mark it "Requires self.lock". Delete the `try/except: raise` and the stale comment while the block is being touched.

### F8. Detecting a fixed-count acquisition by duck typing on `peekAtResult` hides the real condition

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` stands in for "this is a fixed-frame-count acquisition", which the comment and `settleSpecs()` (`self.fixedFrameCount is not None`) state directly. If someone later adds `peekAtResult` to the generic `asynch` future, or wraps the `FrameAcquisitionFuture`, partials change behaviour silently, and `settleSpecs()` will still report "frames arrive when acquisition ends".
- **Importance:** 2: an indirect test where a direct one exists in the same class.
- **Action:** fix
- **Solutions:**
  - **F8.1** Use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`.

### F9. Cache resets are written twice

- **Where:** acq4/devices/Camera/Camera.py:918–921, 927–931
- **Scope:** in-diff
- **Problem:** `__init__` repeats the four assignments in `_clearCaches()`. Whoever adds a cache field has to remember both places, and forgetting the reset in `_clearCaches` would serve stale data after a partial update.
- **Importance:** 1: small, but trivially removable.
- **Action:** fix
- **Solutions:**
  - **F9.1** Call `self._clearCaches()` from `__init__`.
