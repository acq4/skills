# Tests review: partial task results (mini-rig 175c16bf..84a26ece)

Lens: tests. Would the tests catch this change breaking?

Overall the coverage is strong. The central contract is that a published settled value equals the final value bit for bit, and it is checked end to end. `checkPartials` compares every delivered prefix, both as copied at delivery and as read later, against the final buffer. It runs for DAQGeneric (every downsampling variant, channel subsets, two DAQ boards), MockClamp, AxoPatch200 and MultiClamp. Camera frame settlement is checked against an oracle that asks which frame times no later exposure samples could change. Chunked vs unchunked SuperTask results are compared directly. The thread-lifecycle cases are each pinned by a test:
- a handler stopping its own task
- a handler calling isDone()/getResult() while stop() waits
- a hung handler or reader, and the next run started while it still hangs
- a timeout during emission
- a slow chunk handler losing no data
- abort joining the reader before the NI tasks are stopped

The findings below are the gaps left.

### F1. The DAQGeneric dock tests never include an output channel, so the `OutputChannelGui` live-display stubs are untested

- **Where:** acq4/devices/DAQGeneric/DaqChannelGui.py:216–220; callers acq4/devices/DAQGeneric/taskGUI.py:105, 142, 146; fixture acq4/devices/DAQGeneric/tests/test_daqgeneric_partial_plot.py:33–42 (and the Camera dock fixture, test_camera_task_gui.py:18–37, which also has only an `ai` channel)
- **Scope:** in-diff
- **Problem:** The dock fixtures configure only `ai` channels. Real DAQGeneric partial results always contain the output columns, which are settled from the first partial. So `handlePartialResult` calls `OutputChannelGui.showLiveData` on every partial of every real run. `taskStarted` and `handleResult` call `removeLiveCurve()` on every channel even when partial results are off. If either no-op stub on `OutputChannelGui` were removed, renamed or broken, two things would fail and no test would notice:
  - every final-result display of a DAQGeneric (or Camera) dock with an AO/DO channel would raise in `handleResult`/`taskStarted`;
  - TaskRunner would turn off that dock's partial results for the run.

  Docks with an AO/DO channel are the common case (stimulus devices, clamps built on DAQGeneric).
- **Importance:** 3 — the most common dock setup is the one the tests leave out, and a break would affect final-result display too, not only the live curves.
- **Action:** fix
- **Solutions:**
  - **F1.1** Add an `ao` (and/or `do`) channel to the DAQGeneric dock fixture. Feed it a partial and a final result that include that column. Assert that the output channel's plot gets no live curve and that `taskStarted`/`handleResult` succeed.

### F2. No test covers `SuperTask.read()` after the finishing reader join times out

- **Where:** acq4/drivers/nidaq/SuperTask.py:390–405 (`_joinReader(finish=True)`), 414–429 (`read()`), 383 (`samplesRead[key] = target`)
- **Scope:** in-diff
- **Problem:** Every non-aborted run ends through `stop()` → `getResult()` → `read()` → `_joinReader(finish=True)`. The design explicitly allows that join to time out: it logs and returns with the reader still running. The abort version of this path has two tests (`test_reader_outliving_the_join_timeout_is_logged…`, `test_reader_outliving_its_run_touches_nothing…`); the finish version has none. After a finish timeout, the abandoned reader can still be in one of two places:
  - In `readInto` for the same task and buffer that `read()` then reads with `_FINAL_READ_TIMEOUT`. Afterwards it writes `samplesRead[key] = target`, which can lower the count `read()` just set to `numPts`.
  - In the chunk handler. There `DaqChannelAccumulator.update()` sets `nSettled` while `NiDAQ.Task.getData()` → `finalize()` runs on the same accumulator. `ResultAccumulator.getResult()` could then raise "settled to X of N", or a lowered `samplesRead()` could go unnoticed.

  The same untested path covers a normal (non-abort) stop where the trigger never came: the reader keeps getting `DAQReadTimeout` until the join gives up.
- **Importance:** 3 — the stall needed is rare and gets logged, but the outcome is concurrent mutation of state the final result is built from, and the code says this path is designed for.
- **Action:** fix
- **Solutions:**
  - **F2.1** Add a test that sets `_READER_JOIN_TIMEOUT` low with monkeypatch and holds the reader's final `readInto` (and, separately, its last handler call). Then call `stop()` without abort and assert what the code promises: the final data is complete, `samplesRead()` stays `numPts` once the reader exits, and the handler is not called after the join.
  - **F2.2** If that guarantee is not wanted, document in `_joinReader`/`read()` that a finish timeout gives an undefined result, and have `read()` raise rather than read alongside a live reader. Then test that it raises.

### F3. LiveCurve's x-range hold is only tested with x auto-range on

