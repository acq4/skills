# Simplicity review: acq4/devices/Camera/Camera.py (mini-rig 175c16b..claude/partial-task-results 8fe76c6)

Lens: simplicity (assumes the change works). I read the head file, `acq4/util/partial_results.py`, `DAQGenericTask.partialResult/getResult`, `FrameAcquisitionFuture.peekAtResult`, and the test usages of `CameraTaskResult(...)`. Nothing in the worktree was modified. One `git checkout` I attempted was denied and did not run.

### F1. Completion is stored twice, and `getResult` builds the result three different ways

- **Where:** acq4/devices/Camera/Camera.py:629-630, 766-791, 799-805, 919-923 (`complete=` constructor flag)
- **Scope:** in-diff
- **Problem:** `CameraTask._resultComplete` mirrors `resultObj.isComplete()`, which `SettlementMixin` already provides. The two can disagree, and `partialResult` checks the flag twice (before and after taking the lock) to cope with that. `getResult` has three outcomes: no partial exists and a complete object is built; a partial exists and `_finish` runs; the partial is not a prefix and a new object is built. The `complete=True/False` constructor flag exists only to serve the first and third branches.
- **Importance:** 3 — extra state and branches in the code that carries the "partial is the final object" invariant, which is where a reader most needs a single path
- **Action:** fix
- **Solutions:**
  - **F1.1** Drop `_resultComplete` and test `self.resultObj is not None and self.resultObj.isComplete()`. Put it in one small helper used by `getResult` and `partialResult`.
  - **F1.2** Make the constructor always produce an incomplete result, with no `complete=` parameter. `getResult` then does: if `resultObj is None`, create an empty one; call `_finish(frames, daqResult)`. That removes the first and third branches and the flag. Tests that call `CameraTaskResult(None, frames, None)` (test_camera_partial_results.py:332, test_camera_task_gui.py:119) would need a `_finish` call or a small test helper.

### F2. `_ExposureEdges` re-implements the edge rule from `_computeFrameTimes`, and carries state it could derive

- **Where:** acq4/devices/Camera/Camera.py:865-905 (`_ExposureEdges`), 1020-1040 (`_computeFrameTimes` edge extraction)
- **Scope:** in-diff
- **Problem:**
  - The incremental detector and `_computeFrameTimes` each contain their own exposure-edge rule, and the two now differ. The class docstring says it "uses frameTimes' edge rule", but `frameTimes` finds off-edges with `exd < 0.5` while `_ExposureEdges` uses `exd < -0.5`. A reader has to diff the two by eye to know whether "settled frames" and "final frame times" agree about what a pulse is.
  - `_last` is stored although it is just `data[row, _scanned - 1]`. Storing it forces the `if self._last is None` / `else` split and the `np.concatenate` of a one-element array.
  - `_onEdges` is a growing list of indices that is only ever bisected against `_lastOff`.
- **Importance:** 3 — duplicated rule with a silent discrepancy, plus avoidable state in an already subtle class
- **Action:** fix
- **Solutions:**
  - **F2.1** Pull the edge definition (on-edges, off-edges, `startsHigh` handling) into one module-level function that both `_computeFrameTimes` and `_ExposureEdges` call. Whichever threshold is correct then holds in both places. Raise the discrepancy with the correctness lens or the author.
  - **F2.2** Drop `_last`: scan from `max(self._scanned - 1, 0)`, take `np.diff` of that slice, and offset the indices by one. Both the first-call and later-call branches become the same code, except for the `startsHigh` check when `_scanned == 0`.
  - **F2.3** Optionally keep only two counters (on-edges seen; on-edges that have been followed by an off-edge) instead of the index list, `_lastOff` and `bisect`. This removes the `bisect` import. It needs care for a leading off-edge when `startsHigh` is false.

### F3. Fallback path for "final frames do not extend the partial", and frames replaced rather than appended

