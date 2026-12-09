# Code-health review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

### F1. `_ExposureEdges` is a second copy of the exposure-edge rule, and it already disagrees with the copy it says it follows

- **Where:** acq4/devices/Camera/Camera.py:865–905 (`_ExposureEdges`), 1032–1048 (`_computeFrameTimes` edge extraction)
- **Scope:** in-diff
- **Problem:** The docstring says `_ExposureEdges` "uses CameraTaskResult.frameTimes()' edge rule", but the two rules differ. `_computeFrameTimes` finds off-edges with `exd < 0.5`, which matches every sample that is not a rising edge. `_ExposureEdges` uses `exd < -0.5`, a real falling edge. The settling test ("an on-edge followed by an off-edge", `completePulses`) is also not something `frameTimes()` relies on. Frame times come only from `onTimes`. `offTimes` only feeds `txLen`/`expLen`, which nothing reads. So the rule that decides when a frame counts as settled is a fresh derivation that sits next to the code it is meant to track. Its docstring claims they match, and nothing checks that. Anyone who changes how `frameTimes()` picks edges (for example, fixing that off-edge test) has to know to update `_ExposureEdges` by hand, and the docstring tells them the two already agree.
- **Importance:** 4: two copies of one fact, already out of step, with a comment claiming they match
- **Action:** fix
- **Solutions:**
  - **F1.1** Pull edge detection into one helper (on-edge indices, plus the triggerProtocol first-sample rule) that both `_computeFrameTimes` and the incremental scanner call. Write the settled-frame rule in terms of what `frameTimes()` actually reads (the on-edge count).
  - **F1.2** If waiting for the off-edge is deliberate (for example, frame transfer), say why in the docstring and drop the claim that it shares `frameTimes()`' rule.

### F2. The "precise timing applies" condition is now spelled out in two places in different ways

- **Where:** acq4/devices/Camera/Camera.py:833–839 (`_preciseTimingApplies`), 1050–1060 (the triggerMode/triggerProtocol branch in `_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** `_preciseTimingApplies` says it is "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". It rebuilds that decision from `camCmd` and `bufferedChannels`, while `_computeFrameTimes` makes the same decision from `camCmd` and `daqResult.hasColumn("Channel", "exposure")` with its own boolean logic. If someone changes when frame times count as precise, `settleSpecs()` and the partial frame count quietly go wrong. Neither copy refers to the other.
- **Importance:** 3: duplicated decision kept in step by hand
- **Action:** fix
- **Solutions:**
  - **F2.1** Have `_computeFrameTimes` call `self._task._preciseTimingApplies()` (or a shared predicate on `camCmd`) for the triggered-or-not branch, so the rule exists once.

### F3. Three layers of locking and flags to keep one object both partial and final

- **Where:** acq4/devices/Camera/Camera.py:629–632, 764–785 (`getResult`), 793–816 (`partialResult`), 933–948 (`_updatePartial`), 950–953 (`_isPrefixOf`), 955–962 (`_finish`)
- **Scope:** in-diff
- **Problem:** The premise "the partial result *is* the final result" requires one `CameraTaskResult` that is filled in place from the reader thread and completed from the caller's thread. To make that work, the change adds:
  - a task-level `_partialLock` that is try-acquired, so a contended partial is silently skipped
  - a `_resultComplete` flag checked twice (double-checked locking)
  - a `tryLock` on the result's own `lock` that silently drops the update when a consumer holds it
  - an `_isPrefixOf` identity check, with a fallback path that builds a different object

  To reason about whether a partial was published, dropped, or replaced, a maintainer has to keep all four in mind. Several of them fail silently. Whoever touches camera result handling or debugs a "camera dock didn't update" report pays for this. The premise is what forces it: consumers could take snapshots (a fresh `CameraTaskResult` per partial over an immutable frame list). That would need no in-place mutation, no tryLocks, and no prefix check. The cost would be one small object per partial, and `getResult()` would no longer return the identical object.
- **Importance:** 3: real synchronisation machinery that a simpler contract would remove; the call belongs to whoever owns the cross-device premise
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Keep the premise but cut the layers. Drop the result-level `tryLock` in `_updatePartial` (`_partialLock` already serialises the producers), and document in one place which lock guards what.
  - **F3.2** Revisit the premise for cameras: publish an immutable snapshot per partial and let `getResult()` build the final object. Log as friction if it stays cross-device.

### F4. The camera's `getResult()` handles a mismatch differently from the rest of the PR: it warns and returns a new object

- **Where:** acq4/devices/Camera/Camera.py:775–785
- **Scope:** in-diff
- **Problem:** The stated contract is: "If settled values, layout or dtype disagree with the final data … `getResult()` logs and raises instead of returning a different object." When final frames don't extend the partial, `CameraTask.getResult()` logs a warning and returns a *new* `CameraTaskResult`. Consumers that kept the partial object then hold one that never becomes `isComplete()`. Because of the two policies, a reader can't learn the failure behaviour from one device and apply it to another. The silent fallback also hides the bug the strict policy was meant to surface.
- **Importance:** 3: inconsistent failure contract across devices, at odds with the stated intent
- **Action:** fix
- **Solutions:**
  - **F4.1** Raise, as the DAQ result accumulator does (after logging), instead of replacing the object. Or, if replacement is intended for cameras, say so in the PR and in the `getResult()` docstring.

### F5. `_updatePartial`'s identity check on `daqResult` assumes a fresh object per partial, but DAQGeneric returns the same object every time

- **Where:** acq4/devices/Camera/Camera.py:937–945; acq4/devices/DAQGeneric/DAQGeneric.py:422–430
- **Scope:** in-diff
- **Problem:** `changed = daqResult is not self._daqResult` only means something if each partial is a new array. `DAQGenericTask.partialResult()` returns the same `TaskResultArray` filled in place, so after the first call the check is always False, and the cached `_frameTimes`/`_marr` are cleared only when the frame count grows. The code suggests a contract that its producer doesn't follow. A later reader will assume that new DAQ data invalidates the caches, which it doesn't. The docstring "Replace the settled frames with *frames*, which extend them" also states a precondition the method doesn't check (it compares lengths only).
- **Importance:** 2: misleading check and docstring; easy to fix
- **Action:** fix
- **Solutions:**
  - **F5.1** Drop the identity comparison. Clear the caches whenever the settled frame count changes, or on every update, and state in the docstring that `daqResult` is filled in place.

### F6. `_clearCaches` repeats the cache field list from `__init__`

- **Where:** acq4/devices/Camera/Camera.py:919–927, 927–932
- **Scope:** in-diff
- **Problem:** `__init__` and `_clearCaches` both list `_marr`, `_arr`, `_frameTimes` and `_frameTimesPrecise`. A cache added later has to go in both lists.
- **Importance:** 2: small duplication with an obvious fix
- **Action:** fix
- **Solutions:**
  - **F6.1** Call `self._clearCaches()` from `__init__` instead of assigning the fields inline.

### F7. Fixed-count acquisitions are detected by duck-typing the future

- **Where:** acq4/devices/Camera/Camera.py:809–811, 820–821
- **Scope:** in-diff
- **Problem:** `partialResult()` uses `getattr(self._future, "peekAtResult", None)` to tell a `FrameAcquisitionFuture` from the `asynch(...)` future of a fixed-count run. `settleSpecs()` makes the same distinction directly with `self.fixedFrameCount is not None`. The same fact is tested two ways. If the fixed-count path ever returns a future that has `peekAtResult` (or the frame future renames it), partials change behaviour without warning.
- **Importance:** 2: implicit coupling to the future's type; easy fix
- **Action:** fix
- **Solutions:**
  - **F7.1** Branch on `self.fixedFrameCount is not None` in `partialResult()`, as `settleSpecs()` does, and call `peekAtResult()` directly otherwise.
