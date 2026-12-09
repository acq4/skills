# Review: acq4/devices/Camera/Camera.py (mini-rig..claude/partial-task-results)

Lens: combined (correctness + code health). Scope: Camera.py only.

### F1. Final-frame mismatch silently returns a different object, contradicting "partial result is the final result"

- **Where:** acq4/devices/Camera/Camera.py:775-785 (CameraTask.getResult)
- **Scope:** in-diff
- **Problem:** If the partial frames are not a prefix of the final frames, getResult logs a warning and builds a new CameraTaskResult. Handlers and docks holding the partial object keep a stale, different object. The stated intent says mismatches are loud (logged and raised) rather than yielding a different object, and the DAQ side does that. The camera path does the opposite, so the failure is invisible to consumers.
- **Importance:** 3 — an inconsistency in the contract that only matters when the prefix check fails, but it is silent when it does.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Raise after logging, as the DAQ result does.
  - **F1.2** Keep the fallback, but record it in the result info and the task's partialResultErrors so it is visible.

### F2. `_ExposureEdges` documents an off-edge rule that frameTimes() does not use, and the settle condition duplicates frameTimes() logic

- **Where:** Camera.py:865-908 (_ExposureEdges docstring, update), 825-835 (_preciseTimingApplies), 1030-1090 (_computeFrameTimes)
- **Scope:** in-diff
- **Problem:** The docstring says it uses frameTimes()' edge rule, with an off-edge being a drop of more than 0.5. frameTimes() finds off times with `exd < 0.5`, which is every non-rising sample. The new code uses `< -0.5`. The docstring is false. The on-edge rule does match, and settled frame times depend only on on-edges, so I found no wrong value. `_preciseTimingApplies` also re-states the "triggered and exposure present" test that frameTimes() holds inline, so the two can drift apart. For example, `bufferedChannels` membership is checked in one place and `hasColumn` in the other, and frameTimes() additionally requires at least one on-edge.
- **Importance:** 3 — a false comment about a settlement invariant, plus duplicated decision logic guarding "settled means final".
- **Action:** fix
- **Solutions:**
  - **F2.1** Correct the docstring to say off-edges are a conservative "pulse complete" marker, not frameTimes()' rule.
  - **F2.2** Have _computeFrameTimes call `task._preciseTimingApplies()`, so one predicate decides both the timing and the settle count.

### F3. Fixed-count camera results duck-type the future with getattr

- **Where:** Camera.py:808-812 (partialResult), 812-840 (settleSpecs)
- **Scope:** in-diff
- **Problem:** `getattr(self._future, "peekAtResult", None)` works around the asynch() future of a fixed-count acquisition, which has no peek. The same knowledge is already encoded as `fixedFrameCount is not None` in settleSpecs. A future without peekAtResult is a silent "no frames" instead of an explicit branch.
- **Importance:** 2 — works, but hides intent.
- **Action:** fix
- **Solutions:**
  - **F3.1** Branch on `self.fixedFrameCount is not None` and use `[]` there, with no getattr.

### F4. Partial results with zero frames carry no validFrames

- **Where:** Camera.py:960-972 (CameraTaskResult.info)
- **Scope:** in-diff
- **Problem:** info() returns {} when there are no frames, so an early partial, or a task with no frames, lacks the `validFrames` metadata the intent says every result records. Consumers must special-case a missing key.
- **Importance:** 2 — minor inconsistency; the key is absent only when the count is zero.
- **Action:** fix
- **Solutions:**
  - **F4.1** Return `{"validFrames": 0}` when there are no frames, if existing callers tolerate a non-empty dict.

### F5. _updatePartial skips silently when the result lock is held

- **Where:** Camera.py:935-948
- **Scope:** in-diff
- **Problem:** `tryLock` failure drops that update. It self-heals on the next chunk, because the length comparison is recomputed. But the last partial before the DAQ finishes can be skipped, so the final settled count a consumer sees may lag. The cost is a harmless lag, and it is not mentioned anywhere.
- **Importance:** 1 — noting it only.
- **Action:** ignore
- **Solutions:**
  - **F5.1** None needed.