- **Where:** acq4/devices/Camera/Camera.py:775-783 (`getResult`), 947-949 (`_isPrefixOf`), 934-946 (`_updatePartial`)
- **Scope:** in-diff
- **Problem:** The frame list handed to `_updatePartial` is a copy of `peekAtResult()`, sliced again with `arrived[:n]`. The result then swaps it in wholesale. Because the list is replaced, `getResult` needs an O(n) identity scan (`_isPrefixOf`), a logged warning, and a fall back to a brand-new object. The `FrameAcquisitionFuture` frame list is append-only, and its stop path drains the queue in order. The fallback is therefore a defensive branch for a case the design says cannot happen, and it quietly breaks the invariant ("the partial is the final object") that the rest of the change builds on. If the case really can happen, it should be loud, as the change says elsewhere ("Loud failures").
- **Importance:** 2 — modest code, but a never-expected branch that weakens the main invariant
- **Action:** fix
- **Solutions:**
  - **F3.1** Make `_updatePartial` and `_finish` extend `self._frames` with `frames[len(self._frames):]`. The prefix property then holds by construction and `_isPrefixOf` and the fallback go away.
  - **F3.2** If a non-prefix result is a genuine possibility, replace the fallback with a raise, matching the "loud failure" policy, instead of silently returning a different object.

### F4. Duck-typed `getattr(self._future, "peekAtResult", None)` where the code already branches on `fixedFrameCount`

- **Where:** acq4/devices/Camera/Camera.py:809-811, 820-822 (`settleSpecs` already branches on `fixedFrameCount`)
- **Scope:** in-diff
- **Problem:** The two kinds of future are known from `self.fixedFrameCount is not None`. The `getattr` with a default hides that, and the comment explaining it is the only link between the two places.
- **Importance:** 2 — a small clarity gain
- **Action:** fix
- **Solutions:**
  - **F4.1** `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`. This reads the same as `settleSpecs` and drops the `getattr` and the extra name.

### F5. `_updatePartial` and `_finish` overlap, and `_updatePartial` tracks `changed` by hand

- **Where:** acq4/devices/Camera/Camera.py:933-960
- **Scope:** in-diff
- **Problem:** Both methods set the frames and the DAQ result, clear the caches, and call `_setSettled("frames", ...)`. `_updatePartial` adds a `changed` flag, two separate change tests (`daqResult is not self._daqResult`, `len(frames) > len(self._frames)`) and a `tryLock` that silently skips the update when `frameTimes()` holds the lock. A skipped update is another "may not have updated" state for readers to reason about, on top of the settled counts. Clearing caches unconditionally is cheap (four attribute resets), and `_setSettled` is idempotent for an equal count.
- **Importance:** 2 — worth doing only if the lock handling is also simplified
- **Action:** fix
- **Solutions:**
  - **F5.1** Merge them into one `_update(frames, daqResult, complete=False)` that takes the lock, sets both fields, clears caches, sets the settled count, and calls `_setComplete()` if `complete`. This removes the `changed` bookkeeping.
  - **F5.2** If the reader thread must not block on `frameTimes()`, keep the `tryLock` skip. State that reason in one line, because it is the only thing that makes this method different from `_finish`.

### F6. Two locks plus a double-checked flag around the partial path

- **Where:** acq4/devices/Camera/Camera.py:631 (`_partialLock`), 796-816, 774-786
- **Scope:** in-diff
- **Problem:** `partialResult` uses a non-blocking acquire of `_partialLock`, re-tests `_resultComplete` after acquiring it, and returns `self.resultObj` on every early exit. `CameraTaskResult` also has its own recursive `lock`. That is three layers (flag, `_partialLock`, result lock) for state that is written by one reader thread at a time (Manager serializes handlers) and then finished by `getResult`. If `getResult` can only run after every reader that calls `partialResult` has been joined, the lock and the double check are unnecessary. They would be needed only if another device's reader thread can call `CameraTask.partialResult` while `getResult` runs. Manager calls every device's `partialResult` from whichever DAQ reader fires, and `CameraTask.stop` joins only its own DAQ readers, so that case may be real. I did not confirm the ordering in `Manager.Task.stop`/`getResult`.
- **Importance:** 2 — can only be judged against the ordering guarantee between `Manager.Task.stop()`, reader joins and `getResult()`
- **Action:** ask_human
- **Solutions:**
  - **F6.1** If `Manager.Task` guarantees all readers are joined before any `getResult`, remove `_partialLock` and the double check.
  - **F6.2** If it does not, keep the lock, but state the invariant in the `_partialLock` comment. Once F1.1 is done, the second `_resultComplete` test is the only remaining redundancy.

### Considered and left out

- Splitting `frameTimes` into `frameTimes` plus `_computeFrameTimes` re-indents about 20 lines, which makes the diff noisy. It is needed so the cache clearing in the result updates is serialized with the computation, so I am not raising it.
- `_preciseTimingApplies` is used by both `settleSpecs` and `_settledFrameCount`. The sharing is appropriate, and the helper clearly names a condition the code already needed.
