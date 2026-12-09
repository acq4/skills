### F1. Exposure edge rule is duplicated between `_ExposureEdges` and `CameraTaskResult._computeFrameTimes`, and the gating logic is tied to it by comment only

- **Where:** acq4/devices/Camera/Camera.py:865–905 (`_ExposureEdges`), :1033–1060 (`_computeFrameTimes`), :822–830 (`_preciseTimingApplies`)
- **Scope:** in-diff
- **Problem:** `frameTimes()` is the authority on which frames have precise times. The change adds a second implementation of its edge detection (int32 diff, +/-0.5 thresholds, `startsHigh` / `triggerProtocol` first-edge special case). It also adds `_preciseTimingApplies()`, which restates the "triggered and exposure channel present" condition from `frameTimes()`. The only link is the docstring "Uses frameTimes()' edge rule". The copies are already not identical. The old code finds off-edges with `exd < 0.5`, which also matches zero diffs. The new code uses `< -0.5`. Anyone changing how frame times are derived (a new trigger mode, a different edge rule) must find and update three places. If they miss one, frames are published as settled with times that later change, which breaks the "settled means final" guarantee. That guarantee is checked only at the end of the run, in `getResult()`.
- **Importance:** 3 — a real coupling hazard, but contained to one file and covered by tests.
- **Action:** fix
- **Solutions:**
  - **F1.1** Move edge detection into one helper (for example an incremental edge scanner) that both `_computeFrameTimes` and `_settledFrameCount` use, and have `_computeFrameTimes` call `_preciseTimingApplies()`.
  - **F1.2** Add a test that asserts that `_ExposureEdges` on-edges equal the on-times `frameTimes()` computes, for a few exposure traces.

### F2. `CameraTask` keeps lock-and-state machinery for partials that mirrors `DAQGenericTask` and `CameraTaskResult`

- **Where:** acq4/devices/Camera/Camera.py:629–632, 762–790 (`getResult`), 793–815 (`partialResult`), 921–960 (`_updatePartial`, `_finish`, `_isPrefixOf`)
- **Scope:** in-diff
- **Problem:** Three pieces of synchronisation guard one result object: `_partialLock` and `_resultComplete` on the task, and `lock.tryLock()` on the result. `partialResult()` uses a non-blocking acquire and returns whatever `resultObj` currently is when it loses. `_updatePartial` silently skips an update when `lock` is held. Either skip makes a chunk's update disappear without trace, and the next chunk has to cover for it. `getResult()` takes `_partialLock` and then the result lock, so the order is fixed but only implicit. The task decides whether the result is complete (`_resultComplete`), while the result also tracks completeness (`isComplete()`), so there are two sources of truth. Whoever changes the thread model has to reason about both locks, the two completeness flags and the silent-skip paths together.
- **Importance:** 3 — works, but is hard to change safely.
- **Action:** log_friction
- **Solutions:**
  - **F2.1** Drop `_resultComplete` and use `resultObj.isComplete()`.
  - **F2.2** Give the result the only lock, and let `partialResult` call a single `result._advance(frames, daqResult)` method.

### F3. Camera code depends on the optional `peekAtResult` method of the frame future by `getattr`

- **Where:** acq4/devices/Camera/Camera.py:809–811
- **Scope:** in-diff
- **Problem:** `CameraTask` reaches into the acquisition future's internals with `getattr(self._future, "peekAtResult", None)`. Fixed-count futures lack it. The only other caller is the mock camera, whose comment says it is "not exact". The method's contract (are the frames returned stable and in order, and do they extend the previous peek?) is documented nowhere. `_isPrefixOf` exists to verify that assumption at the end. A change to the future (for example one that reorders or drops frames) would show up only as a logged warning and a new result object. For consumers, the object identity promise then breaks.
- **Importance:** 2 — a minor interface-looseness issue.
- **Action:** log_friction
- **Solutions:**
  - **F3.1** Give the future class a real "frames so far" method and document that it returns an append-only prefix, with fixed-count futures returning `[]`.

### F4. Camera result knows task internals

- **Where:** acq4/devices/Camera/Camera.py:1045, 1057–1059
- **Scope:** in-diff
- **Problem:** `CameraTaskResult` reads `self._task.camCmd` directly in `_computeFrameTimes`, while `CameraTask` now re-derives the same condition in `_preciseTimingApplies()`. The result is coupled to the task's command dict and holds a task reference only for this. The change adds more reasons to keep the pair together without moving the question to one owner.
- **Importance:** 2 — a pre-existing shape that the change deepens slightly.
- **Action:** ignore
- **Solutions:**
  - **F4.1** Resolved by F1.1: ask the task (`task._preciseTimingApplies()`) rather than re-reading `camCmd`.
