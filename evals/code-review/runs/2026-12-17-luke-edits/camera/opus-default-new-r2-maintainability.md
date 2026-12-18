# Maintainability review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: maintainability. Line numbers are from head 8fe76c61.

### F1. `getResult()` quietly hands back a different object when the final frames don't extend the partial, which goes against its own docstring and the PR's "loud failures" contract

- **Where:** acq4/devices/Camera/Camera.py:765, 775–785
- **Scope:** in-diff
- **Problem:** The docstring says `getResult()` returns "the object partialResult() returned, if any". The stated intent says that when settled data disagrees with the final data, `getResult()` "logs and raises instead of returning a different object". The camera does neither. When `_isPrefixOf` fails it logs a warning, throws the partial away and returns a new `CameraTaskResult`. A consumer still holding the partial (the camera dock, or an analysis module fed by `newPartialFrame`) keeps an object whose `isComplete()` stays False forever and whose frames are not the stored ones. The only trace is one warning line. Someone debugging "the dock shows frames that differ from the saved file" would trust the docstring, assume the two objects are the same, and look in the wrong place. AGENTS.md also forbids turning a failure into a plausible-looking result. The frames come from the same future's `_frames` list, so this branch only runs if something is already broken. That makes it a fallback for a state that should not happen.
- **Importance:** 4. It contradicts the docstring, the stated contract and a written project rule, and it hides the one inconsistency the partial-results design promises to report loudly.
- **Action:** fix
- **Solutions:**
  - **F1.1** Raise, as the DAQ accumulator does: log and raise (for example `RuntimeError`) when `_isPrefixOf` fails, and delete the "return a new object" branch. The docstring is then true as written. This removes the silent divergence instead of describing it.
  - **F1.2** If replacing the object is really intended for the camera, change the docstring and the PR contract to say so, and mark the abandoned partial (for example complete it with a failure flag) so its holders can tell it is dead. This is worse than F1.1: holders of the partial still have to discover the swap on their own.

### F2. Camera settlement copies `frameTimes()`' rules in three places, linked only by docstrings, and one of those docstrings is already wrong

- **Where:** acq4/devices/Camera/Camera.py:831–837 (`_preciseTimingApplies`), 865–871 (`_ExposureEdges` docstring), 881–903, compared with 1034–1065 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** Whether a frame counts as settled depends on knowing exactly when and how `frameTimes()` uses the exposure channel. The change writes that knowledge a second time:
  - `_preciseTimingApplies` repeats the trigger-mode / `triggerProtocol` / exposure-present condition from `_computeFrameTimes`. `frameTimes()` does not call it.
  - `_ExposureEdges` repeats the edge detection and the `startsHigh` rule.

  Its docstring says it "Uses CameraTaskResult.frameTimes()' edge rule: … an off-edge, less by more than 0.5". That is false: `frameTimes()` uses `exd < 0.5` (line 1048), so it treats every sample that does not rise as an off-edge, while `_ExposureEdges` uses `exd < -0.5`. Nothing checks the claimed parity. The next person to change `frameTimes()` will believe the settle rule follows it automatically and will not update `_ExposureEdges`. A reader comparing the two will find they already disagree and won't know which one is meant. `_settledFrameCount` also never says why a frame needs a *complete* pulse (on-edge followed by off-edge) when `frameTimes()` only uses on-edges, so a reader can't tell whether the off-edge requirement is load-bearing.
- **Importance:** 3. A docstring claims an equivalence that is already false, and the duplicated rules will drift.
- **Action:** fix
- **Solutions:**
  - **F2.1** Make `_computeFrameTimes` and the settle path share one source. Have `frameTimes()` decide precise timing with `_preciseTimingApplies()` (or a shared module-level predicate), and move the on-edge detection into one helper used both by `frameTimes()` and, incrementally, by `_ExposureEdges`. Then the docstrings no longer need to claim parity, because the code enforces it.
  - **F2.2** At minimum, correct the `_ExposureEdges` docstring so it states its own rule without claiming to match `frameTimes()`, and say in `_settledFrameCount` why a complete pulse is required. This is worse than F2.1 because the rules can still drift silently.

### F3. Partial updates are silently skipped under lock contention, and the docstrings name the calling thread instead of the concurrency contract

- **Where:** acq4/devices/Camera/Camera.py:794–802, 813, 840, 933–936
- **Scope:** in-diff
- **Problem:** `partialResult()` returns the old result without updating it when `_partialLock` is busy (line 801). `_updatePartial()` returns without doing anything when any consumer holds `result.lock` (line 935), for example the GUI thread inside `asMetaArray()` concatenating a large stack. Either way the partial is published with `settlement()['frames']` unchanged and nothing is recorded. Someone debugging "the camera dock stops advancing while I inspect the result" has no log line or counter to find. The `partialResult` docstring doesn't mention the skip. Instead it says "Called on DAQ reader threads, so there are no partials unless the task records buffered DAQ channels", and `_settledFrameCount` says "Reader thread." Both describe how today's Manager calls these methods, a fact the base `DeviceTask.partialResult` docstring already states. They leave out what an implementer of this method has to keep true: it may run concurrently with `getResult()`, it must never block, and it may return without advancing.
- **Importance:** 2. It costs debugging time but the final result is unaffected. The doc fix is easy.
- **Action:** fix
- **Solutions:**
  - **F3.1** Replace the thread remarks with the contract: "May run concurrently with getResult() and result readers; never blocks; returns the result without advancing it when either is busy." Delete "Reader thread." from `_settledFrameCount`.
  - **F3.2** Also log at debug level, or count, the skipped updates so lag can be traced.

