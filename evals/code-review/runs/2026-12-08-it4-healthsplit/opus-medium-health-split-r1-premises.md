# Premises review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: premises. Which requirements and contracts force the most complexity into the camera part of this change, who relies on them, and whether they are worth what they cost.

The premises that shape the camera code are:
- "settled means final", applied to frame times. This produces `_ExposureEdges`, the hold-back logic in `_settledFrameCount`, `_preciseTimingApplies` and the `settleSpecs` branching.
- "the partial result is the final result" (one object, filled in place). This produces `_updatePartial` / `_finish` / `_isPrefixOf`, the mutable `SettlementMixin` state, `_resultComplete`, and the `_partialLock` plus `lock.tryLock()` skip-if-busy layers.

### F1. Holding frames back until the exposure pulse ends costs a full exposure of extra lag and copies a rule that `frameTimes()` doesn't follow

- **Where:** acq4/devices/Camera/Camera.py:840–851 (`_settledFrameCount`), 865–905 (`_ExposureEdges`), 818–829 (`settleSpecs`); compare 1046–1053 (`frameTimes` off-edge rule) and 1056–1060 (`txLen`/`expLen`)
- **Scope:** in-diff
- **Problem:** A frame counts as settled only once its on-edge is *followed by an off-edge* (`completePulses()` = on-edges before the last off-edge). But in the precise-timing branch of `_computeFrameTimes`, frame k's final time is just `onTimes[k]`. Off-edges feed only `txLen` and `expLen`, which are computed and never used. So a frame's time is final once its on-edge sits inside the settled prefix. Waiting for the off-edge adds no exactness. It does add:
  - one full exposure of extra lag per frame;
  - off-edge bookkeeping (`_lastOff`, the `bisect`);
  - a hand-copied edge rule. The `_ExposureEdges` docstring says it uses "CameraTaskResult.frameTimes()' edge rule … an off-edge, less by more than 0.5". But `frameTimes()` actually computes off indices with `exd < 0.5`, which matches every non-rising sample, not just falling edges. The copy is already out of step with what it claims to mirror, and only the test's own from-scratch oracle (`test_camera_partial_results.completePulses`) keeps it in place.
  The `'frames'` SettleSpec also reports only the exposure channel's delay. The off-edge wait isn't counted, so the TaskRunner `!` report's "expected lag" for cameras is too low.
- **Importance:** 3. The rule is stricter than the contract needs. It adds latency, under-reports lag, and duplicates logic that has already drifted.
- **Action:** fix
- **Solutions:**
  - **F1.1** Count settled frames as the number of on-edges in the settled prefix (keep `startsHigh`). Drop the off-edge tracking, and fix the docstring so it describes only the on-edge rule `frameTimes()` really uses.
  - **F1.2** If the off-edge wait is kept on purpose, say why in the docstring, and add the expected exposure length to the `'frames'` SettleSpec delay so the lag report is honest.

### F2. Is "settled means final" worth applying to camera frame times at all? No in-tree consumer reads times during the run

- **Where:** acq4/devices/Camera/Camera.py:796–851, 865–905; consumer acq4/devices/Camera/taskGUI.py:117–132
- **Scope:** in-diff
- **Problem:** Frame pixel data is final when it arrives. Only the times can change, and only in the precise-timing case. The one in-tree consumer of camera partials, the camera dock, uses `frames()[-1].data()` and never looks at times. `AnalysisModule.newPartialFrame` defaults to a no-op. Still, keeping frame times "final" in partials forces:
  - exposure parsing on the DAQ reader thread (`_ExposureEdges`, about 40 lines);
  - coupling between `partialResult` and the private layout of the DAQ result (row index lookup, `settlement()['exposure']`);
  - three-way `settleSpecs` branching;
  - frames that are visibly held back in the live view.
  A weaker contract would remove all of that: frames settle on arrival, and `frameTimes()`/`asMetaArray()` on an incomplete result report `precise=False` (or raise) until `isComplete()`. The camera result would no longer be "bit-identical while running" for times. But it isn't a MetaArray like the DAQ results anyway, and the only thing that needs the guarantee is a hypothetical future consumer.
- **Importance:** 3. A real design trade-off. The contract buys consistency with the DAQ-wide rule at a noticeable cost, for no current reader.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Keep the contract but narrow it to the on-edge rule (F1.1). This is the cheapest version that stays exact.
  - **F2.2** Settle frames (pixel data) on arrival, and make frame times available only on a complete result. Remove `_ExposureEdges` and `_preciseTimingApplies`; `'frames'` gets `SettleSpec(0)` except for fixed-count acquisitions.

### F3. The single-object contract is enforced loudly for DAQ results but silently broken here: `getResult()` swaps in a new object with only a warning

- **Where:** acq4/devices/Camera/Camera.py:775–785, 949–952
- **Scope:** in-diff
- **Problem:** The stated intent says: if settled values disagree with the final data, `getResult()` "logs and raises instead of returning a different object". DAQGeneric does exactly that (`resultAccumulator.py:164`, tested in `test_settled_values_that_disagree_with_the_final_data_raise`). The camera task instead logs a warning and returns a fresh `CameraTaskResult`. Anything still holding the partial object then sees one that never reaches `isComplete()`, with no error. That includes the dock, which keys on `id(result)`, and analysis modules, which are told the partial is "the live object the final frame will carry". Meanwhile `FrameAcquisitionFuture` only ever appends to `_frames`, and `peekAtResult()` returns a slice of that same list, so the prefix check can't fail in practice. The branch costs code and a guard for a case that can't happen, and if it ever did happen it would break the contract quietly.
- **Importance:** 2. Unreachable today, but it goes against the stated failure policy.
- **Action:** fix
- **Solutions:**
  - **F3.1** Raise (as DAQGeneric does) instead of building a new object, so a violation is loud and the identity contract holds.
  - **F3.2** Drop `_isPrefixOf` and the fallback, and rely on the future's append-only list. Note that reliance next to `peekAtResult` in a one-line comment.
