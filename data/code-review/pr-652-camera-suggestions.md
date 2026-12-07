# ACQ4 PR 652 Camera.py: every suggestion from every review run

Fill in each `Verdict:` with good / bad / meh, and add a reason when it's not obvious.

## Where the suggestions come from

**Our runs.** The first letter is the reviewer, the second the lens, the digit the round.
- **Reviewers:** C = Claude, X = Codex, CP = Copilot.
- **Lenses:** C = correctness, H = code health.
- **Rounds:** 1 = original skill; 2 = premise, concurrency and intent edits; 3 = the performance-estimate edit, which only Codex correctness was re-run with.

**Your coworker's runs (B1–B6).** The numbering is from his summary.
- **B1:** Fable, medium effort, with the A/B note. Only his summary is available for this one.
- **B2:** Fable, medium effort. His "Fable review" file.
- **B3:** Opus, medium effort, with the A/B note. His "Opus review" file.
- **B4:** Opus, medium effort.
- **B5:** Sonnet, low effort.
- **B6:** Sonnet, medium effort, with the A/B note.

**Check** is what I found when I verified the claim against the PR head. Blank means I haven't verified it.

Each item ends with a folded **Reviewer text** block that quotes what each source said about it.
- B2 and B3 are quoted from his review files, and B1, B4, B5 and B6 from his summary, because their originals weren't available. A summary-table row that covers several runs is quoted once, labelled with those runs.
- Our runs are quoted from the reports as they were delivered.
- A source that made several points is quoted only for the part relevant to the item.

Each suggestion has a **Recommended action** field, separate from its verdict.
Leave both blank for a human to annotate. Possible action categories are:

- **Immediate agent correction:** huge to medium gains, little outside impact.
- **Human review and intervention:** huge to large gains, significant impact outside the PR's scope.
- **Recommend ignoring:** low gains.
- **Recommend logging in architectural friction document:** anything else.

---

## A. Same-object contract and result lifecycle

1. **When the final frames don't extend the partial, raise instead of returning a new object.** ([Camera.py:777](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R777))
   - Recommended action: immediate agent correction
   - Sources: CP, CC1, CH1, XC1, CC2, CH2, XC2, XC3, B1–B6
   - Check: confirmed. `ResultAccumulator._fail` raises in the same situation.
   - Verdict: good

   <details><summary>Reviewer text</summary>

   **CP:**
   > When the final frames fail the prefix check, this branch returns a different result object after only a warning. Consumers retaining the published partial are left with an object that never becomes complete, violating the partial/final identity contract. Log an error and raise instead, preserve camera restoration with `finally`, and update the mismatch test to expect failure.

   **CC1** (medium):
   > **1. Camera.py ~777–782 (`getResult`) — bug: a prefix mismatch hands back a different object, which the PR description says won't happen.**
   > - If the final frames don't extend the partial's frames, `getResult()` logs a warning and builds a new `CameraTaskResult`.
   > - The object that partial-result handlers and `CameraTaskGui.handlePartialResult` already hold stays at `isComplete() == False` forever, with stale frames.
   > - The PR description and `ResultAccumulator._finish` both promise "logs and raises instead of returning a different object". The DAQ side raises `RuntimeError` here; the camera side quietly swaps objects, and a test (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`) locks that in.
   > - `FrameAcquisitionFuture` only appends, so this is unlikely in practice. But the guard exists to make broken invariants loud, and this one is silent and leaves old holders stuck.
   > - Fix: log an error and raise `RuntimeError`, as `ResultAccumulator._fail` does, and update the test. If replacing the object is really the intended behavior, change the PR description instead.

   **CH1** (medium, part of finding 1):
   > When settled data disagrees with final data, it logs, then calls `_fail`, which raises.
   > - Camera rebuilds the same machinery inline, split across `CameraTask` and the private methods of `CameraTaskResult`. When the data disagrees it does the opposite: it logs a warning and quietly returns a different object (lines 776-778).
   > - The PR description states the rule as "getResult() logs and raises instead of returning a different object". `Device.partialResult`'s docstring promises "the object getResult() will return". Camera breaks both.

   **XC1** (high):
   > **Bug — finalization violates the live-result identity contract**
   > If final frames differ from the published prefix, `getResult()` logs a warning and returns a new `CameraTaskResult`. Consumers retaining the partial object are left with an incomplete, stale result, contradicting both the method contract and PR requirement to fail loudly.
   > Suggested fix: log an error and raise `RuntimeError` without replacing the published object. Update `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` to expect that failure.

   **CC2** (low):
   > **2. Camera.py ~782–785: on a prefix mismatch, getResult returns a different object instead of raising (bug, contract)**
   > - The PR's "Loud failures" section says `getResult()` "logs and raises instead of returning a different object". The camera path logs a warning and returns a new `CameraTaskResult`.
   > - Consumers holding the partial object never see it become complete, and an id-keyed consumer like `CameraTaskGui._liveImageKey` is left with the old one.
   > - It is hard to reach with the real future. `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` locks the behaviour in.
   > - Fix: either log an error and raise `RuntimeError` like `ResultAccumulator._fail`, or change the PR description.

   **CH2** (medium):
   > **3. Camera breaks the PR's own "loud failure" contract** (premise / architecture).
   > - **What it does:** the PR description and `ResultAccumulator.getResult` (`DAQGeneric/resultAccumulator.py`, `_fail`) both say a final result that disagrees with the published partial is logged and raised, never swapped for a different object. Camera instead logs a warning and returns a new object; the test at about line 310 asserts `final is not partial`.
   > - **Cost:** consumers holding the partial object (docks, analysis modules) can't rely on the identity guarantee for cameras. Each device type now has its own failure contract, so future device authors have no one rule to copy.
   > - **Suggested change:** raise like `ResultAccumulator._fail` does, or explicitly relax the contract for every device. If the swap approach in item 2 is adopted, the prefix check reduces to the `_isPrefixOf` comparison right before `_finish`.

   **XC2** (high):
   > If final frames do not extend the published prefix, `getResult()` silently creates a different `CameraTaskResult`. Consumers retain the original, permanently incomplete object, violating the central guarantee that partial and final results are identical. The test at `test_camera_partial_results.py:310` currently enshrines this failure behavior.
   > **Fix:** log and raise `RuntimeError`, as `ResultAccumulator` does for inconsistent settled data, or enforce the append-only future invariant. Update the test to expect a loud failure.

   **XC3** (medium):
   > When final frames do not extend the published partial prefix, `getResult()` returns a new object. Consumers retain the original, permanently incomplete object, breaking the central guarantee that the partial result is the final result. It also converts settled-data corruption into only a warning. The test at `test_camera_partial_results.py:310` explicitly enshrines this incorrect fallback.
   > **Suggested fix:** log an error and raise rather than replace the result. Update the test to require failure and verify the published object remains unchanged.

   **B1–B6** (summary row, "all 6"):
   > The _isPrefixOf check can't fail, and its warn-and-return-a-new-object fallback contradicts the PR's own "loud failures" rule; raise or delete it

   **B2:**
   > _isPrefixOf and the "returning a new object" fallback (777–779) guard a case that can't occur. Partial frames are a slice of the future's append-only _frames, and the final value is that same list; fixed-count partials are []. It also only warns and swaps the object, where the DAQ path raises. I would delete it, or make it an assertion.

   **B3:**
   > A fallback in getResult() that logs a warning and returns a new object. That breaks the rule anyway, and it contradicts the PR's "loud failures" policy: the DAQ side raises in the same situation.
   >
   > If you'd rather keep identity everywhere for uniformity, at least delete _resultComplete and make the _isPrefixOf failure raise, matching ResultAccumulator.

   </details>

2. **Delete the prefix check entirely, or make it an assertion.** The future only ever appends, so the check can't fail. ([Camera.py:949](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R949))
   - Recommended action: immediate agent correction
   - Sources: B2, and "raise or delete" across B1–B6
   - Check: plausible. Claude correctness confirmed the future only appends.
   - Verdict: good

   <details><summary>Reviewer text</summary>

   **B2:**
   > _isPrefixOf and the "returning a new object" fallback (777–779) guard a case that can't occur. Partial frames are a slice of the future's append-only _frames, and the final value is that same list; fixed-count partials are []. It also only warns and swaps the object, where the DAQ path raises. I would delete it, or make it an assertion.

   **B1–B6** (summary row, "all 6"):
   > The _isPrefixOf check can't fail, and its warn-and-return-a-new-object fallback contradicts the PR's own "loud failures" rule; raise or delete it

   **CC1** (supporting, from finding 1):
   > `FrameAcquisitionFuture` only appends, so this is unlikely in practice. But the guard exists to make broken invariants loud, and this one is silent and leaves old holders stuck.

   **CC2** (supporting, from its summary):
   > **The prefix check holds** for `FrameAcquisitionFuture`, because `_resolveOnStop` and `stopWhen` only append to the same list.

   </details>

3. **Drop same-object identity for cameras; each partial returns a fresh `CameraTaskResult` snapshot.** The dock would dedupe on the settled frame count instead of `id(result)`, and the docstring of `TaskGui.handlePartialResult` would be softened. ([Camera.py:793](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R793))
   - Recommended action: immediate agent correction, though only if considering the whole PR. relative to just Camera.py's changes, this impacts outside code, and so should be raised to a human reviewer.
   - Sources: XH2, CH2 (as one of two options), B3
   - Check: the dock's `_liveImageKey` is the only identity consumer, and it only uses identity to dedupe.
   - Verdict: good, though I would want to see this go even further and suggest a redesign that drops the same-object contract entirely.

   <details><summary>Reviewer text</summary>

   **XH2** (medium, premise):
   > Requiring partial and final results to be the same object turns `CameraTaskResult` into a synchronization subsystem: two locks, skipped updates, prefix reconciliation, mutable completion state, and four caches requiring invalidation. Every future result accessor must now participate correctly in that protocol.
   >
   > The in-repo camera GUI uses identity only to deduplicate repaints, which could instead use a task/run generation plus settled-frame count.
   >
   > **Suggested change:** allow camera partials to be immutable snapshots and let `getResult()` construct the final result normally. Keep same-object semantics only for result types such as preallocated DAQ arrays where it provides material value.

   **CH2** (premise section):
   > "The partial result *is* the final result" (same object identity), combined with mutating that object in place under a lock that consumers also hold.
   > - **What it costs in this file:** almost all of the new concurrency machinery: `_partialLock`, `_resultComplete`, the `_updatePartial` try-lock, `_finish`, `_isPrefixOf`, and the new-object fallback.
   > - **Who depends on it:** in the repo, only tests assert identity (`final is res`). Docks and AnalysisModule receive the object through signals each time.
   > - **Relaxing it is an option:** if partials were cheap snapshots with a new object per partial, all of that would go, leaving a plain `CameraTaskResult(self, arrived[:n], daqResult, complete=False)`.
   > - **Recommendation:** if identity is kept for the DAQ side, the reference-swap design in item 2 keeps the guarantee while removing the locks.

   **B3** (point 1):
   > Most of the new code in CameraTaskResult exists to keep one rule: the partial result must be the same object getResult() returns. For the DAQ that rule pays off, because TaskResultArray really is a buffer filled in place. A camera result is a list of Frame references plus caches, so nothing gets filled in place. Keeping the rule costs:
   >
   > - _updatePartial, _finish, _isPrefixOf, _clearCaches, and the complete= constructor flag.
   > - _resultComplete, which only repeats resultObj.isComplete().
   > - Two layers of non-blocking locks: _partialLock.acquire(blocking=False) in the task, then self.lock.tryLock() in _updatePartial. Either one can silently drop an update.
   > - A fallback in getResult() that logs a warning and returns a new object. That breaks the rule anyway, and it contradicts the PR's "loud failures" policy: the DAQ side raises in the same situation.
   >
   > The alternative is for partialResult() to return a fresh CameraTaskResult(self, arrived[:n], daqResult, complete=False) each time. That costs one list slice of references. getResult() then goes back to roughly its original form. The camera dock works with this as long as it dedupes on the settled frame count, not id(result). TaskRunner just passes the objects through. Only the docstring promise in TaskGui.handlePartialResult ("the live object that handleResult() will later receive") would need softening. One side effect: you could probably drop the lock that asArray()/frameTimes() gained, because a snapshot never changes.

   **B3** (coworker's summary):
   > Its headline proposal is to drop the "same object" rule for the camera and return a fresh snapshot on each partial. A frame list isn't filled in place the way a DAQ buffer is, so the rule buys nothing there. This was the most radical idea of the six.

   </details>

4. **Keep identity, but publish by swapping a reference instead of mutating under a lock.** Caches are keyed by frame count, and consumers work on a local snapshot. ([Camera.py:933](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R933))
   - Recommended action: log friction
   - Sources: CH2
   - Check: relies on CPython's GIL making a single reference assignment atomic.
   - Verdict: meh. this notices the right friction, but the suggested change is short-sighted.

   <details><summary>Reviewer text</summary>

   **CH2** (high, finding 2):
   > **2. Four layered locks, flags and skip paths, caused by producer and consumers sharing one mutable object** (architecture).
   > - **Why it exists:** a GUI consumer holding `result.lock` (inside `asMetaArray` or `frameTimes`) blocks `_finish`. `_finish` holds `_partialLock`, so the DAQ reader thread must never block on it. That produces two independent "skip this update" paths and a flag that mirrors `resultObj.isComplete()`.
   > - **Partly redundant:** `Manager.Task` already serializes all `partialResult()` calls (`_partialEmitLock`, `Manager.py` lines 1025 and 1394). So `_partialLock` only arbitrates against `getResult()`.
   > - **Cost:** each new consumer method has to know it must not hold `result.lock` for long. Each new producer path has to reason about two try-locks and a double-checked flag. And "update skipped, not lost" is a timing behaviour the tests now have to pin with threads and events.
   > - **Suggested change:** have the producer publish by swapping references instead of mutating under a shared lock.
   >   - `_updatePartial` does `self._frames = frames[:n]`; under the GIL a single reference assignment is atomic.
   >   - Each lazy cache (`_arr`, `_marr`, `_frameTimes`) is keyed by the frame count it was built from, and consumers work on a local snapshot of `self._frames`.
   >   - Then `_updatePartial` needs no lock and `_finish` is a plain assignment plus `_setComplete()`.
   >   - `_partialLock` can become a short blocking lock or go away, and `_resultComplete` can become `self.resultObj is not None and self.resultObj.isComplete()`.
   >   - That removes both try-lock paths, and `CameraTaskResult.lock` goes back to guarding only cache construction.

   </details>

5. **Move the camera's partial/final logic into a small owner next to `ResultAccumulator`, or into a shared base.** ([Camera.py:764](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R764))
   - Recommended action: log friction
   - Sources: CH1, CH2
   - Verdict: meh. this notices the right friction, but the suggested change is short-sighted.

   <details><summary>Reviewer text</summary>

   **CH1** (medium, finding 1):
   > **1. Camera has its own copy of the "same object, partial then final" logic, and its failure rule is the opposite of the DAQ one (architecture / duplication)**
   > - **Where:** Camera.py:629-631 (`resultObj`, `_resultComplete`, `_partialLock`), 764-791 (`getResult`), 793-814 (`partialResult`), 907-946 (`_updatePartial`, `_isPrefixOf`, `_finish`).
   > - **Problem:** DAQ devices keep this logic in one owner object, `ResultAccumulator` (acq4/devices/DAQGeneric/resultAccumulator.py). It covers the reader-thread lock, the complete flag, and "finish the object partialResult() returned". When settled data disagrees with final data, it logs, then calls `_fail`, which raises.
   > - Camera rebuilds the same machinery inline, split across `CameraTask` and the private methods of `CameraTaskResult`. When the data disagrees it does the opposite: it logs a warning and quietly returns a different object (lines 776-778).
   > - **Cost:** anyone adding partial results to another non-DAQ device has two patterns to copy, with opposite failure rules. Consumers cannot rely on "same object" holding across devices. Fixing a lock or ordering problem in one copy will not fix the other.
   > - **Suggestion:** add a small camera result owner next to `ResultAccumulator` (or a shared base). It would hold the lock, the complete flag, the frame-prefix check and the finish step. Make it fail the same way `ResultAccumulator._fail` does, or write down in `Device.partialResult` why cameras are an exception. `CameraTask` then delegates `partialResult`/`getResult`, as DAQGeneric and MultiClamp do.

   **CH2** (medium, finding 5):
   > **5. `CameraTaskResult` now does two jobs in one class** (architecture).
   > - **What it is:** it is both the accumulator (`_updatePartial`, `_finish`, `_isPrefixOf`, `complete=` constructor flag) and the consumer-facing result. The DAQ side splits these: `ResultAccumulator` owns the state machine and `TaskResultArray` is the published object.
   > - **Cost:** the result class's public surface is mixed with producer-only methods that threads call with lock assumptions. The `complete=True` default means `CameraTaskResult(...)` silently means "final", and the two devices' partial-result code have different shapes to learn.
   > - **Suggested change:** if item 2 is done, the producer side shrinks enough to live entirely in `CameraTask`, and `CameraTaskResult` only exposes settlement. Otherwise, consider a small accumulator next to `CameraTask`, mirroring `ResultAccumulator`.

   </details>

6. **Merge `_updatePartial`, `_finish` and the `complete=` constructor path into one `_update(frames, daq, complete)`.** ([Camera.py:933](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R933))
   - Recommended action: immediate agent correction
   - Sources: CH1 (partly), B1, B2, B4, B5, B6
   - Verdict: good. this stands on its own as a simplification, even if the other suggestions are not adopted.

   <details><summary>Reviewer text</summary>

   **CH1** (low, finding 7):
   > **7. `CameraTaskResult(..., complete=True)` and `_clearCaches` copy existing behaviour (simplicity)**
   > - **Where:** Camera.py:886-905.
   > - **Problem:** the `complete` flag makes the constructor do two jobs (building a finished result or a partial one). `_finish` already does the "mark complete" step. `_clearCaches` repeats the four cache assignments in `__init__`.
   > - **Suggestion:** have `__init__` call `self._clearCaches()`. Construct with `complete=False` everywhere and call `_finish()` for the complete case, so there is one way to finish a result.

   **B2** (point 3):
   > _updatePartial, _finish and the constructor's complete=True branch all do the same thing: set frames, set the DAQ result, clear caches, set the settled count, optionally mark complete. One _update(frames, daqResult, complete=False) covers them. getResult() becomes "create if None, then _update(..., complete=True)".

   **B1, B2, B4, B5, B6** (summary row):
   > Merge _updatePartial, _finish and the complete= constructor path into one method

   </details>

7. **`_resultComplete` duplicates `resultObj.isComplete()`; remove it.** ([Camera.py:630](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R630))
   - Recommended action: immediate agent correction, unless a better design is recommended, such as item 3.
   - Sources: CH2, B1–B6
   - Verdict: meh. this is reasonable to notice, but misses the bigger picture.

   <details><summary>Reviewer text</summary>

   **CH2** (from finding 2's suggested change):
   > `_partialLock` can become a short blocking lock or go away, and `_resultComplete` can become `self.resultObj is not None and self.resultObj.isComplete()`.

   **CH2** (low, finding 9):
   > **9. Duplicate re-check of `_resultComplete`** (simplicity). Location: lines 799 and 804, inside `partialResult`.
   > - **What it is:** `_resultComplete` is checked before and after the try-acquire. It is only needed because of the locking in item 2.
   > - **Suggested change:** it disappears with item 2.

   **B2:**
   > CameraTask._resultComplete duplicates resultObj.isComplete().

   **B3:**
   > _resultComplete, which only repeats resultObj.isComplete().

   **B1–B6** (summary row, "all 6"):
   > _resultComplete duplicates resultObj.isComplete()

   </details>

8. **Create the result object up front in `configure()`.** That removes `complete=` and the `None` branches, and fixes the re-run gap. ([Camera.py:646](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/devices/Camera/Camera.py#L646))
   - Recommended action: immediate agent correction
   - Sources: B4
   - Verdict: good. this is a simple improvement that stands on its own.

   <details><summary>Reviewer text</summary>

   **B4** (coworker's summary):
   > Proposes creating the result object up front in configure(). That one change removes the complete= flag and the resultObj is None branches, and fixes the re-run reset gap.

   </details>

9. **Reset `resultObj`, `_resultComplete` and `_exposureEdges` in `configure()`.** The DAQ side calls `_resultAcc.reset()` there. ([Camera.py:630](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R630))
   - Recommended action: ignore
   - Sources: CC2, B1, B2, B4
   - Check: confirmed. This is partly pre-existing, and latent: callers create a fresh Task each run.
   - Verdict: meh. tasks aren't reused in a way that would trigger this, but this is ugly design that could be improved.

   <details><summary>Reviewer text</summary>

   **CC2** (low, finding 4):
   > **4. Camera.py ~629–632 and `configure`: per-run state is never reset (bug, mostly pre-existing)**
   > - `DAQGenericTask.configure` now calls `_resultAcc.reset()` "for a new run", and `Manager.Task.execute()` supports re-execution: it resets state and re-configures.
   > - `CameraTask` never resets `resultObj`, `_resultComplete` or `_exposureEdges`. A second `execute()` would get run 1's completed result back from both `partialResult()` and `getResult()`, holding run 1's DAQ result while the DAQ side holds run 2's.
   > - The old `if self.resultObj is None` had the same flaw, and every in-tree caller creates a fresh Task, so it is latent.
   > - Fix: reset these three fields in `CameraTask.configure()`.

   **B2** (minor):
   > resultObj, _resultComplete and _exposureEdges aren't reset in configure(), whereas the DAQ side calls _resultAcc.reset(). Not resetting resultObj predates this PR, but the new state inherits it.

   **B1, B2, B4** (summary row):
   > resultObj, _resultComplete and _exposureEdges are never reset in configure(), so a re-executed task returns the old result (partly older than this PR)

   **B4** (coworker's summary):
   > Notes that Manager.Task.execute() can run more than once on the same task.

   </details>

10. **Have `__init__` call `_clearCaches()` instead of repeating the four assignments.** ([Camera.py:927](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R927))
    - Recommended action: n/a
    - Sources: CH1, B4
    - Verdict: bad. explicit declaration of all attrs in `__init__` is preferred. this outweighs the small duplication.

    <details><summary>Reviewer text</summary>

    **CH1** (low, finding 7):
    > `_clearCaches` repeats the four cache assignments in `__init__`.
    > - **Suggestion:** have `__init__` call `self._clearCaches()`.

    **B4** (coworker's summary):
    > __init__ should call _clearCaches() instead of repeating it.

    </details>

11. **The `len(frames) > len(self._frames)` guard is defensive; drop it.** ([Camera.py:940](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R940))
    - Recommended action: immediate agent correction
    - Sources: B4
    - Verdict: good

    <details><summary>Reviewer text</summary>

    **B4** (coworker's summary):
    > Smaller points: the len(frames) > len(self._frames) guard is defensive, and __init__ should call _clearCaches() instead of repeating it.

    </details>

12. **`changed = daqResult is not self._daqResult` is effectively dead.** The DAQ result is the same object after the first partial. ([Camera.py:938](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R938))
    - Recommended action: ignore
    - Sources: CH2, B3, B4, B5
    - Verdict: meh. this is reasonable to notice, but misses the bigger picture.

    <details><summary>Reviewer text</summary>

    **CH2** (low, finding 7):
    > **7. An identity check that is effectively a no-op** (maintainability). Location: `_updatePartial` at line 937, `changed = daqResult is not self._daqResult`.
    > - **What it is:** `DAQGenericTask.partialResult()` returns the same `TaskResultArray`, filled in place, every time. So this is true only on the None-to-object transition.
    > - **Cost:** it reads as if new DAQ data clears the frame-time cache, which it does not. Correctness actually depends on gating (published frames only use settled pulses).
    > - **Suggested change:** drop it, or comment the real invariant.

    **B3:**
    > changed = daqResult is not self._daqResult in _updatePartial only triggers on the first partial. After that, DAQGenericTask.partialResult() returns the same TaskResultArray every time, so only the frame-count check matters. Snapshots (point 1) make this go away.

    **B3, B4, B5** (summary row):
    > changed = daqResult is not self._daqResult is effectively dead

    </details>

13. **Question whether `CameraTaskResult` needs `SettlementMixin` at all.** `settlement()['frames']` always equals `len(frames)`, and nothing outside the tests calls `isComplete()`. ([Camera.py:906](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R906))
    - Recommended action: immediate agent correction
    - Sources: B2
    - Verdict: good

    <details><summary>Reviewer text</summary>

    **B2** (point 5):
    > SettlementMixin on CameraTaskResult: settlement()['frames'] always equals len(result.frames()), so it is a second copy of state kept in sync by three _setSettled calls. Nothing outside tests calls isComplete(), and each dock reads settlement() in a device-specific way. Keeping it is defensible if you want a uniform API for analysis modules; that is your call.

    **B2** (coworker's summary):
    > Questions whether CameraTaskResult needs SettlementMixin at all, since settlement()['frames'] always equals len(frames). It leaves that decision to you.

    </details>

14. **Drop `validFrames` from `info()`.** It always equals `len(frames)`, and it sits in a dict documented as the first frame's info. ([Camera.py:976](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R976))
    - Recommended action: immediate agent correction
    - Sources: B1–B4
    - Verdict: good. moreover, this feature was only added to expose something to be tested, not surface a behavior that is actually useful.

    <details><summary>Reviewer text</summary>

    **B2** (point 5):
    > validFrames in info() (976): it always equals the number of frames, which is the stored array's Time-axis length. It also sits in a dict documented as the first frame's meta-info. The DAQ analogue validSamples is likewise always len(data) today; both are there for a future early-stop feature.

    **B3:**
    > validFrames in info() always equals len(frames), which is already the length of the stored array's Time axis. It's there to mirror the DAQ's validSamples, but for the camera it carries no information. I'd drop it unless the planned early-stop feature needs it.

    **B1–B4** (summary row):
    > validFrames in info() carries no information right now

    </details>

15. **A zero-frame result should return `{"validFrames": 0, ...}` instead of `{}`.** This conflicts with item 14. ([Camera.py:976](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R976))
    - Recommended action: ignore
    - Sources: XC3
    - Verdict: meh. this is reasonable to notice, but misses the bigger picture.

    <details><summary>Reviewer text</summary>

    **XC3** (low):
    > A completed zero-frame acquisition returns `{}` from `info()`, omitting the newly promised `validFrames` metadata. This matters most for aborted or failed camera acquisitions, where consumers need to distinguish a valid empty result. No zero-frame test covers it.
    > **Suggested fix:** return at least `{"preciseTiming": False, "validFrames": 0}` when empty and add a zero-frame completion test.

    </details>

16. **Build the caches only once the result is complete.** That removes the need for `tryLock`. ([Camera.py:927](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R927))
    - Recommended action: immediate agent correction
    - Sources: B1
    - Verdict: meh. this is reasonable to notice, but misses the bigger picture.


    <details><summary>Reviewer text</summary>

    **B1** (coworker's summary):
    > If the caches were built only once the result is complete, the tryLock would go too.

    </details>

## B. Locking and concurrency

17. **The two nested try-and-skip locks: consolidate them, or document their order in one place.** ([Camera.py:801](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R801))
    - Recommended action: immediate agent correction
    - Sources: CH1
    - Verdict: meh. a reasonable improvement, but the suggested change is short-sighted.

    <details><summary>Reviewer text</summary>

    **CH1** (low, finding 6):
    > **6. Two nested locks, one of which silently skips updates (maintainability)**
    > - **Where:** `CameraTask._partialLock` (non-blocking acquire, line 802) wraps `CameraTaskResult.lock` (tryLock skip in `_updatePartial`, line 907).
    > - **Problem:** one partial update has to pass two independent try-and-skip locks. When the second one skips, the new `daqResult` and frames are dropped without any record.
    > - **Cost:** whoever next touches thread safety here has to reason about two lock layers and their order. The skip is invisible when debugging "why didn't my partial update".
    > - **Suggestion:** this goes away if finding 1 is done, with one owner and one lock. Otherwise, document the order in one place, `partialResult`, rather than splitting it between two docstrings.

    </details>

18. **Drop `_partialLock`, because Manager already serializes `partialResult()` and `stop()` joins the reader. Keep the result's `tryLock` so the reader never waits on the GUI.** ([Camera.py:801](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R801))
    - Recommended action: immediate agent correction
    - Sources: B2, B4, CH2 (noted the redundancy)
    - Check: confirmed that `Manager._partialEmitLock` serializes the calls.
    - Verdict: good

    <details><summary>Reviewer text</summary>

    **B2** (point 4):
    > partialResult() is only called from Task._emitPartialResults, which is already serialized. Task.stop() joins every DAQ reader before any getResult() runs. So _partialLock, the non-blocking acquire, and the double-check of _resultComplete only matter if _joinReader times out, which is already a logged failure. A single "result is complete, return it" check covers that case, bar a tiny race.
    >
    > The tryLock in _updatePartial does have a purpose: it keeps the reader thread from blocking while the GUI holds the result lock in asMetaArray(). I would keep that one.

    **B2, B4** (coworker's summary of the locking split):
    > 2 and 4: drop _partialLock but keep the result's tryLock, so the reader thread never waits on the GUI.

    **CH2** (from finding 2):
    > **Partly redundant:** `Manager.Task` already serializes all `partialResult()` calls (`_partialEmitLock`, `Manager.py` lines 1025 and 1394). So `_partialLock` only arbitrates against `getResult()`.

    </details>

19. **Keep only the result's lock.** ([Camera.py:933](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R933))
    - Recommended action: immediate agent correction
    - Sources: B5, B6
    - Verdict: good. it's the correct friction to notice, but the suggested change is short-sighted

    <details><summary>Reviewer text</summary>

    **B5, B6** (coworker's summary of the locking split):
    > 5 and 6: keep the result's lock alone.

    </details>

20. **Remove both locks, through snapshots (item 3) or through upstream fixes.** ([Camera.py:801](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R801))
    - Recommended action: human intervention would be warranted unless we're considering the PR as a whole, in which case immediate agent correction is fine
    - Sources: B3 (snapshots), B1 (upstream)
    - Verdict: good

    <details><summary>Reviewer text</summary>

    **B1, B3** (coworker's summary of the locking split):
    > - 1: both layers could go if the upstream causes were fixed.
    > - 3: its snapshot proposal removes both.

    **B3:**
    > Two layers of non-blocking locks: _partialLock.acquire(blocking=False) in the task, then self.lock.tryLock() in _updatePartial. Either one can silently drop an update.

    **B1–B6** (summary row, "all 6"):
    > The stacked non-blocking locks are more than the threading model needs

    </details>

21. **Upstream: `SuperTask._joinReader` should raise on timeout instead of carrying on.** Then `_partialLock` could go. ([SuperTask review thread](https://github.com/acq4/acq4/pull/652#discussion_r4759273525))
    - Recommended action: human intervention would be warranted unless we're considering the PR as a whole, in which case immediate agent correction is fine
    - Sources: B1, and Copilot's SuperTask thread (outside Camera.py)
    - Verdict: good

    <details><summary>Reviewer text</summary>

    **B1** (coworker's summary):
    > Points at the upstream cause of the locking: SuperTask._joinReader gives up after 5 s and carries on. If a stuck reader raised instead, _partialLock could go.

    **CP** (SuperTask.py thread, outside Camera.py):
    > If a read or chunk handler exceeds the five-second join timeout, `_joinReader()` clears the thread reference and returns while the reader is still alive. `read()` can then access the same buffers, and `stop()` can stop/unreserve the NI tasks before that reader exits. Retain the handle and coordinate timeout handling with final reads, hardware teardown, and reservation release so none proceeds as though the join succeeded.

    </details>

22. **`_finish` should use a bounded `tryLock(timeout)` and raise, as `ResultAccumulator` does.** ([Camera.py:954](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R954))
    - Recommended action: log the friction
    - Sources: CC1, CC2, XC2 (rated high), XC3 (rated high)
    - Check: confirmed that `_finish` waits with no timeout.
    - Verdict: meh. this could be part of prompting someone to notice the bigger picture, but it's not worth doing in isolation.

    <details><summary>Reviewer text</summary>

    **CC1** (low, finding 6):
    > **6. Camera.py ~830 (`_finish`) — bug, minor: `getResult` can wait forever.**
    > - `_finish` takes `result.lock` with a blocking `Mutex.lock()` that never times out, while holding `_partialLock`.
    > - The DAQ side uses `_FINISH_LOCK_TIMEOUT` and raises instead. A consumer that holds `result.lock` for a long time (for example `asMetaArray()` on a big partial) would stall `getResult()` indefinitely.
    > - No current consumer does this: `CameraTaskGui` only calls `frames()` on partials.
    > - Fix: use `self.lock.tryLock(timeout)` and fail loudly, matching `ResultAccumulator`.

    **CC2** (low, finding 3):
    > **3. Camera.py `_finish` (~952): waits on `result.lock` with no timeout (threading)**
    > - It runs while `getResult` holds `_partialLock`, under the Manager's `taskLock`.
    > - Any consumer holding the result lock (for example a slow `asMetaArray()` on the GUI thread) blocks the end of the task indefinitely. The DAQ side gives up after `_FINISH_LOCK_TIMEOUT` and raises.
    > - There is no deadlock today, because no in-tree consumer holds that lock and waits on `taskLock`.
    > - Fix: `tryLock(timeout)` and raise, matching the DAQ side.

    **XC2** (high):
    > Finalization acquires `result.lock` without a timeout. This mutex retries forever, so a stalled GUI/analysis consumer inside `asArray()`, `asMetaArray()`, or `frameTimes()` can hang `getResult()` indefinitely and prevent hardware release. Partial updates deliberately avoid this wait, but finalization does not.
    > **Fix:** use bounded lock acquisition, log, and raise if completion cannot acquire it—matching the two-second failure behavior of `ResultAccumulator`. Add a regression test covering a busy result during finalization.

    **XC3** (high):
    > `_finish()` blocks indefinitely acquiring `self.lock`. A partial-result consumer can hold this lock through `asArray()`, `asMetaArray()`, or `frameTimes()`; if that work stalls, task finalization also stalls permanently. This contradicts the PR’s stated bounded, loud-failure behavior. The existing busy-result test releases the lock before calling `getResult()`, so it does not cover finalization.
    > **Suggested fix:** acquire the result lock with a bounded timeout, log and raise `RuntimeError` on timeout, and add a test that holds the lock while `getResult()` attempts completion.

    </details>

23. **A skipped `tryLock` update leaves no trace; record or log it.** ([Camera.py:933](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R933))
    - Recommended action: log the friction
    - Sources: CH1 (in passing)
    - Verdict: meh. this is reasonable to notice, but misses the bigger picture.

    <details><summary>Reviewer text</summary>

    **CH1** (from finding 6):
    > When the second one skips, the new `daqResult` and frames are dropped without any record.
    > - **Cost:** … The skip is invisible when debugging "why didn't my partial update".

    **B3:**
    > Either one can silently drop an update.

    </details>

24. **The `SettlementMixin` docstring says "from any one thread", which this code contradicts; reword it to "serialized by the producer".** ([partial_results.py](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/util/partial_results.py))
    - Recommended action: immediate agent correction, even though this involves correcting something outside the scope of this review, it's small enough and important enough to do now
    - Sources: CH2
    - Verdict: good

    <details><summary>Reviewer text</summary>

    **CH2** (low, finding 8):
    > **8. A shared docstring the new code contradicts** (maintainability). Location: `acq4/util/partial_results.py`, the `SettlementMixin` docstring.
    > - **What it says:** producers call `_setSettled` and `_setComplete` "from any one thread".
    > - **What happens:** Camera calls them from the reader thread (`_updatePartial`) and from the `getResult` thread (`_finish`). `ResultAccumulator` does the same.
    > - **Suggested change:** reword the docstring to "serialized by the producer".

    </details>

25. **With snapshots, drop the lock that `asArray()` and `frameTimes()` gained.** ([Camera.py:1008](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R1008))
    - Recommended action: immediate agent correction, and it combines well with other suggestions
    - Sources: B3
    - Verdict: good


    <details><summary>Reviewer text</summary>

    **B3:**
    > One side effect: you could probably drop the lock that asArray()/frameTimes() gained, because a snapshot never changes.

    </details>

## C. Exposure edges and frame timing

26. **Extract one shared helper for exposure edges, used by both `frameTimes()` and the settlement count.** ([Camera.py:865](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R865))
    - Recommended action: dragons! we need a high-effort review before working on this. immediate agent action if this was a higher-effort review.
    - Sources: CH1, XH1, CH2, XH2, B1–B6
    - Verdict: good, and that this is dragons territory.

    <details><summary>Reviewer text</summary>

    **CH1** (medium, finding 2):
    > **2. `_ExposureEdges` copies the edge rule from frameTimes(), and its docstring claims a match that isn't there (duplication / maintainability)**
    > - **Where:** Camera.py:865-903, versus `_computeFrameTimes` at roughly lines 1035-1046.
    > - **The claim:** the docstring says it "Uses CameraTaskResult.frameTimes()' edge rule … an off-edge, less by more than 0.5". The code uses `exd < -0.5`.
    > - **What frameTimes() actually does:** it finds off-edges with `exd < 0.5`. That matches every sample that is not a rising edge. The legacy copy in tests/legacy_camera_result.py does the same.
    > - **So:** the two rules already differ, and the comment says they are the same. A later reader will trust the comment. The test helper in test_camera_partial_results.py:36-40 copies the rule a third time, so nothing checks one against the other.
    > - **Cost:** pulse counting is now in three places with two meanings. When someone fixes `exd < 0.5` in frameTimes (it looks like a latent bug), the settled-frame count silently stops agreeing with it, or the other way round.
    > - **Suggestion:** pull out one module-level function, for example `_exposureEdges(ex, startsHigh) -> (onInds, offInds)`. Use it in `_computeFrameTimes` and in the settled-frame count. Then either make the two rules agree on purpose, or say in one place why they differ. Remove the "uses frameTimes()' rule" sentence unless it becomes true.

    **XH1** (medium):
    > `_ExposureEdges` introduces a second implementation of the exposure-edge rules already present in `CameraTaskResult._computeFrameTimes()`. It duplicates conversion, thresholds, and the initial-high special case. The implementations have already drifted: `_ExposureEdges` detects falling edges with `< -0.5`, while `frameTimes()` uses `< 0.5`.
    >
    > Even if current behavior is correct for expected traces, future timing changes must be mirrored in both places; otherwise partial settlement and final frame timing can interpret the same signal differently.
    >
    > **Suggested change:** Extract one exposure-edge parser returning on/off indices. Use it both for incremental pulse tracking and final frame-time calculation.

    **CH2** (high, finding 1):
    > **1. A second, hand-written copy of the exposure edge-detection rule, and it already disagrees with the first** (duplication / maintainability).
    > - **What it is:** "settled" for frames is defined by an incremental re-implementation of the pulse detection inside `_computeFrameTimes`. That function is what actually produces the published times.
    > - **It already disagrees:** the class docstring says it "uses CameraTaskResult.frameTimes()' edge rule". But `frameTimes` detects off-edges with `exd < 0.5` (line 1048), while `_ExposureEdges` uses `exd < -0.5`.
    > - **It adds a new rule:** in `frameTimes`, off-edges only feed `txLen` and `expLen`, which are computed and never used (lines 1052-1055). So "an on-edge followed by an off-edge" is a rule `frameTimes` does not have.
    > - **Cost:** anyone who changes how frame times come from the exposure trace has to find and update a second, stateful, incremental version of the same rule. If they miss it, "settled means final" breaks without any error. The new tests lock this in (for example, "garbage in already-examined samples must not matter"). The docstring also leads readers to think the two match.
    > - **Suggested change:**
    >   - Pull one pure helper out of `_computeFrameTimes`, something like `_exposureOnIndices(ex, startsHigh) -> ndarray`.
    >   - Use it in `frameTimes`.
    >   - Use it in `_settledFrameCount` on the settled prefix: `n = min(nArrived, len(_exposureOnIndices(expose[:nSettled], ...)))`. Hold back one edge if the off-edge requirement is really wanted, and state that as its own rule.
    >   - Delete `_ExposureEdges`, `_exposureEdges`, and the `bisect` import.
    >   - Rescanning about 10^5 int32 samples per 50 ms partial is cheap. That trades about 45 lines of incremental state for about 5.

    **XH2** (medium):
    > `_ExposureEdges` independently reimplements the exposure-edge interpretation already in `CameraTaskResult._computeFrameTimes()`. These are supposed to define the same timing rule, but already use different falling-edge expressions (`< -0.5` versus `< 0.5`). Future timing changes must be coordinated across both implementations or “settled” frames can follow a different definition from final frame timing.
    >
    > **Suggested change:** Extract one exposure-pulse parser that owns rising/falling edges and initial-high handling. Let it accept incremental samples, expose complete-pulse counts, and provide the same edge indices to `_computeFrameTimes()`.

    **B2** (point 1):
    > Suggested shape: delete the dead offTimes/txLen/expLen code in frameTimes(), and extract one helper, e.g. exposureOnsets(ex, startsHigh), returning on-edge sample indices. frameTimes() and the partial path both call it; the partial path passes row[:nSettled].

    **B3** (point 2):
    > Not DRY. The edge rule is written once in frameTimes() and again in _ExposureEdges. Pull out one helper, e.g. _exposureOnEdges(ex, startsHigh), and use it in both places.

    **B1–B6** (summary row, "all 6"):
    > _ExposureEdges re-implements the edge rule from frameTimes(), and its docstring is wrong: off-edges use < -0.5 in the new class but < 0.5 in frameTimes()

    </details>

27. **Make it stateless: rescan the settled prefix on each partial.** About 100k samples takes roughly 0.1 ms. ([Camera.py:865](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R865))
    - Recommended action: log the friction
    - Sources: CH1, CH2, B2–B6
    - Verdict: meh. this is good to surface and discuss its tradeoffs, but the performance cost is in a critical path.

    <details><summary>Reviewer text</summary>
    
    **CH1** (medium, finding 3):
    > **3. The incremental `_ExposureEdges` class is more machinery than the problem needs (simplicity)**
    > - **Where:** Camera.py:865-903, 836-849.
    > - **Problem:** the class carries `_scanned`, `_last`, two different `base` offsets for the first call and later calls, `_lastOff`, and a `bisect` over an ever-growing list. It exists so each partial update only scans the new samples.
    > - **Alternative:** the settled exposure prefix is already in memory. Running the shared helper from finding 2 on `data[row, :nSettled]` and counting on-edges that come before the last off-edge is about four lines and has no state carried between calls.
    > - **Cost:** the stateful version is the hardest part of this diff to check by eye. The first-call/later-call split is easy to get wrong when the rule changes. It also adds per-task state (`self._exposureEdges`, caching a row index) that has to stay in step with the DAQ result layout.
    > - **Suggestion:** replace it with a stateless call to the shared helper. Bring back incremental scanning only if profiling shows it matters. It also removes the `bisect` import and the `_exposureEdges` attribute.

    **CH2** (from finding 1):
    > Delete `_ExposureEdges`, `_exposureEdges`, and the `bisect` import.
    > Rescanning about 10^5 int32 samples per 50 ms partial is cheap. That trades about 45 lines of incremental state for about 5.

    **B2** (point 1):
    > Incremental state is optional. Rescanning the settled prefix each chunk is a diff over at most a few hundred thousand samples. If you want it incremental, it is a running count plus a scan offset, not a class.

    **B3** (point 2):
    > Incremental scanning is premature. A 10 s exposure row at 10 kHz is 100k samples, and one np.diff over it takes about 0.1 ms. Recomputing over the settled prefix on every partial is trivial. That removes the class, bisect, the _last/_scanned state and the _exposureEdges attribute.

    **B2–B6** (summary row):
    > Replace the incremental class with one shared pure helper that rescans the settled prefix, since that costs only µs–ms

    </details>

28. **Keep it incremental, but as a running count plus a scan offset rather than a class.** ([Camera.py:865](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R865))
    - Recommended action:
    - Sources: B1, B2
    - Verdict:

    <details><summary>Reviewer text</summary>

    **B2** (point 1):
    > If you want it incremental, it is a running count plus a scan offset, not a class.

    **B1** (summary row note):
    > (1 keeps it incremental but cuts it to a running count)

    </details>

29. **Settle frames on on-edges only; off-edges don't need tracking.** This also cuts the lag that `settleSpecs` reports. ([Camera.py:901](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R901))
    - Recommended action: immediate agent correction, but this is a critical code path, so would require high-effort review
    - Sources: XC2, B1–B4
    - Check: plausible. `frameTimes()` uses only `onTimes` for frames that have a pulse.
    - Verdict: good

    <details><summary>Reviewer text</summary>

    **XC2** (medium):
    > The frame `SettleSpec` copies only the exposure channel’s processing delay, but frames are withheld until `_ExposureEdges.completePulses()` sees the subsequent falling edge. Consequently, declared frame lag omits the exposure-pulse duration and TaskRunner reports an optimistic expected lag.
    > **Fix:** either settle a frame once its rising edge is settled—its final timing uses that edge—or include the exposure duration in the frame delay. Add a long-exposure test that checks the declaration against actual settlement.

    **B2** (point 1):
    > Frame times depend only on on-edges.

    **B3** (point 2):
    > Waiting for off-edges looks unnecessary. frameTimes() sets times[i] = onTimes[i]. Once on-edge i falls inside the settled samples, frame i's time is final. So min(nArrived, number of on-edges in the settled prefix) should be enough, and off-edges don't need tracking at all. Unless there's a reason I'm missing, this shrinks _settledFrameCount to a few lines.

    **B1–B4** (summary row):
    > Only on-edges matter for frame times, so off-edges don't need tracking

    **B5** (coworker's summary, the dissent):
    > Its proposed settled count, searchsorted(onIdx, offIdx[-1]), still waits for off-edges, which runs 1–4 argued is unnecessary.

    </details>

30. **Delete the dead `offTimes`/`txLen`/`expLen` block in `frameTimes()`.** ([Camera.py:1048–1055](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/devices/Camera/Camera.py#L1048-L1055))
    - Recommended action: immediate agent correction, but this is untested critical code path, so would require high-effort review
    - Sources: CH2 (noted it), B1–B4
    - Check: confirmed. Those values are computed and never used.
    - Verdict: good

    <details><summary>Reviewer text</summary>

    **CH2** (from finding 1):
    > in `frameTimes`, off-edges only feed `txLen` and `expLen`, which are computed and never used (lines 1052-1055).

    **B2** (point 1):
    > frameTimes() finds off-edges with exd < 0.5 (an old bug: that matches every non-rising sample), and offTimes only feeds txLen/expLen, which are never used. … delete the dead offTimes/txLen/expLen code in frameTimes()

    **B3** (point 2):
    > In frameTimes(), offTimes only feeds txLen and expLen, and those are never used. That whole block is dead code and could be deleted while you're there.

    **B1–B4** (summary row; "6 calls it a bug; 5 only calls it a mismatch"):
    > The < 0.5 in frameTimes() is an old bug; offTimes only feeds txLen/expLen, which are never used, so that block can be deleted

    </details>

31. **Fix `< 0.5` to `< -0.5` in `frameTimes()` as a separate change.** It changes final results. ([Camera.py:1048](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/devices/Camera/Camera.py#L1048))
    - Recommended action:
    - Sources: B6
    - Verdict: bad. the correct fix is to do 30

    <details><summary>Reviewer text</summary>

    **B6** (coworker's summary):
    > Suggests fixing < 0.5 to < -0.5 as a separate change, because it changes final results. Every other run that addressed it would delete that code instead.

    </details>

32. **Fix the `_ExposureEdges` docstring, which claims it uses the same rule as `frameTimes()`.** ([Camera.py:865](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R865))
    - Recommended action:
    - Sources: CH1, XH1, CH2, XH2, B1–B6
    - Verdict:

    <details><summary>Reviewer text</summary>

    **CH1** (from finding 2):
    > Remove the "uses frameTimes()' rule" sentence unless it becomes true.

    **CH2** (from finding 1):
    > The docstring also leads readers to think the two match.

    **XH1 / XH2:** covered as part of the duplication findings quoted under item 26.

    **B2** (point 1):
    > It doesn't mirror frameTimes() as its docstring claims.

    **B3** (point 2):
    > The docstring is wrong. It says it uses frameTimes()' edge rule, but frameTimes() finds off-edges with exd < 0.5. That's a pre-existing bug: it matches every sample that isn't a rising edge. _ExposureEdges uses < -0.5, so the two differ.

    **B1–B6** (summary row, "all 6"):
    > _ExposureEdges re-implements the edge rule from frameTimes(), and its docstring is wrong

    </details>

33. **Pass only the settled prefix to the partial `frameTimes()`.** Today it scans the unsettled zeros too, which is correct only because zeros can't make an on-edge. ([Camera.py:1030](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R1030))
    - Recommended action:
    - Sources: B2
    - Verdict:

    <details><summary>Reviewer text</summary>

    **B2** (point 1):
    > A side benefit: partial frameTimes() currently runs over the whole exposure row, including the unsettled zeros. That is only correct because zeros can't create an on-edge. Passing the settled prefix makes it explicit.

    </details>

34. **Ask whether partial frames need final timestamps at all.** The dock never reads the times, so "settled" could just mean "arrived". ([Camera.py:839](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R839))
    - Recommended action:
    - Sources: B1
    - Verdict:

    <details><summary>Reviewer text</summary>

    **B1** (coworker's summary):
    > Asks the bigger question: do partial frames need final timestamps at all? The only consumer, the camera dock, never reads times. If "settled" just meant "arrived", most of the machinery would disappear.

    </details>

35. **`framePeriod` divides 0 by 0 on early partials; compute it only when it's used.** ([Camera.py:1077](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/devices/Camera/Camera.py#L1077))
    - Recommended action:
    - Sources: CC1
    - Check: confirmed.
    - Verdict:

    <details><summary>Reviewer text</summary>

    **CC1** (low, finding 4):
    > **4. Camera.py `_computeFrameTimes` (precise branch) — bug: noisy warnings on early partials.**
    > - With one settled frame and one on-edge (a common first partial), `framePeriod = (times[-1]-times[0])/(len(times)-1)` divides 0 by 0.
    > - My probe saw "invalid value encountered in scalar divide" twice plus "Mean of empty slice". That path used to run only on final results with one frame; now `CameraTaskGui`/`frameTimes` callers can hit it on every early partial.
    > - The new tests hide this with an autouse fixture that suppresses `RuntimeWarning`.
    > - Fix: only compute `framePeriod` when `len(times) > len(onTimes)`, i.e. when it is actually used.

    </details>

36. **Missing test: partial frame times against the final ones when the DAQ time axis is rebuilt at finish.** ([Camera.py:1008](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R1008))
    - Recommended action:
    - Sources: CC1
    - Check: plausible; not verified.
    - Verdict:


    <details><summary>Reviewer text</summary>

    **CC1** (medium, finding 2):
    > **2. Missing test — partial frame times against the real DAQ result.**
    > - `test_partial_frame_times_are_final_times` uses `SyntheticDaq`, whose `getResult()` never replaces `_info`.
    > - In real runs, `ResultAccumulator._finish` swaps the time axis built at allocation (`linspace(0, (n-1)/acc.outputRate, n)`) for one built from `getData()`'s `rate` and `numPts`. `frameTimes()` reads `expose.xvals("Time")`, so any difference between those two rates (for example with downsampling) would make published settled times differ from final ones.
    > - The mock-rig test can't catch this: its comment says TriggerStart partials see no pulses, so no frame ever settles on the precise-timing path there.
    > - Fix: add a mock-rig or fake-DAQ test where frames settle on the precise path during the run and the DAQ result's info is rebuilt at finish. Then assert that each partial's `frameTimes()` matches the final ones for those frames.

    </details>

## D. The "is timing precise" predicate

37. **Use one predicate in both `_preciseTimingApplies()` and `_computeFrameTimes()`.** ([Camera.py:831](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R831))
    - Recommended action:
    - Sources: CH1, CH2, B1–B6
    - Verdict:

    <details><summary>Reviewer text</summary>

    **CH1** (medium, finding 4):
    > **4. The "uses exposure timing" check is written twice, and its docstring overstates what it knows (duplication / maintainability)**
    > - **Where:** `_preciseTimingApplies` at Camera.py:827-833, versus the trigger-mode branch in `_computeFrameTimes` (`triggerMode == "Normal" and not triggerProtocol` means imprecise).
    > - **The claim:** the docstring says it returns "True if CameraTaskResult.frameTimes() will take frame times from the exposure channel".
    > - **The mismatch:** frameTimes() decides from whether `daqResult` has an `exposure` column. The new check decides from `"exposure" in self.bufferedChannels`. These are different conditions maintained by hand in two places.
    > - **Cost:** a change to the precise-timing conditions in frameTimes (a new trigger mode, say) also has to be made in `_preciseTimingApplies`, `_settledFrameCount` and `settleSpecs`. Nothing links them.
    > - **Suggestion:** move the trigger condition into one helper, for example `_isTriggered(camCmd)`, and call it from both `_computeFrameTimes` and `_preciseTimingApplies`. Reword the docstring to say exactly what is checked: triggered, and exposure is a buffered channel.

    **CH2** (medium, finding 4):
    > **4. The trigger-mode condition is written twice, once inverted** (duplication).
    > - **What differs:** the "triggered" test is restated in inverted form. The two also key on different things: `"exposure" in self.bufferedChannels` versus `daqResult.hasColumn("Channel", "exposure")`.
    > - **Cost:** the docstring promises it is "True if frameTimes() will take frame times from the exposure channel". If either copy changes, settle gating and actual timing drift apart without any error.
    > - **Suggested change:** make one `CameraTask._isTriggered()` (or a property) and call it from both places. Then `_computeFrameTimes` asks `self._task._isTriggered()` instead of re-reading `camCmd`.

    **B2** (point 2):
    > _preciseTimingApplies() (833), the triggerMode/triggerProtocol test inside _computeFrameTimes(), and the hasColumn("Channel", "exposure") checks all encode the same thing. One predicate on the task should serve all three.

    **B3** (point 3):
    > _preciseTimingApplies() re-implements the triggerMode == "Normal" and not triggerProtocol test that _computeFrameTimes makes itself. frameTimes() should call self._task._preciseTimingApplies() so the two can't drift apart.

    **B1–B6** (summary row, "all 6"):
    > _preciseTimingApplies() repeats the condition in _computeFrameTimes(); keep one predicate

    </details>

38. **Settle `bufferedChannels` vs `hasColumn("exposure")`: the two checks disagree.** ([Camera.py:831](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R831))
    - Recommended action:
    - Sources: CH1, CH2, B3
    - Verdict:

    <details><summary>Reviewer text</summary>

    **CH1** (from finding 4):
    > frameTimes() decides from whether `daqResult` has an `exposure` column. The new check decides from `"exposure" in self.bufferedChannels`. These are different conditions maintained by hand in two places.

    **CH2** (from finding 4):
    > The two also key on different things: `"exposure" in self.bufferedChannels` versus `daqResult.hasColumn("Channel", "exposure")`.

    **B3** (point 3):
    > There's also a small mismatch: one checks "exposure" in self.bufferedChannels, the other checks daqResult.hasColumn(...).

    </details>

39. **Drop the redundant `hasColumn` guard in `_settledFrameCount`; only the `daqResult is None` case is real.** ([Camera.py:843](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R843))
    - Recommended action:
    - Sources: B1, B2, B6
    - Verdict:

    <details><summary>Reviewer text</summary>

    **B2** (point 2):
    > daqResult.hasColumn(...) in _settledFrameCount (842): the predicate already established that exposure is buffered. Only the daqResult is None case is real.

    **B1, B2, B6** (summary row, together with item 40):
    > Defensive lookups that can't miss: specs.get("exposure") → inf, and the hasColumn check

    </details>

40. **In `settleSpecs`, index `specs["exposure"]` directly, and fix upstream `ResultAccumulator.settleSpecs()` so it stops swallowing exceptions and returning `{}`.** ([Camera.py:824](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R824))
    - Recommended action:
    - Sources: B1, B2, B6
    - Verdict:

    <details><summary>Reviewer text</summary>

    **B2** (point 2):
    > specs.get("exposure") falling back to math.inf in settleSpecs (822–823): index it directly. The only way it is missing is ResultAccumulator.settleSpecs() swallowing an exception and returning {}, which is the upstream piece I would change.

    **B1** (coworker's summary):
    > Also traces the upstream cause of the defensive specs.get("exposure"): ResultAccumulator.settleSpecs() swallows exceptions and returns {}. Run 2 noticed this too.

    **B1, B2, B6** (summary row):
    > Defensive lookups that can't miss: specs.get("exposure") → inf, and the hasColumn check

    </details>

41. **The same condition also appears in `__init__` at lines 663–670.** ([Camera.py:663–670](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/devices/Camera/Camera.py#L663-L670))
    - Recommended action:
    - Sources: B5
    - Verdict:


    <details><summary>Reviewer text</summary>

    **B5** (coworker's summary):
    > Says the condition also appears in __init__ at lines 663–670.

    </details>

## E. Fixed-count mode and the frame future

42. **Replace `getattr(self._future, "peekAtResult", None)` with a `self.fixedFrameCount is not None` branch.** ([Camera.py:810](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R810))
    - Recommended action:
    - Sources: CH1, XH1, CH2, B1–B4
    - Verdict:

    <details><summary>Reviewer text</summary>

    **CH1** (low, finding 5):
    > **5. `getattr(self._future, "peekAtResult", None)` guesses the fixed-count case from the object's type (architecture)**
    > - **Where:** Camera.py:806-808.
    > - **Problem:** fixed-count mode is already known as `self.fixedFrameCount`, and `settleSpecs` (line 818) branches on it directly. Here the code instead probes whether the attribute exists, because the fixed-count path stores a generic `asynch(...)` task rather than a `FrameAcquisitionFuture`.
    > - **Cost:** if someone later adds `peekAtResult` to the generic task type, or wraps the frame future, the behaviour changes silently. The comment above it is the only clue to what the `getattr` is for.
    > - **Suggestion:** `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`, and delete the comment.

    **XH1** (low):
    > `partialResult()` feature-detects `peekAtResult()` with `getattr`, although the future type is already determined by `fixedFrameCount`. This makes the acquisition interface implicit: a future that accidentally omits the method silently produces no partial frames.
    >
    > **Suggested change:** Branch explicitly on `fixedFrameCount` and call `peekAtResult()` directly for streaming acquisitions, or define a common future protocol where fixed-count futures return an empty partial result.

    **CH2** (low, finding 6):
    > **6. Duck-typed future check** (maintainability). Location: line 810, `getattr(self._future, "peekAtResult", None)`.
    > - **What it is:** a duck-typed check that exists only because fixed-count tasks use an `asynch(...)` future. The comment ("fixed-count acquisitions deliver their frames only at the end") explains a different condition from the one tested.
    > - **Cost:** a future type that later adds or loses `peekAtResult` silently changes behaviour.
    > - **Suggested change:** `arrived = [] if self.fixedFrameCount is not None else self._future.peekAtResult()`, matching `settleSpecs`.

    **B2** (point 3):
    > getattr(self._future, "peekAtResult", None) (810) is duck-typing for "fixed frame count", which the task already knows via self.fixedFrameCount. Branching on that also removes the self._future is None check, since fixed-count mode no longer touches the future.

    **B3** (point 4):
    > getattr(self._future, "peekAtResult", None) is duck-typing to detect fixed-count mode. Test self.fixedFrameCount is not None explicitly, which settleSpecs() already does.

    **B1–B4** (coworker's factual check):
    > So the getattr really is standing in for "is this a fixed-count acquisition?", and runs 1–4 were right that self.fixedFrameCount is not None is the clearer test.

    </details>

43. **Call `peekAtResult()` directly.** ([Camera.py:810](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R810))
    - Recommended action:
    - Sources: B5, B6
    - Check: your coworker found this is wrong: it would crash in fixed-count mode.
    - Verdict:

    <details><summary>Reviewer text</summary>

    **B5, B6** (coworker's factual check):
    > Runs 5 and 6 said the peekAtResult lookup should just be called directly. Run 6 went further and said the comment "fixed-count acquisitions deliver their frames only at the end" isn't true of the code. Both are wrong. At Camera.py:731, fixed-count mode builds the future from asynch(self.dev.driverSupportedFixedFrameAcquisition), and that future doesn't have peekAtResult. Calling it directly would crash in that mode.

    </details>

44. **In fixed-count mode, don't build frame partials at all.** ([Camera.py:731](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/devices/Camera/Camera.py#L731))
    - Recommended action:
    - Sources: B3
    - Verdict:

    <details><summary>Reviewer text</summary>

    **B3** (point 4):
    > Or don't build frame partials at all in that mode.

    </details>

45. **`peekAtResult()` plus the slice copies the frame list twice; add a delta API or `peekAtResult(n)`.** ([Camera.py:810](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R810))
    - Recommended action:
    - Sources: XC1, XC2, B6
    - Check: dismissed as negligible (copies of references, about 20 per second). The round-3 edit removed this from Codex's output.
    - Verdict:


    <details><summary>Reviewer text</summary>

    **XC1** (medium):
    > **Performance — partial updates repeatedly copy the entire accumulated frame list**
    > Every partial calls `peekAtResult()`, which copies all arrived frames, then `arrived[:n]` copies the prefix again. Across frequent updates this becomes quadratic in the number of frames, on the DAQ reader thread. Long or high-frame-rate acquisitions can increasingly delay partial processing.
    > Suggested fix: track the previously published count and retrieve/append only newly settled frames, extending `peekAtResult()` with bounded slicing if necessary.

    **XC2** (medium):
    > Every partial copies the complete acquired-frame list in `peekAtResult()`, then copies the settled prefix again with `arrived[:n]`. Across regularly spaced updates this is quadratic in frame count and runs on the DAQ reader thread, so long or high-frame-rate acquisitions increasingly delay partial delivery.
    > **Fix:** expose a delta/range API from `FrameAcquisitionFuture` and append only frames acquired since the previous update.

    **B6** (coworker's summary):
    > Notes that peekAtResult() copies the whole frame list and the slice copies it again, and suggests peekAtResult(n).

    **CC2** (the counterpoint, from finding 6):
    > `peek()` plus `arrived[:n]` also copies the frame list twice per partial. That is linear in the number of frames and fine.

    **XC3** (after the performance-estimate edit):
    > No critical or material performance findings.

    </details>

## F. Reported settle lag

46. **The frames delay in `settleSpecs` is understated.** Call it a lower bound, or add exposure and transfer time. ([Camera.py:818](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R818))
    - Recommended action:
    - Sources: CC1, CC2, XC2
    - Check: confirmed. It only affects what is displayed.
    - Verdict:


    <details><summary>Reviewer text</summary>

    **CC1** (low, finding 3):
    > **3. Camera.py ~826–831 (`settleSpecs`) — bug: the frames delay is understated.**
    > - Precise mode reports `exposure.delay`, but a frame can't settle until its pulse ends and the frame itself arrives. The true lag is roughly exposure delay + exposure length + camera readout/transfer.
    > - Camera-timestamp mode reports `0.0` even though frames always arrive with transfer latency.
    > - `TaskRunner` displays `updateInterval + spec.delay` as "expected lag", so users see a lag that is too small. It's display only; correctness isn't affected.
    > - Fix: describe the value as a lower bound in the reason text, or add a configured or estimated exposure-plus-transfer term.

    **CC2** (low, finding 5):
    > **5. Camera.py `settleSpecs` ~826–828: the reported lag for precise timing is too low (bug, reporting only)**
    > - It reports `exposure.delay` alone. A frame also has to wait for its pulse's off-edge (one exposure time) and for camera readout and transfer before it arrives.
    > - So the TaskRunner `!` report shows less lag than users will see. The data is not affected.
    > - Fix: add the exposure time from `camCmd`/`dev` params, or say in the reason text that the delay is a lower bound.

    **XC2** (medium):
    > The frame `SettleSpec` copies only the exposure channel’s processing delay, but frames are withheld until `_ExposureEdges.completePulses()` sees the subsequent falling edge. Consequently, declared frame lag omits the exposure-pulse duration and TaskRunner reports an optimistic expected lag.
    > **Fix:** either settle a frame once its rising edge is settled—its final timing uses that edge—or include the exposure duration in the frame delay. Add a long-exposure test that checks the declaration against actual settlement.

    </details>

## G. `getResult()` robustness

47. **Restore the camera in a `try/finally` when the DAQ result raises, and add a test for that path.** ([Camera.py:767](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R767))
    - Recommended action:
    - Sources: CC1, CC2 (rated medium)
    - Check: confirmed.
    - Verdict:


    <details><summary>Reviewer text</summary>

    **CC1** (low, finding 5):
    > **5. Camera.py ~774–791 (`getResult`) — bug: camera state isn't restored if the DAQ result fails.**
    > - `DAQGenericTask.getResult()` runs first, and it now has new raise paths: settled values or layout disagreeing, or the 2 s lock timeout.
    > - When it raises, the camera restore block (`dev.stop`/`dev.start`) is skipped. A camera that was running and needed a restart stays stopped.
    > - This was already true for older DAQ errors, but the new raise paths make it more likely.
    > - Fix: restore the camera in a `try/finally` around the result assembly. This follows the repo norm of catching nothing.

    **CC2** (medium, finding 1):
    > **1. Camera.py ~766–791, `CameraTask.getResult`: an exception skips stopping the frame future and restoring the camera (bug)**
    > - `DAQGenericTask.getResult(self)` is the first statement. With this PR, `ResultAccumulator._finish` raises `RuntimeError` on purpose: settled values differ, layout mismatch, or a listener holds the lock longer than 2 s.
    > - If it raises, the rest of the method is skipped: `self._future.stop()`, `_resultComplete`, and the `_dev_needs_restart` / `_dev_was_running` restart block.
    > - The worst case is a camera that was running and needed a restart. `stop()` already called `dev.stopCamera()`, so the camera stays stopped after the failed task. The partial object is also never completed.
    > - The same was already true if `_future.wait(timeout=1)` raised. The PR makes it more likely by adding loud-failure raises.
    > - Fix: put the future stop and the camera stop/start block in a `try/finally` around the DAQ result and frame collection.
    > - Missing test: nothing exercises `getResult` when the DAQ part raises.

    **CP** (from its Camera.py thread):
    > Log an error and raise instead, preserve camera restoration with `finally`, and update the mismatch test to expect failure.

    </details>

## H. Performance

48. **Every partial clears the caches, so calling `asArray()` on each partial re-concatenates all frames.** Build `_arr` incrementally, or document that consumers should use `frames()`. ([Camera.py:927](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R927))
    - Recommended action:
    - Sources: CC2, B3
    - Check: latent. No current consumer calls it per partial.
    - Verdict:

    <details><summary>Reviewer text</summary>

    **CC2** (low, finding 6):
    > **6. Camera.py `_updatePartial` / `_clearCaches`: rebuilding the array on every partial costs O(N²) (performance, latent)**
    > - Each partial that adds frames clears `_arr` and `_marr`. A consumer that calls `asArray()` or `asMetaArray()` per partial re-concatenates every frame each time, about 20×/s.
    > - No in-tree partial consumer does this: the camera dock only uses `frames()[-1]`, and `AnalysisModule.newPartialFrame` does nothing by default. It would hurt the first analysis module that does.
    > - Fix: extend `_arr` incrementally, or document that partial consumers should use `frames()`.

    **B3** (point 4):
    > Repeated full concatenation. Every partial clears the caches, so any consumer that calls asArray() or asMetaArray() on each partial re-concatenates every frame, which grows quadratically over a run. The current dock only reads frames()[-1], so this isn't a problem today, but it's a trap for AnalysisModule.newPartialFrame consumers. Snapshots make the cost explicit per call.

    </details>

49. **The `all(a is b ...)` prefix check is O(n).** ([Camera.py:949](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R949))
    - Recommended action:
    - Sources: B5
    - Verdict:


    <details><summary>Reviewer text</summary>

    **B5** (coworker's summary):
    > Points out that all(a is b …) checks every frame, so the prefix check is O(n).

    </details>

## I. Miscellaneous cleanups

50. **The `frameTimes()`/`_computeFrameTimes()` split is unnecessary.** The lock is recursive, so wrapping the existing body is enough. ([Camera.py:1012](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R1012))
    - Recommended action:
    - Sources: B2, B3, B4, B5
    - Verdict:

    <details><summary>Reviewer text</summary>

    **B2** (minor):
    > Splitting frameTimes() into frameTimes() plus _computeFrameTimes() accounts for most of the diff noise. Widening the existing with self.lock: would do the same in place.

    **B3** (point 4):
    > The frameTimes() / _computeFrameTimes() split adds nothing. self.lock is recursive, so wrapping the existing body in with self.lock: is enough.

    **B2–B5** (summary row; "6 just calls the lock change correct"):
    > Splitting frameTimes() into frameTimes() + _computeFrameTimes() is unnecessary; the lock is recursive, so wrapping the body is enough

    **CH1** (the counterpoint, from its "not flagged" list):
    > Not flagged, as fine: … splitting `frameTimes`/`_computeFrameTimes` so the whole computation runs under the lock.

    </details>

51. **Remove the pre-existing no-op `try: ... except: raise`.** ([Camera.py:1022](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R1022))
    - Recommended action:
    - Sources: B3, B4, B6
    - Verdict:

    <details><summary>Reviewer text</summary>

    **B3** (point 4):
    > While touching it, drop the leftover try: ... except: raise.

    **B3, B4, B6** (summary row):
    > The old try: … except: raise is a no-op

    </details>

52. **Keep the `asArray()` fix that moves `return` inside the lock; it's correct.** ([Camera.py:984](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R984))
    - Recommended action:
    - Sources: CH1, B4, B5, B6
    - Verdict:

    <details><summary>Reviewer text</summary>

    **CH1:**
    > Not flagged, as fine: the `asArray` return indentation fix, the `info()['validFrames']` addition, and splitting `frameTimes`/`_computeFrameTimes` so the whole computation runs under the lock.

    **B4, B5, B6** (summary row):
    > The asArray() fix (moving the return inside the lock) is correct

    </details>

53. **Use a decorator for the lock.** ([Camera.py:1008](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R1008))
    - Recommended action:
    - Sources: B5
    - Verdict:

    <details><summary>Reviewer text</summary>

    **B5** (coworker's summary):
    > Suggests a decorator for the lock and mentioning the asArray fix in the commit message.

    </details>

54. **Mention the `asArray()` fix in the commit message.** ([Camera.py:984](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R984))
    - Recommended action:
    - Sources: B5
    - Verdict:


    <details><summary>Reviewer text</summary>

    **B5** (coworker's summary):
    > Suggests a decorator for the lock and mentioning the asArray fix in the commit message.

    </details>

---

## Questions about the reviews themselves

These are behaviours to keep or discourage, not code changes.

- **B6 diffed against `main` instead of the PR's base, `mini-rig`.** Should the prompt pin the base explicitly? Ours already passes the diff in.
  - Recommended action:
  - Verdict:

  <details><summary>Reviewer text</summary>

  **B6** (coworker's summary):
  > Diffed against main rather than the PR's base, mini-rig.

  </details>

- **B6 cited your CLAUDE.md.**
  - Recommended action:
  - Verdict:

  <details><summary>Reviewer text</summary>

  **B6** (coworker's summary):
  > Cited your CLAUDE.md.

  </details>

- **Several runs gave a line-count estimate ("about half of the ~200 lines could go").** Useful summary, or noise?
  - Recommended action:
  - Verdict:

  <details><summary>Reviewer text</summary>

  **B2:**
  > About half of the ~200 added lines could go. In rough order of payoff:

  **B3:**
  > Doing points 1–3 would probably cut the Camera.py additions from about 196 lines to 60–80, remove both try-lock paths, and leave one edge-detection rule.

  **CH2** (from finding 1):
  > That trades about 45 lines of incremental state for about 5.

  **B1, B2, B3, B5, B6** (summary row):
  > Estimated savings of roughly 60–100 lines, about half of the ~200 added

  </details>

- **B1 and B2 recommended upstream fixes (`SuperTask`, `ResultAccumulator`).** Is that the scope you want?
  - Recommended action:
  - Verdict:

  <details><summary>Reviewer text</summary>

  **B1** (coworker's summary):
  > Points at the upstream cause of the locking: SuperTask._joinReader gives up after 5 s and carries on. … Also traces the upstream cause of the defensive specs.get("exposure"): ResultAccumulator.settleSpecs() swallows exceptions and returns {}.

  **B2:**
  > The only way it is missing is ResultAccumulator.settleSpecs() swallowing an exception and returning {}, which is the upstream piece I would change.
  >
  > Next I'd move on to ResultAccumulator and nidaq.py, where the exception-swallowing behind item 2 lives.

  </details>