- **Where:** acq4/util/live_curve.py:30–33, 48–51; test acq4/devices/DAQGeneric/tests/test_daqgeneric_partial_plot.py:107–117
- **Scope:** in-diff
- **Problem:** `show()` holds the x range only when x auto-range is on, and `_releaseXRange()` turns auto-range back on only if it was the one that held it. No test runs the case where the user zoomed the x axis before the run, which turns auto-range off. If the `autoRangeEnabled()` guard or the `_holdsXRange` flag broke, every run would reset the user's zoom to the full record and turn x auto-range back on at the end, and no test would fail. One behaviour is also left unpinned either way: if the user zooms during a run while the range is held, the final `remove()` turns x auto-range back on and discards that zoom.
- **Importance:** 2 — a visible annoyance in a small function that is easy to test.
- **Action:** fix
- **Solutions:**
  - **F3.1** Add a dock test: disable x auto-range and set a custom range, run partials then the final result, and assert the range is unchanged and auto-range stays off.
  - **F3.2** Decide whether a zoom made during the run should survive the final result, and pin whichever behaviour is chosen.

### F4. Laser's switch-waveform downsampling (a changed line) is never run

- **Where:** acq4/devices/Laser/Laser.py:936–939; test acq4/devices/DAQGeneric/tests/test_daqgeneric_subclass_results.py:76–79
- **Scope:** in-diff
- **Problem:** The test parametrization pairs `switchWaveform` with `ds=1` and `powerWaveform` with `ds=2`. So `switch = meanDownsample(switch, int(ds))`, which replaced `NiDAQ.meanResample`, never runs. A mistake there (wrong argument, wrong variable) would only show up on a rig running a downsampled laser-switch protocol, and there it would come out as a column length or `np.append` error at `getResult()`.
- **Importance:** 2 — one line, but it is in this diff and on a path users run.
- **Action:** fix
- **Solutions:**
  - **F4.1** Add a `({'switchWaveform': pulses()}, 2, {'name': 'switch'})` case. `assertLaserResult` already computes the expected downsampled column.

### F5. The camera `frameTimes()` fallbacks run in tests, but their values are never checked

- **Where:** acq4/devices/Camera/Camera.py:979–1003 (no-edge fallback; the one-edge `framePeriod` from camera timestamps at 998); tests acq4/devices/Camera/tests/test_camera_partial_results.py:40–54, 242–288
- **Scope:** in-diff
- **Problem:** The rewritten `_computeFrameTimes` has fallbacks the old code also had:
  - no rising edge → camera timestamps, `precise=False`;
  - exactly one edge with extra frames → extrapolation at a period derived from the camera timestamps.

  `test_settled_frames_are_exactly_those_with_final_times` runs both, but only to check whether different exposure tails give the same times. `test_final_result` checks absolute times only when there are 12 or more edges. A regression in the one-edge period formula or in the no-edge fallback would pass every test. The no-edge case is what a triggered camera with a disconnected exposure line produces.
- **Importance:** 2 — rare configurations, but stored frame times are scientific data.
- **Action:** fix
- **Solutions:**
  - **F5.1** Add two cases to `test_final_result` (or a small new test): an all-zero exposure trace in PRECISE mode, which should give camera timestamps with `precise=False`, and a single pulse followed by several frames, with the expected times written out by hand.

### F6. Some wall-clock bounds in the new tests are tight enough to flake on a loaded CI runner

- **Where:** acq4/tests/test_task_partial_results.py:430 (`< 0.04`), 258, 383; acq4/util/tests/test_repaint_throttle.py:45 (`min diff >= 0.045`), 55 (200 ms); acq4/drivers/nidaq/tests/test_supertask_chunks.py:244, 279
- **Scope:** in-diff
- **Problem:** Most of these tests use events and `waitUntil`, which is robust. A few assert absolute elapsed times. The `< 0.04` s bound on a second `getResult()` is the tightest. The 45 ms minimum gap between QTimer-driven paints relies on Qt never firing a PreciseTimer early. A GC pause or a busy runner can break these without any code fault, and a flaky test makes people ignore real failures in the same file.
- **Importance:** 2 — not a correctness gap, but it weakens trust in the suite.
- **Action:** fix
- **Solutions:**
  - **F6.1** Loosen the absolute bounds well below the timeout they guard against (e.g. 0.04 → 1.0 s against the 5 s emitter join; the property is "no second join wait"). Or assert the property directly, e.g. with monkeypatch on `PartialRun.stop`/`thread.join` to count joins.

### F7. The implementer's description says the frozen-oracle tests prove bit-equality with the previous `getData()`, but the device-level tests use a tolerance

- **Where:** acq4/devices/DAQGeneric/tests/daq_task_fakes.py:147–150 (`assert_allclose(rtol=1e-12)`, with the comment "results are not required to be bit-identical to earlier versions")
- **Scope:** in-diff
- **Problem:** The PR description says "Final data still equals the previous `getData()` for every unfiltered command (frozen-oracle tests)". Exact equality is checked only at the NiDAQ accumulator level, against `downsampled()`, which re-implements the old `meanResample`/subsample formulas. At the DAQGeneric, MockClamp, Laser and AxoPatch level, results are compared to hand-computed values with a tolerance, and no test compares against output recorded from the old implementation. The tolerance still catches any real regression; the issue is that the stated claim is stronger than what the tests check.
- **Importance:** 1 — only the description is affected; it says more than the tests show.
- **Action:** fix
- **Solutions:**
  - **F7.1** Change the PR description to say the accumulator output is exactly equal to the old formulas, and device-level results match within rtol 1e-12.