### F4. `getattr(self._future, "peekAtResult", None)` stands in for "fixed frame count" and falls back to an empty list

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** What the code means is "fixed-count acquisitions have no frames until the end", which `settleSpecs()` already expresses as `self.fixedFrameCount is not None`. Here the same decision is made by duck-typing the future's class. A reader has to work out that `asynch(...)` futures lack `peekAtResult` while `FrameAcquisitionFuture` has it. If `peekAtResult` is ever renamed, or the future type changes, continuous acquisitions silently report zero settled frames for the whole run, with no error. AGENTS.md forbids exactly this kind of plausible-looking default (an empty list).
- **Importance:** 3. The intent is hidden, two places encode the same decision differently, and the fallback hides breakage, against a written project rule.
- **Action:** fix
- **Solutions:**
  - **F4.1** Branch on the real condition: `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`. A missing method then raises, and the existing comment becomes unnecessary.

### F5. The `changed` test in `_updatePartial` looks like it detects new DAQ data but only detects the DAQ result appearing; the rule for when caches stay valid is unstated

- **Where:** acq4/devices/Camera/Camera.py:933–945
- **Scope:** in-diff
- **Problem:** `DAQGenericTask.partialResult()` returns the same `TaskResultArray` every time and fills it in place, so `daqResult is not self._daqResult` is only true on the first switch from `None` to the array. A reader will assume new exposure samples clear the frame-time cache, and they don't. That is only correct because settled frames' times depend on nothing past the settled pulses, and nothing says so. Anyone who makes `frameTimes()` depend on later exposure data (for example the averaged `txLen`/`expLen`) will get stale cached times during the run with no hint why. The docstring "Replace the settled frames with *frames*, which extend them" also claims something the method doesn't check; it only checks length.
- **Importance:** 2. It invites a stale-cache bug in later edits. The fix is a rename and a comment.
- **Action:** fix
- **Solutions:**
  - **F5.1** Rename the check to what it detects (for example `daqAppeared`), and state in the docstring that cached frame times stay valid while the frame count is unchanged because settled frames' times depend only on settled pulses. Also say that callers guarantee *frames* extend the current ones.

### F6. Completion is tracked twice: `CameraTask._resultComplete` and `CameraTaskResult.isComplete()`

- **Where:** acq4/devices/Camera/Camera.py:630, 766, 785, 799, 804; 922–925, 961
- **Scope:** in-diff
- **Problem:** The task keeps its own `_resultComplete` flag next to the result's `SettlementMixin._complete`, and they are set at different moments: `_finish` sets the result's flag inside `result.lock`, the task's after. A reader has to check that the two always agree, and anyone adding another completion path has to update both. The double check in `partialResult` (lines 799 and 804, before and after taking the lock) is not explained either.
- **Importance:** 2. It adds a redundant source of truth that a later change can let drift.
- **Action:** fix
- **Solutions:**
  - **F6.1** Derive the flag: `self.resultObj is not None and self.resultObj.isComplete()`, and add a one-line comment on the lock-free fast path in `partialResult`.

### F7. The new and changed public docstrings don't follow the project's numpy docstring rule

- **Where:** acq4/devices/Camera/Camera.py:765, 794–798, 819, 968–971
- **Scope:** in-diff
- **Problem:** CONTRIBUTING.md says "Use the numpy docstring format for API documentation." The docstrings of `getResult`, `partialResult`, `settleSpecs` and `info` are prose and have no Returns section. `partialResult` can return `None`, an in-progress object or a completed object, and a structured Returns section would make that plain. The base `DeviceTask` docstrings and the rest of this file don't follow the rule either, so fixing only this file would give it a mixed style.
- **Importance:** 3. It breaks a written project rule, but the rule is not followed project-wide.
- **Action:** log_friction
- **Solutions:**
  - **F7.1** Convert the four public docstrings to numpy format (Returns: type and the `None`/partial/complete cases).
  - **F7.2** Or record that the rule is not followed in device-task APIs, so reviewers stop flagging it one file at a time.

### F8. The reindented `frameTimes` keeps dead code, and the new `_computeFrameTimes` doesn't say it needs the lock

- **Where:** acq4/devices/Camera/Camera.py:1008–1026, 1082
- **Scope:** in-diff
- **Problem:** The lines this change reindented still contain `try: … except: raise` (it does nothing) and `if framePeriod is not None` (always true). `_computeFrameTimes` has no docstring saying it requires `self.lock` and returns cached `(times, precise)`, and `frameTimes()` still has no docstring for that tuple, even though new docstrings (`_preciseTimingApplies`, `_ExposureEdges`) define themselves by reference to it.
- **Importance:** 1. It is worth noticing, but the code is old and harmless.
- **Action:** ignore
- **Solutions:**
  - **F8.1** Delete the no-op `try/except` and the `is not None` check, and give `frameTimes()` a docstring for its return value.
