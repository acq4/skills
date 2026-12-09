# Premises review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

### F1. "A frame is settled only once its time is final" forces a second, incremental copy of frameTimes() logic, and the only consumers use pixels alone

- **Where:** acq4/devices/Camera/Camera.py:818–862 (`settleSpecs`, `_preciseTimingApplies`, `_settledFrameCount`), 865–903 (`_ExposureEdges`), 1012–1081 (`_computeFrameTimes`)
- **Scope:** in-diff
- **Problem:** The stated intent says camera frames count as settled only after the DAQ exposure data that explains their timing has settled. That one premise accounts for most of the new camera machinery:
  - `_preciseTimingApplies` repeats the trigger-mode/`triggerProtocol` condition that `_computeFrameTimes` decides inline.
  - `_ExposureEdges` re-implements frameTimes' edge detection incrementally (its own state for scanned count, last value, on-edges and last off-edge, plus a special case for sample 0).
  - `settleSpecs` has to build a three-way 'frames' spec that chains to the exposure channel's spec.
  - `_settledFrameCount` caches a row index into the DAQ array.

  The two copies have to agree forever, because frameTimes changing alone would silently break "settled means final", and nothing ties them together except a docstring. Meanwhile, nothing in the tree reads partial frame times. The camera dock (`taskGUI.py:117–132`) shows `frames[-1].data()` and keys on the settled count. `AnalysisModule.newPartialFrame` gets the object generically. The final result's frameTimes() is computed once over the full record no matter what. So the premise holds frames back by the exposure channel's lag, plus up to one exposure while waiting for the off-edge, to guarantee a value nobody uses during the run. It is also the camera path the PR says was never run on hardware.
- **Importance:** 3 — a large share of the camera change and an ongoing sync obligation that buys an unused guarantee; but it works and is tested on mocks.
- **Action:** ask_human
- **Solutions:**
  - **F1.1** Weaken the premise: a frame is settled when it arrives, meaning its pixel data is final. Document frameTimes()/`preciseTiming` as final only once `isComplete()`. This deletes `_ExposureEdges`, `_preciseTimingApplies`, `_settledFrameCount` and the chained SettleSpec ('frames' becomes `SettleSpec(0.0, ...)`, or `inf` for a fixed frame count).
  - **F1.2** If partial frame times really are needed later, split them into a separate component (for example 'frameTimes'). Compute it by calling one shared edge-detection helper that `_computeFrameTimes` also uses, so the rule exists only once.

### F2. Camera breaks the "partial result is the final result / fail loudly" contract with a warning and a new object

- **Where:** acq4/devices/Camera/Camera.py:772–785 (`getResult`), 949–952 (`_isPrefixOf`); test acq4/devices/Camera/tests/test_camera_partial_results.py:309–318
- **Scope:** in-diff
- **Problem:** The stated intent and the DAQ path (`resultAccumulator.py:172–174`, `_fail` logs an error and raises RuntimeError) say that if the final data disagrees with what was published, `getResult()` raises instead of returning a different object. Camera does the opposite: when the final frames don't extend the published prefix, it logs a *warning* and hands back a fresh `CameraTaskResult`. A test locks this in (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`). Consumers that relied on identity, such as the camera dock keyed on `id(result)` and analysis modules told that the partial "is the object the final frame will carry", get a different object with different frames. That is exactly the silent divergence the premise was supposed to rule out. Supporting the identity premise also adds the `complete=False` constructor mode, `_isPrefixOf`, `_finish` and `_resultComplete`, and then the escape hatch throws the guarantee away.
- **Importance:** 3 — two device types now have inconsistent failure semantics under one advertised contract, and the camera side is the silent one.
- **Action:** fix
- **Solutions:**
  - **F2.1** Treat a non-prefix final as a failure, the same as the DAQ accumulator (log an error and raise), and change the test to expect the raise.
  - **F2.2** If returning a new object is really wanted for cameras, state that exception in the contract (in the PR, the AnalysisModule docstring and the `getResult` docstring), and flag it on the result (for example `info()['partialsFailed']`) so consumers can tell.

### F3. `_ExposureEdges` docstring claims to use frameTimes()' edge rule, but the off-edge rule differs

- **Where:** acq4/devices/Camera/Camera.py:868–870, 1048
- **Scope:** in-diff
- **Problem:** The docstring says an off-edge is a step down by more than 0.5, "using frameTimes()' edge rule". But `_computeFrameTimes` finds off-edges with `exd < 0.5`, which also matches every flat sample. Today this has no effect on results: in frameTimes, offTimes only feeds the unused `txLen`/`expLen`, and frame times come from onTimes alone. Still, the comment states an equivalence that is false, which is the sync hazard from F1 already showing up. A reader who "fixes" one copy to match the other will be misled.
- **Importance:** 2 — wrong comment with no current effect on behaviour; an easy fix.
- **Action:** fix
- **Solutions:**
  - **F3.1** Reword the docstring to claim only the on-edge rule (which is all settlement relies on) and note that the off-edge test is deliberately stricter. Alternatively, resolve it by F1.1 or F1.2.
