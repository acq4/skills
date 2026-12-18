# Tests review: acq4/devices/Camera/Camera.py (mini-rig 175c16bf..claude/partial-task-results 8fe76c61)

Lens: would the tests catch this change breaking?

Most of the new camera behavior has unit tests over fakes (`acq4/devices/Camera/tests/test_camera_partial_results.py`):

- **How many frames settle:** checked over random chunk schedules, including 1-sample chunks and chunk boundaries on pulse edges, in both precise and triggerProtocol modes.
- **Scanning:** a test shows already-examined samples are never scanned again.
- **Arrival and timestamp cases:** frames arriving after their pulses; camera-timestamp mode; no DAQ channels; no future yet; fixed frame count; `settleSpecs`.
- **Partial and final are the same object:** checked, and the final result is compared with a frozen legacy oracle in four modes, two accessor call orders, and with or without warmed partial caches.
- **Busy lock:** the reader skips the update instead of blocking when a consumer holds `result.lock`.

The gaps are below.

### F1. The exposure-gated hold-back never runs end to end; the rig-level test cannot tell if it breaks

- **Where:** acq4/devices/Camera/tests/test_camera_task_mock.py:65–90; acq4/devices/Camera/tests/camera_fakes.py:146–157 (`makeTask`); acq4/devices/Camera/Camera.py:793–850
- **Scope:** in-diff
- **Problem:** Every test that shows frames being held back until their exposure pulse settles uses `makeTask`. That helper skips `configure()`/`createChannels()` and sets `bufferedChannels`, `_resultAcc` (a `SyntheticDaq`) and `_future` by hand.
  - **Only end-to-end test:** the one test that goes through a real `Manager.Task`, NiDAQ mock and `ResultAccumulator` is `test_partials_are_settled_prefixes_of_the_final_result`. Its TriggerStart case sees no pulses during the run, as its own comment says, because `MockCameraTask.makeExpWave` builds the trace once at the first chunk. So `settled` stays 0 for the whole run.
  - **Weak assertion:** its only check on that path is `prev <= len(finalFrames)`.
  - **Wrong times go unnoticed:** it never compares partial frame times with final ones. If gating were dropped, partial frames would still be identity-prefixes of the final frames, and the test would pass while publishing camera-timestamp times that the final result later replaces with exposure times.
  - **Real-object assumptions not checked:** the gating code relies on the real result object in ways only `SyntheticDaq` stands in for:
    - the `Channel` row order and the `'exposure'` name;
    - the `settlement()` key;
    - the DI dtype;
    - `bufferedChannels` being filled by `createChannels()`, which drives `_preciseTimingApplies()`.

  A change to any of these would not fail a test. The PR also lists the camera as untested on hardware, so nothing else covers this path.
- **Importance:** 3 — this is the camera's main new rule ("frames count as settled only once the DAQ exposure data … has settled"), and only fakes cover it.
- **Action:** fix
- **Solutions:**
  - **F1.1** In the mock test, give the exposure line a fixed pulse train that does not depend on frame arrival. For example, monkeypatch `MockCameraTask.makeExpWave` to return regular pulses, so pulses settle chunk by chunk. Then add three checks:
    - snapshot `res.frameTimes()[0].copy()` in the handler and assert each snapshot equals the final `frameTimes()` prefix;
    - assert `settled` is never more than the complete pulses in the settled prefix of `res.daqResult()`;
    - in TriggerStart, assert `prev > 0`.

### F2. Partial frame times are checked against final times in only one mode; settled counts are checked against a copy of the same rule

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py:31–45 (`completePulses`), 68–90, 225–256, 259–277; acq4/devices/Camera/Camera.py:865–904, 1040–1046
- **Scope:** in-diff
- **Problem:** For a camera, the promise "a published settled value is the stored value" means each settled frame's time and pixels must equal the final ones.
  - **One mode only:** only `test_partial_frame_times_are_final_times` checks this. It runs in PRECISE mode, with all frames present from the start and exactly one frame per pulse.
  - **Counts only elsewhere:**
    - **triggerProtocol:** `frameTimes()` adds `timeVals[0]` when `ex[0] > 0.5`, and `_ExposureEdges` copies that with `startsHigh`. In this mode the tests check only settled *counts*.
    - **Arrival-limited settlement:** frames arriving in pairs in `test_final_matches_legacy` are also checked only by count.
  - **Same rule on both sides:** those counts are compared with `completePulses()`, which rebuilds `_ExposureEdges`' own rule (on-edges before the last `< -0.5` off-edge, plus the sample-0 case). A mistake in that rule, such as handling sample 0 differently from `frameTimes()`, would be copied into both and pass.
  - **No times or pixels checked:** `test_final_matches_legacy`'s `usePartialCaches` branch already computes `frameTimes()`/`asMetaArray()` on every partial in all four modes. It checks only their lengths, not their values against the final result.
- **Importance:** 3 — "a settled value is final" is the PR's main promise, and for triggerProtocol only an indirect check stands behind it.
- **Action:** fix
- **Solutions:**
  - **F2.1** In the `usePartialCaches` branch of `test_final_matches_legacy`, keep copies of each partial's times and `asMetaArray()` arrays. After `getResult()`, assert they equal `final.frameTimes()[0][:settled]` and `final.asMetaArray().asarray()[:settled]`. That covers every mode, including triggerProtocol and arrival-limited settlement, at no extra fixture cost.
  - **F2.2** Or parametrize `test_partial_frame_times_are_final_times` over `['precise', 'triggerProtocol']`, using the `(0, 30)` first pulse, and over frames that arrive late.

### F3. A test locks in "warn and return a new object", which contradicts the PR's loud-failure contract

- **Where:** acq4/devices/Camera/tests/test_camera_partial_results.py:310–318; acq4/devices/Camera/Camera.py:774–782, 949–952
- **Scope:** in-diff
- **Problem:** The stated intent says that when final data disagrees with what was published, `getResult()` "logs and raises instead of returning a different object". `ResultAccumulator` does raise.
  - **Camera differs:** `CameraTask.getResult()` only logs a warning and returns a *new* `CameraTaskResult`. Docks and handlers that kept the partial object then hold a stale, unfinished result.
  - **The test fixes this in place:** `test_final_frames_that_do_not_extend_the_partial_give_a_new_object` asserts that behavior, so moving to the documented contract would break a test.
  - **Probably unreachable:** `FrameAcquisitionFuture` only appends to `_frames` (`peekAtResult()` copies the list; `_resolveOnStop` appends), so this state probably cannot occur [INFERENCE from reading Camera.py:1322–1369]. That makes the test pin a defensive branch rather than a real case.
- **Importance:** 3 — the test fixes in place a different contract from the stated one, on a path that is probably unreachable.
- **Action:** ask_human
- **Solutions:**
  - **F3.1** Match the contract: raise in `getResult()` (log and `RuntimeError`, as `ResultAccumulator._fail` does) and change the test to `pytest.raises`.
  - **F3.2** Treat this as a state that cannot occur: remove the `_isPrefixOf` branch and its test.
  - **F3.3** Keep the behavior and change the stated intent/docstring so cameras are a documented exception.

### F4. The rig-level frozen-oracle test builds the oracle from the result under test, so it cannot catch wrong inputs

- **Where:** acq4/devices/Camera/tests/test_camera_task_mock.py:61, 90
- **Scope:** in-diff
- **Problem:** `test_no_update_interval_matches_original` and the partial test build the legacy result from `final.frames()` and `final.daqResult()`. So the comparison only checks that `CameraTaskResult`'s accessors compute like the legacy ones from the same inputs.
  - **Missed regressions:** if the new `getResult()`, through a real `Manager.Task`, ever assembled the wrong frame list (for example the partial's settled prefix instead of `self._future.wait()`) or a different DAQ object, the oracle would follow along and the test would pass.
  - **Unit tests do this correctly:** they pass `future.wait()` and `daq.result` independently, but only over fakes.
- **Importance:** 2 — a weak oracle on the one real-path check; easy to fix.
- **Action:** fix
- **Solutions:**
  - **F4.1** Build the oracle from the task's own sources: `camTask._future.wait()` and `camTask._resultAcc.getResult()`. Also assert `len(final.frames()) == len(camTask._future.wait())`.
