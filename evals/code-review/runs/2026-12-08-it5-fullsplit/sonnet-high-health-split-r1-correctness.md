# Correctness review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: correctness (bugs, tests, performance). Scope: acq4/devices/Camera/Camera.py only.

Method: read the full diff, then the surrounding code: `ResultAccumulator`, `SettlementMixin`/`TaskResultArray`, `FrameAcquisitionFuture`, `Manager.Task.settleSpecs`, the camera task dock, and the fakes and tests in `acq4/devices/Camera/tests/`. I traced `_ExposureEdges` against the original `frameTimes()` edge rule by hand: sample indexing across chunk boundaries, the first-chunk `startsHigh` case, and `completePulses` via `bisect_left`. I could not run the tests. The `acq4-torch` env fails in pytest-qt at `PyQt5.QtCore` import, with or without `-p no:pytestqt`.

Summary: I found no bug that produces wrong data. Every path I traced agreed with the final computation:

- Incremental edge detection matches the batch rule, including chunk-straddling edges and `startsHigh`.
- The settled frame count is monotone, and partial frame times equal the final times for the settled frames.
- Locking: `_partialLock` and the accumulator lock are always taken in the same order, `_updatePartial` never blocks the reader thread, and `getResult` runs after the reader has stopped.
- The unsettled tail of the DAQ array is zero-filled, so a whole-array `frameTimes()` on a partial cannot invent pulses that affect the settled frames.
- The tests cover chunk boundaries, edge-aligned settlement, fixed frame count, a busy result lock, and equality with the legacy result under several accessor orders and with warmed partial caches.

What remains is declared-lag accuracy, one contract inconsistency, and a warning-noise issue.

### F1. The 'frames' SettleSpec understates how far behind the acquisition edge a frame settles

- **Where:** acq4/devices/Camera/Camera.py:818–829 (`settleSpecs`), 1005–1009 (`_ExposureEdges.completePulses`), and the monitor loop at ~1330–1345 (`FrameAcquisitionFuture._monitorAcquisition`)
- **Scope:** in-diff
- **Problem:** `settleSpecs()` reports `delay = exposure.delay` in precise mode and `0.0` in camera-timestamp mode. The TaskRunner "!" report shows this delay as the expected lag. A frame actually settles only after all of the following:
  - **Pulse completion:** its exposure pulse has finished, because `completePulses` requires a falling edge. Frame *i*'s time depends only on on-edge *i* (`times[:len(onTimes)] = onTimes[...]`), so the falling-edge requirement adds a full exposure time of lag that the final time does not need.
  - **Arrival:** the frame has reached `FrameAcquisitionFuture._frames`. The monitor thread sleeps 0.1 s whenever its queue is empty, so frames reach `_frames` up to about 100 ms late. That is longer than the 50 ms update interval the PR targets.
  - **Settle delay:** the exposure channel's own settle delay has passed.

  In camera-timestamp mode the declared lag of 0.0 is wrong by up to ~100 ms. In precise mode the declared lag omits the exposure time and the arrival latency. A user reading the report for 100+ ms exposures, or comparing it with the measured "~4–7 ms" delivery lag, would be misled. Data correctness is unaffected.
- **Importance:** 2 — a reporting inaccuracy with an easy fix, and no wrong data.
- **Action:** fix
- **Solutions:**
  - **F1.1** Add the known terms to the declared delay: a monitor polling interval, and the exposure time in precise mode. Or say in `reason` that frame lag also includes camera transfer and acquisition-thread latency.
  - **F1.2** Settle a frame on its on-edge instead of its falling edge. Edge *i* is final as soon as it is in the settled prefix, and this removes a full exposure of lag. The tests already assert on-edge semantics (`completePulses`), so they would need updating.

### F2. Camera `getResult` silently substitutes a different object when final frames do not extend the partial; DAQ raises

- **Where:** acq4/devices/Camera/Camera.py:773–781 (`getResult`)
- **Scope:** in-diff
- **Problem:** The stated contract is "the partial result is the final result" and "loud failures: getResult() logs and raises instead of returning a different object". `ResultAccumulator._finish` raises `RuntimeError` on disagreement. `CameraTask.getResult` instead logs a warning and returns a new `CameraTaskResult`. Consumers that hold the earlier partial object keep showing settled frames that are not part of the final data, and there is no signal apart from a log line. `FrameAcquisitionFuture._frames` is append-only, so this should be unreachable. If it ever happens, it is the case the contract says must fail loudly. A test pins the lenient behaviour (`test_final_frames_that_do_not_extend_the_partial_give_a_new_object`).
- **Importance:** 2 — the situation is unreachable with the current future, but the code contradicts the stated invariant.
- **Action:** ask_human
- **Solutions:**
  - **F2.1** Raise `RuntimeError`, as the DAQ result does, and update the test.
  - **F2.2** Keep the lenient behaviour and say in the PR text that the camera is the one exception.

### F3. Partial frame results reach numpy's empty-mean and 0/0 paths in `frameTimes()`

- **Where:** acq4/devices/Camera/Camera.py:~1062–1080 (`_computeFrameTimes`: `expLen` and `framePeriod`), acq4/devices/Camera/tests/test_camera_partial_results.py:21–26 (`_quietMeans` fixture)
- **Scope:** outside-diff (the code is pre-existing; partials now make it reachable)
- **Problem:** With exactly one settled frame, `expLen` takes the mean of an empty slice and `framePeriod` divides 0.0 by `len(times)-1 == 0`. numpy returns nan and emits RuntimeWarnings instead of raising. For whole-run results this only affected one-frame runs. Partial results hit it at the start of every precise-timing run, for any handler that calls `frameTimes()` or `asMetaArray()` on a partial. The shipped camera dock does not. The partial-result test module suppresses these warnings with an autouse fixture and the comment "it always has", so the warning output of a partial-result run is not clean.
- **Importance:** 1 — noise only.
- **Action:** ignore
- **Solutions:**
  - **F3.1** Skip computing `expLen` and `txLen` when the result is unused, or guard them with `len(...) > 0`. Both values are computed and never read.
