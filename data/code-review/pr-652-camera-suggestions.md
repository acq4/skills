# PR 652 Camera.py: every suggestion from every review run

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

---

## A. Same-object contract and result lifecycle

1. **When the final frames don't extend the partial, raise instead of returning a new object.**
   - Sources: CP, CC1, CH1, XC1, CC2, CH2, XC2, XC3, B1–B6
   - Check: confirmed. `ResultAccumulator._fail` raises in the same situation.
   - Verdict:
2. **Delete the prefix check entirely, or make it an assertion.** The future only ever appends, so the check can't fail.
   - Sources: B2, and "raise or delete" across B1–B6
   - Check: plausible. Claude correctness confirmed the future only appends.
   - Verdict:
3. **Drop same-object identity for cameras; each partial returns a fresh `CameraTaskResult` snapshot.** The dock would dedupe on the settled frame count instead of `id(result)`, and the docstring of `TaskGui.handlePartialResult` would be softened.
   - Sources: XH2, CH2 (as one of two options), B3
   - Check: the dock's `_liveImageKey` is the only identity consumer, and it only uses identity to dedupe.
   - Verdict:
4. **Keep identity, but publish by swapping a reference instead of mutating under a lock.** Caches are keyed by frame count, and consumers work on a local snapshot.
   - Sources: CH2
   - Check: relies on CPython's GIL making a single reference assignment atomic.
   - Verdict:
5. **Move the camera's partial/final logic into a small owner next to `ResultAccumulator`, or into a shared base.**
   - Sources: CH1, CH2
   - Verdict:
6. **Merge `_updatePartial`, `_finish` and the `complete=` constructor path into one `_update(frames, daq, complete)`.**
   - Sources: CH1 (partly), B1, B2, B4, B5, B6
   - Verdict:
7. **`_resultComplete` duplicates `resultObj.isComplete()`; remove it.**
   - Sources: CH2, B1–B6
   - Verdict:
8. **Create the result object up front in `configure()`.** That removes `complete=` and the `None` branches, and fixes the re-run gap.
   - Sources: B4
   - Verdict:
9. **Reset `resultObj`, `_resultComplete` and `_exposureEdges` in `configure()`.** The DAQ side calls `_resultAcc.reset()` there.
   - Sources: CC2, B1, B2, B4
   - Check: confirmed. This is partly pre-existing, and latent: callers create a fresh Task each run.
   - Verdict:
10. **Have `__init__` call `_clearCaches()` instead of repeating the four assignments.**
    - Sources: CH1, B4
    - Verdict:
11. **The `len(frames) > len(self._frames)` guard is defensive; drop it.**
    - Sources: B4
    - Verdict:
12. **`changed = daqResult is not self._daqResult` is effectively dead.** The DAQ result is the same object after the first partial.
    - Sources: CH2, B3, B4, B5
    - Verdict:
13. **Question whether `CameraTaskResult` needs `SettlementMixin` at all.** `settlement()['frames']` always equals `len(frames)`, and nothing outside the tests calls `isComplete()`.
    - Sources: B2
    - Verdict:
14. **Drop `validFrames` from `info()`.** It always equals `len(frames)`, and it sits in a dict documented as the first frame's info.
    - Sources: B1–B4
    - Verdict:
15. **A zero-frame result should return `{"validFrames": 0, ...}` instead of `{}`.** This conflicts with item 14.
    - Sources: XC3
    - Verdict:
16. **Build the caches only once the result is complete.** That removes the need for `tryLock`.
    - Sources: B1
    - Verdict:

## B. Locking and concurrency

17. **The two nested try-and-skip locks: consolidate them, or document their order in one place.**
    - Sources: CH1
    - Verdict:
18. **Drop `_partialLock`, because Manager already serializes `partialResult()` and `stop()` joins the reader. Keep the result's `tryLock` so the reader never waits on the GUI.**
    - Sources: B2, B4, CH2 (noted the redundancy)
    - Check: confirmed that `Manager._partialEmitLock` serializes the calls.
    - Verdict:
19. **Keep only the result's lock.**
    - Sources: B5, B6
    - Verdict:
20. **Remove both locks, through snapshots (item 3) or through upstream fixes.**
    - Sources: B3 (snapshots), B1 (upstream)
    - Verdict:
21. **Upstream: `SuperTask._joinReader` should raise on timeout instead of carrying on.** Then `_partialLock` could go.
    - Sources: B1, and Copilot's SuperTask thread (outside Camera.py)
    - Verdict:
22. **`_finish` should use a bounded `tryLock(timeout)` and raise, as `ResultAccumulator` does.**
    - Sources: CC1, CC2, XC2 (rated high), XC3 (rated high)
    - Check: confirmed that `_finish` waits with no timeout.
    - Verdict:
23. **A skipped `tryLock` update leaves no trace; record or log it.**
    - Sources: CH1 (in passing)
    - Verdict:
24. **The `SettlementMixin` docstring says "from any one thread", which this code contradicts; reword it to "serialized by the producer".**
    - Sources: CH2
    - Verdict:
25. **With snapshots, drop the lock that `asArray()` and `frameTimes()` gained.**
    - Sources: B3
    - Verdict:

## C. Exposure edges and frame timing

26. **Extract one shared helper for exposure edges, used by both `frameTimes()` and the settlement count.**
    - Sources: CH1, XH1, CH2, XH2, B1–B6
    - Verdict:
27. **Make it stateless: rescan the settled prefix on each partial.** About 100k samples takes roughly 0.1 ms.
    - Sources: CH1, CH2, B2–B6
    - Check: I dismissed this in round 1 as too costly. B3's estimate says I was wrong.
    - Verdict:
28. **Keep it incremental, but as a running count plus a scan offset rather than a class.**
    - Sources: B1, B2
    - Verdict:
29. **Settle frames on on-edges only; off-edges don't need tracking.** This also cuts the lag that `settleSpecs` reports.
    - Sources: XC2, B1–B4
    - Check: plausible. `frameTimes()` uses only `onTimes` for frames that have a pulse.
    - Verdict:
30. **Delete the dead `offTimes`/`txLen`/`expLen` block in `frameTimes()`.**
    - Sources: CH2 (noted it), B1–B4
    - Check: confirmed. Those values are computed and never used.
    - Verdict:
31. **Fix `< 0.5` to `< -0.5` in `frameTimes()` as a separate change.** It changes final results.
    - Sources: B6
    - Verdict:
32. **Fix the `_ExposureEdges` docstring, which claims it uses the same rule as `frameTimes()`.**
    - Sources: CH1, XH1, CH2, XH2, B1–B6
    - Verdict:
33. **Pass only the settled prefix to the partial `frameTimes()`.** Today it scans the unsettled zeros too, which is correct only because zeros can't make an on-edge.
    - Sources: B2
    - Verdict:
34. **Ask whether partial frames need final timestamps at all.** The dock never reads the times, so "settled" could just mean "arrived".
    - Sources: B1
    - Verdict:
35. **`framePeriod` divides 0 by 0 on early partials; compute it only when it's used.**
    - Sources: CC1
    - Check: confirmed.
    - Verdict:
36. **Missing test: partial frame times against the final ones when the DAQ time axis is rebuilt at finish.**
    - Sources: CC1
    - Check: plausible; not verified.
    - Verdict:

## D. The "is timing precise" predicate

37. **Use one predicate in both `_preciseTimingApplies()` and `_computeFrameTimes()`.**
    - Sources: CH1, CH2, B1–B6
    - Verdict:
38. **Settle `bufferedChannels` vs `hasColumn("exposure")`: the two checks disagree.**
    - Sources: CH1, CH2, B3
    - Verdict:
39. **Drop the redundant `hasColumn` guard in `_settledFrameCount`; only the `daqResult is None` case is real.**
    - Sources: B1, B2, B6
    - Verdict:
40. **In `settleSpecs`, index `specs["exposure"]` directly, and fix upstream `ResultAccumulator.settleSpecs()` so it stops swallowing exceptions and returning `{}`.**
    - Sources: B1, B2, B6
    - Verdict:
41. **The same condition also appears in `__init__` at lines 663–670.**
    - Sources: B5
    - Verdict:

## E. Fixed-count mode and the frame future

42. **Replace `getattr(self._future, "peekAtResult", None)` with a `self.fixedFrameCount is not None` branch.**
    - Sources: CH1, XH1, CH2, B1–B4
    - Verdict:
43. **Call `peekAtResult()` directly.**
    - Sources: B5, B6
    - Check: your coworker found this is wrong: it would crash in fixed-count mode.
    - Verdict:
44. **In fixed-count mode, don't build frame partials at all.**
    - Sources: B3
    - Verdict:
45. **`peekAtResult()` plus the slice copies the frame list twice; add a delta API or `peekAtResult(n)`.**
    - Sources: XC1, XC2, B6
    - Check: dismissed as negligible (copies of references, about 20 per second). The round-3 edit removed this from Codex's output.
    - Verdict:

## F. Reported settle lag

46. **The frames delay in `settleSpecs` is understated.** Call it a lower bound, or add exposure and transfer time.
    - Sources: CC1, CC2, XC2
    - Check: confirmed. It only affects what is displayed.
    - Verdict:

## G. `getResult()` robustness

47. **Restore the camera in a `try/finally` when the DAQ result raises, and add a test for that path.**
    - Sources: CC1, CC2 (rated medium)
    - Check: confirmed.
    - Verdict:

## H. Performance

48. **Every partial clears the caches, so calling `asArray()` on each partial re-concatenates all frames.** Build `_arr` incrementally, or document that consumers should use `frames()`.
    - Sources: CC2, B3
    - Check: latent. No current consumer calls it per partial.
    - Verdict:
49. **The `all(a is b ...)` prefix check is O(n).**
    - Sources: B5
    - Verdict:

## I. Miscellaneous cleanups

50. **The `frameTimes()`/`_computeFrameTimes()` split is unnecessary.** The lock is recursive, so wrapping the existing body is enough.
    - Sources: B2, B3, B4, B5
    - Verdict:
51. **Remove the pre-existing no-op `try: ... except: raise`.**
    - Sources: B3, B4, B6
    - Verdict:
52. **Keep the `asArray()` fix that moves `return` inside the lock; it's correct.**
    - Sources: CH1, B4, B5, B6
    - Verdict:
53. **Use a decorator for the lock.**
    - Sources: B5
    - Verdict:
54. **Mention the `asArray()` fix in the commit message.**
    - Sources: B5
    - Verdict:

---

## Questions about the reviews themselves

These are behaviours to keep or discourage, not code changes.

- **B6 diffed against `main` instead of the PR's base, `mini-rig`.** Should the prompt pin the base explicitly? Ours already passes the diff in.
  - Verdict:
- **B6 cited your CLAUDE.md.**
  - Verdict:
- **Several runs gave a line-count estimate ("about half of the ~200 lines could go").** Useful summary, or noise?
  - Verdict:
- **B1 and B2 recommended upstream fixes (`SuperTask`, `ResultAccumulator`).** Is that the scope you want?
  - Verdict:
