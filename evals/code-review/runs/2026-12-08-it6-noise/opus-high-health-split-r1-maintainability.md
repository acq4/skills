# Maintainability review: acq4/devices/Camera/Camera.py

Range: mini-rig 175c16bf..claude/partial-task-results 8fe76c61. Lens: maintainability. Line numbers are from the head commit.

### F1. Camera `getResult()` quietly returns a different object, which breaks both its own docstring and the PR's "loud failure" contract

- **Where:** acq4/devices/Camera/Camera.py:764–785 (docstring at 765, fallback at 776–781), 954–960
- **Scope:** in-diff
- **Problem:** The docstring says getResult returns "the object partialResult() returned, if any". The PR says that when settled data disagrees with the final data, `getResult()` "logs and raises instead of returning a different object", and the DAQ side (`ResultAccumulator.getResult`) does raise `RuntimeError`. The camera does something else. If the final frames do not extend the partial frames, it logs a warning and builds a fresh `CameraTaskResult`. Docks and handlers that kept the partial object are then holding a result whose `isComplete()` is False for good, with nothing but a warning to show for it. The camera's `_finish()` also waits on `self.lock` with no timeout, while `_partialLock` is held. The DAQ side gives up after `_FINISH_LOCK_TIMEOUT` and raises. Someone debugging "the dock never shows the final frames", or "getResult hangs while a listener holds the result", will trust the docstring and the PR contract and look in the wrong place. The camera having its own failure policy is undocumented.
- **Importance:** 3. The docstring is wrong on a tested code path (`test_camera_partial_results.py:318`), and the camera's policy differs from the documented one, with no note saying why.
- **Action:** fix
- **Solutions:**
  - **F1.1** Match the DAQ policy: log an error and raise when the frames are not a prefix, and give `_finish` the same lock timeout.
  - **F1.2** If returning a new object is intended, say so in the getResult docstring, and give the reason why the camera is not held to the raise-on-mismatch contract.

### F2. `_ExposureEdges` claims to use frameTimes()' edge rule, but its off-edge rule is different, and frameTimes never uses off-edges for frame times

- **Where:** acq4/devices/Camera/Camera.py:865–903 (docstring 866–870, `exd < -0.5` at 895, `completePulses` 901–903); compare 1040–1055 (`exd < 0.5` at 1048, `txLen`/`expLen` at 1052–1055)
- **Scope:** in-diff (the frameTimes side is outside-diff and was only re-indented)
- **Problem:** The class docstring says it "Uses CameraTaskResult.frameTimes()' edge rule", with an off-edge being a sample "less by more than 0.5". frameTimes actually computes off-edges as `exd < 0.5`, which counts every flat sample too. The off-times it gets also feed only `txLen` and `expLen`, two locals nothing reads. Frame times come from on-edges alone. So `completePulses()` waits for an off-edge for a reason that does not come from frameTimes at all. A reader who trusts the docstring will think the two rules are kept in step. Someone who fixes or changes frameTimes' edge detection will not realise the settling count is a separate copy that already disagrees. Someone wondering why camera frames lag by a full exposure will not find the reason written down.
- **Importance:** 3. The comment asserts a parity that is false, in code that decides when frames count as final.
- **Action:** fix
- **Solutions:**
  - **F2.1** Rewrite the docstring to describe the rule it actually uses. Say that only on-edges set frame times, and give the real reason for requiring a following off-edge (or drop that requirement and count settled on-edges).
  - **F2.2** Move the edge detection into one helper that both `_ExposureEdges` and `_computeFrameTimes` call, so the two rules cannot drift apart.

### F3. `_preciseTimingApplies()` restates frameTimes()' trigger condition by hand, and nothing keeps the two in sync

- **Where:** acq4/devices/Camera/Camera.py:831–837, 839–850; compare 1057–1060
- **Scope:** in-diff
- **Problem:** The docstring says the method is "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel". It does this by copying the condition (`triggerMode != "Normal" or triggerProtocol`, plus exposure being recorded) instead of sharing it. `_computeFrameTimes` still tests its own inverted copy of the condition, and checks `daqResult.hasColumn("exposure")` instead of `bufferedChannels`. If someone edits the frameTimes branch, for example to fill in the "Can we make a good guess…" `pass` case for Normal trigger mode, the settle count and `settleSpecs()` will silently describe a timing source that is no longer used.
- **Importance:** 3. The two copies of the logic depend on each other but are far apart, and only a docstring claim links them.
- **Action:** fix
- **Solutions:**
  - **F3.1** Have `_computeFrameTimes` branch on `self._task._preciseTimingApplies()`, so there is one definition of the condition.

### F4. Partial updates are dropped silently when either lock is busy

- **Where:** acq4/devices/Camera/Camera.py:793–816 (non-blocking `_partialLock.acquire` at 801), 933–946 (`tryLock` at 935)
- **Scope:** in-diff
- **Problem:** `partialResult()` returns the stale `resultObj` if `_partialLock` is busy. `_updatePartial()` returns without doing anything if a consumer holds `result.lock`, for example a dock in `asMetaArray()` stacking frames. Neither leaves a trace, and the `partialResult` docstring does not mention that it can return without updating. If a consumer takes the lock on every repaint, settlement can stall for the whole run. Meanwhile `settleSpecs()` still reports 0 s delay ("camera timestamps") to the TaskRunner `!` report, so the person debugging a frozen camera dock gets a false all-clear.
- **Importance:** 2. It only matters under contention, but when it happens nothing explains the behaviour.
- **Action:** fix
- **Solutions:**
  - **F4.1** Say in the `partialResult` docstring that the update is skipped while the result is locked by a reader. Optionally, add a rate-limited debug log when an update is skipped.

### F5. Fixed-count acquisitions are detected by duck-typing `peekAtResult` instead of checking `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:809–811; compare 820–821
- **Scope:** in-diff
- **Problem:** `settleSpecs()` checks for a fixed frame count with `self.fixedFrameCount is not None`. `partialResult()` checks for the same thing with `getattr(self._future, "peekAtResult", None)`. The comment ("fixed-count acquisitions deliver their frames only at the end") is the only link between them. A reader has to know that `asynch(...)` futures lack `peekAtResult`. Any other future without that method, such as one renamed in a refactor, would also silently report zero frames forever, with no error.
- **Importance:** 2. The fix is easy and makes the condition say what it means.
- **Action:** fix
- **Solutions:**
  - **F5.1** Use `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`, and drop the comment.

### F6. `info()['preciseTiming']` on a running result reads False until frameTimes() is recomputed

- **Where:** acq4/devices/Camera/Camera.py:967–977, 921–925 (`_clearCaches`), 933–946
- **Scope:** in-diff
- **Problem:** `preciseTiming` reports the cached `_frameTimesPrecise`. Every partial update resets it to False through `_clearCaches()`. A consumer that calls `result.info()` mid-run, without calling `asMetaArray()`/`frameTimes()` first, sees `preciseTiming: False` even for a triggered acquisition that will have precise times. The updated docstring documents `validFrames` next to it but does not say `preciseTiming` depends on frameTimes() having run, so a reader will treat it as reliable.
- **Importance:** 2. The value is misleading only in the new mid-run use, and an easy fix exists.
- **Action:** fix
- **Solutions:**
  - **F6.1** Have `info()` call `self.frameTimes()` (under `self.lock`) before reading `_frameTimesPrecise`, or document that the flag is valid only after frameTimes().
