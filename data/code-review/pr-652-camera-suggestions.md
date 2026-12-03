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

Each suggestion also has a **Recommended action**, separate from its still-blank
verdict. The action categories are:

- **Immediate agent correction:** huge to medium gains, little outside impact.
- **Human review and intervention:** huge to large gains, significant impact outside the PR's scope.
- **Recommend ignoring:** low gains.
- **Recommend logging in architectural friction document:** anything else.

---

## A. Same-object contract and result lifecycle

1. **When the final frames don't extend the partial, raise instead of returning a new object.** ([Camera.py:777](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R777))
   - Recommended action: Immediate agent correction.
   - Sources: CP, CC1, CH1, XC1, CC2, CH2, XC2, XC3, B1–B6
   - Check: confirmed. `ResultAccumulator._fail` raises in the same situation.
   - Verdict:
2. **Delete the prefix check entirely, or make it an assertion.** The future only ever appends, so the check can't fail. ([Camera.py:949](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R949))
   - Recommended action: Immediate agent correction.
   - Sources: B2, and "raise or delete" across B1–B6
   - Check: plausible. Claude correctness confirmed the future only appends.
   - Verdict:
3. **Drop same-object identity for cameras; each partial returns a fresh `CameraTaskResult` snapshot.** The dock would dedupe on the settled frame count instead of `id(result)`, and the docstring of `TaskGui.handlePartialResult` would be softened. ([Camera.py:793](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R793))
   - Recommended action: Human review and intervention.
   - Sources: XH2, CH2 (as one of two options), B3
   - Check: the dock's `_liveImageKey` is the only identity consumer, and it only uses identity to dedupe.
   - Verdict:
4. **Keep identity, but publish by swapping a reference instead of mutating under a lock.** Caches are keyed by frame count, and consumers work on a local snapshot. ([Camera.py:933](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R933))
   - Recommended action: Human review and intervention.
   - Sources: CH2
   - Check: relies on CPython's GIL making a single reference assignment atomic.
   - Verdict:
5. **Move the camera's partial/final logic into a small owner next to `ResultAccumulator`, or into a shared base.** ([Camera.py:764](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R764))
   - Recommended action: Recommend logging in architectural friction document.
   - Sources: CH1, CH2
   - Verdict:
6. **Merge `_updatePartial`, `_finish` and the `complete=` constructor path into one `_update(frames, daq, complete)`.** ([Camera.py:933](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R933))
   - Recommended action: Recommend ignoring.
   - Sources: CH1 (partly), B1, B2, B4, B5, B6
   - Verdict:
7. **`_resultComplete` duplicates `resultObj.isComplete()`; remove it.** ([Camera.py:630](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R630))
   - Recommended action: Immediate agent correction.
   - Sources: CH2, B1–B6
   - Verdict:
8. **Create the result object up front in `configure()`.** That removes `complete=` and the `None` branches, and fixes the re-run gap. ([Camera.py:646](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/devices/Camera/Camera.py#L646))
   - Recommended action: Human review and intervention.
   - Sources: B4
   - Verdict:
9. **Reset `resultObj`, `_resultComplete` and `_exposureEdges` in `configure()`.** The DAQ side calls `_resultAcc.reset()` there. ([Camera.py:630](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R630))
   - Recommended action: Recommend ignoring.
   - Sources: CC2, B1, B2, B4
   - Check: confirmed. This is partly pre-existing, and latent: callers create a fresh Task each run.
   - Verdict:
10. **Have `__init__` call `_clearCaches()` instead of repeating the four assignments.** ([Camera.py:927](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R927))
    - Recommended action: Recommend ignoring.
    - Sources: CH1, B4
    - Verdict:
11. **The `len(frames) > len(self._frames)` guard is defensive; drop it.** ([Camera.py:940](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R940))
    - Recommended action: Recommend ignoring.
    - Sources: B4
    - Verdict:
12. **`changed = daqResult is not self._daqResult` is effectively dead.** The DAQ result is the same object after the first partial. ([Camera.py:938](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R938))
    - Recommended action: Immediate agent correction.
    - Sources: CH2, B3, B4, B5
    - Verdict:
13. **Question whether `CameraTaskResult` needs `SettlementMixin` at all.** `settlement()['frames']` always equals `len(frames)`, and nothing outside the tests calls `isComplete()`. ([Camera.py:906](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R906))
    - Recommended action: Human review and intervention.
    - Sources: B2
    - Verdict:
14. **Drop `validFrames` from `info()`.** It always equals `len(frames)`, and it sits in a dict documented as the first frame's info. ([Camera.py:976](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R976))
    - Recommended action: Human review and intervention.
    - Sources: B1–B4
    - Verdict:
15. **A zero-frame result should return `{"validFrames": 0, ...}` instead of `{}`.** This conflicts with item 14. ([Camera.py:976](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R976))
    - Recommended action: Human review and intervention.
    - Sources: XC3
    - Verdict:
16. **Build the caches only once the result is complete.** That removes the need for `tryLock`. ([Camera.py:927](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R927))
    - Recommended action: Human review and intervention.
    - Sources: B1
    - Verdict:

## B. Locking and concurrency

17. **The two nested try-and-skip locks: consolidate them, or document their order in one place.** ([Camera.py:801](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R801))
    - Recommended action: Recommend logging in architectural friction document.
    - Sources: CH1
    - Verdict:
18. **Drop `_partialLock`, because Manager already serializes `partialResult()` and `stop()` joins the reader. Keep the result's `tryLock` so the reader never waits on the GUI.** ([Camera.py:801](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R801))
    - Recommended action: Immediate agent correction.
    - Sources: B2, B4, CH2 (noted the redundancy)
    - Check: confirmed that `Manager._partialEmitLock` serializes the calls.
    - Verdict:
19. **Keep only the result's lock.** ([Camera.py:933](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R933))
    - Recommended action: Recommend ignoring.
    - Sources: B5, B6
    - Verdict:
20. **Remove both locks, through snapshots (item 3) or through upstream fixes.** ([Camera.py:801](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R801))
    - Recommended action: Human review and intervention.
    - Sources: B3 (snapshots), B1 (upstream)
    - Verdict:
21. **Upstream: `SuperTask._joinReader` should raise on timeout instead of carrying on.** Then `_partialLock` could go. ([SuperTask review thread](https://github.com/acq4/acq4/pull/652#discussion_r4759273525))
    - Recommended action: Human review and intervention.
    - Sources: B1, and Copilot's SuperTask thread (outside Camera.py)
    - Verdict:
22. **`_finish` should use a bounded `tryLock(timeout)` and raise, as `ResultAccumulator` does.** ([Camera.py:954](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R954))
    - Recommended action: Immediate agent correction.
    - Sources: CC1, CC2, XC2 (rated high), XC3 (rated high)
    - Check: confirmed that `_finish` waits with no timeout.
    - Verdict:
23. **A skipped `tryLock` update leaves no trace; record or log it.** ([Camera.py:933](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R933))
    - Recommended action: Recommend logging in architectural friction document.
    - Sources: CH1 (in passing)
    - Verdict:
24. **The `SettlementMixin` docstring says "from any one thread", which this code contradicts; reword it to "serialized by the producer".** ([partial_results.py](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/util/partial_results.py))
    - Recommended action: Immediate agent correction.
    - Sources: CH2
    - Verdict:
25. **With snapshots, drop the lock that `asArray()` and `frameTimes()` gained.** ([Camera.py:1008](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R1008))
    - Recommended action: Human review and intervention.
    - Sources: B3
    - Verdict:

## C. Exposure edges and frame timing

26. **Extract one shared helper for exposure edges, used by both `frameTimes()` and the settlement count.** ([Camera.py:865](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R865))
    - Recommended action: Immediate agent correction.
    - Sources: CH1, XH1, CH2, XH2, B1–B6
    - Verdict:
27. **Make it stateless: rescan the settled prefix on each partial.** About 100k samples takes roughly 0.1 ms. ([Camera.py:865](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R865))
    - Recommended action: Recommend logging in architectural friction document.
    - Sources: CH1, CH2, B2–B6
    - Check: I dismissed this in round 1 as too costly. B3's estimate says I was wrong.
    - Verdict:
28. **Keep it incremental, but as a running count plus a scan offset rather than a class.** ([Camera.py:865](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R865))
    - Recommended action: Recommend ignoring.
    - Sources: B1, B2
    - Verdict:
29. **Settle frames on on-edges only; off-edges don't need tracking.** This also cuts the lag that `settleSpecs` reports. ([Camera.py:901](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R901))
    - Recommended action: Human review and intervention.
    - Sources: XC2, B1–B4
    - Check: plausible. `frameTimes()` uses only `onTimes` for frames that have a pulse.
    - Verdict:
30. **Delete the dead `offTimes`/`txLen`/`expLen` block in `frameTimes()`.** ([Camera.py:1048–1055](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/devices/Camera/Camera.py#L1048-L1055))
    - Recommended action: Immediate agent correction.
    - Sources: CH2 (noted it), B1–B4
    - Check: confirmed. Those values are computed and never used.
    - Verdict:
31. **Fix `< 0.5` to `< -0.5` in `frameTimes()` as a separate change.** It changes final results. ([Camera.py:1048](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/devices/Camera/Camera.py#L1048))
    - Recommended action: Human review and intervention.
    - Sources: B6
    - Verdict:
32. **Fix the `_ExposureEdges` docstring, which claims it uses the same rule as `frameTimes()`.** ([Camera.py:865](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R865))
    - Recommended action: Immediate agent correction.
    - Sources: CH1, XH1, CH2, XH2, B1–B6
    - Verdict:
33. **Pass only the settled prefix to the partial `frameTimes()`.** Today it scans the unsettled zeros too, which is correct only because zeros can't make an on-edge. ([Camera.py:1030](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R1030))
    - Recommended action: Immediate agent correction.
    - Sources: B2
    - Verdict:
34. **Ask whether partial frames need final timestamps at all.** The dock never reads the times, so "settled" could just mean "arrived". ([Camera.py:839](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R839))
    - Recommended action: Human review and intervention.
    - Sources: B1
    - Verdict:
35. **`framePeriod` divides 0 by 0 on early partials; compute it only when it's used.** ([Camera.py:1077](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/devices/Camera/Camera.py#L1077))
    - Recommended action: Immediate agent correction.
    - Sources: CC1
    - Check: confirmed.
    - Verdict:
36. **Missing test: partial frame times against the final ones when the DAQ time axis is rebuilt at finish.** ([Camera.py:1008](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R1008))
    - Recommended action: Immediate agent correction.
    - Sources: CC1
    - Check: plausible; not verified.
    - Verdict:

## D. The "is timing precise" predicate

37. **Use one predicate in both `_preciseTimingApplies()` and `_computeFrameTimes()`.** ([Camera.py:831](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R831))
    - Recommended action: Immediate agent correction.
    - Sources: CH1, CH2, B1–B6
    - Verdict:
38. **Settle `bufferedChannels` vs `hasColumn("exposure")`: the two checks disagree.** ([Camera.py:831](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R831))
    - Recommended action: Human review and intervention.
    - Sources: CH1, CH2, B3
    - Verdict:
39. **Drop the redundant `hasColumn` guard in `_settledFrameCount`; only the `daqResult is None` case is real.** ([Camera.py:843](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R843))
    - Recommended action: Immediate agent correction.
    - Sources: B1, B2, B6
    - Verdict:
40. **In `settleSpecs`, index `specs["exposure"]` directly, and fix upstream `ResultAccumulator.settleSpecs()` so it stops swallowing exceptions and returning `{}`.** ([Camera.py:824](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R824))
    - Recommended action: Human review and intervention.
    - Sources: B1, B2, B6
    - Verdict:
41. **The same condition also appears in `__init__` at lines 663–670.** ([Camera.py:663–670](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/devices/Camera/Camera.py#L663-L670))
    - Recommended action: Immediate agent correction.
    - Sources: B5
    - Verdict:

## E. Fixed-count mode and the frame future

42. **Replace `getattr(self._future, "peekAtResult", None)` with a `self.fixedFrameCount is not None` branch.** ([Camera.py:810](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R810))
    - Recommended action: Immediate agent correction.
    - Sources: CH1, XH1, CH2, B1–B4
    - Verdict:
43. **Call `peekAtResult()` directly.** ([Camera.py:810](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R810))
    - Recommended action: Recommend ignoring.
    - Sources: B5, B6
    - Check: your coworker found this is wrong: it would crash in fixed-count mode.
    - Verdict:
44. **In fixed-count mode, don't build frame partials at all.** ([Camera.py:731](https://github.com/acq4/acq4/blob/8fe76c61063b6a874f7cd31ecf585bdf91723002/acq4/devices/Camera/Camera.py#L731))
    - Recommended action: Human review and intervention.
    - Sources: B3
    - Verdict:
45. **`peekAtResult()` plus the slice copies the frame list twice; add a delta API or `peekAtResult(n)`.** ([Camera.py:810](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R810))
    - Recommended action: Recommend ignoring.
    - Sources: XC1, XC2, B6
    - Check: dismissed as negligible (copies of references, about 20 per second). The round-3 edit removed this from Codex's output.
    - Verdict:

## F. Reported settle lag

46. **The frames delay in `settleSpecs` is understated.** Call it a lower bound, or add exposure and transfer time. ([Camera.py:818](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R818))
    - Recommended action: Immediate agent correction.
    - Sources: CC1, CC2, XC2
    - Check: confirmed. It only affects what is displayed.
    - Verdict:

## G. `getResult()` robustness

47. **Restore the camera in a `try/finally` when the DAQ result raises, and add a test for that path.** ([Camera.py:767](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R767))
    - Recommended action: Immediate agent correction.
    - Sources: CC1, CC2 (rated medium)
    - Check: confirmed.
    - Verdict:

## H. Performance

48. **Every partial clears the caches, so calling `asArray()` on each partial re-concatenates all frames.** Build `_arr` incrementally, or document that consumers should use `frames()`. ([Camera.py:927](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R927))
    - Recommended action: Recommend ignoring.
    - Sources: CC2, B3
    - Check: latent. No current consumer calls it per partial.
    - Verdict:
49. **The `all(a is b ...)` prefix check is O(n).** ([Camera.py:949](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R949))
    - Recommended action: Recommend ignoring.
    - Sources: B5
    - Verdict:

## I. Miscellaneous cleanups

50. **The `frameTimes()`/`_computeFrameTimes()` split is unnecessary.** The lock is recursive, so wrapping the existing body is enough. ([Camera.py:1012](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R1012))
    - Recommended action: Recommend ignoring.
    - Sources: B2, B3, B4, B5
    - Verdict:
51. **Remove the pre-existing no-op `try: ... except: raise`.** ([Camera.py:1022](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R1022))
    - Recommended action: Immediate agent correction.
    - Sources: B3, B4, B6
    - Verdict:
52. **Keep the `asArray()` fix that moves `return` inside the lock; it's correct.** ([Camera.py:984](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R984))
    - Recommended action: Immediate agent correction.
    - Sources: CH1, B4, B5, B6
    - Verdict:
53. **Use a decorator for the lock.** ([Camera.py:1008](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R1008))
    - Recommended action: Recommend ignoring.
    - Sources: B5
    - Verdict:
54. **Mention the `asArray()` fix in the commit message.** ([Camera.py:984](https://github.com/acq4/acq4/pull/652/files#diff-ac3187e06b685bd2050fa39c69bb6cfffb6f236eb6879495e9573caa17fb8424R984))
    - Recommended action: Recommend ignoring.
    - Sources: B5
    - Verdict:

---

## Questions about the reviews themselves

These are behaviours to keep or discourage, not code changes.

- **B6 diffed against `main` instead of the PR's base, `mini-rig`.** Should the prompt pin the base explicitly? Ours already passes the diff in.
  - Recommended action: Recommend ignoring.
  - Verdict:
- **B6 cited your CLAUDE.md.**
  - Recommended action: Immediate agent correction.
  - Verdict:
- **Several runs gave a line-count estimate ("about half of the ~200 lines could go").** Useful summary, or noise?
  - Recommended action: Recommend ignoring.
  - Verdict:
- **B1 and B2 recommended upstream fixes (`SuperTask`, `ResultAccumulator`).** Is that the scope you want?
  - Recommended action: Recommend logging in architectural friction document.
  - Verdict:
