# Tests review: claude/partial-task-results (175c16bf..84a26ece)

Lens: would the tests catch this change breaking? I read every test file the branch adds for the paths in scope before calling anything missing.

Overall the tests are strong and test real behaviour. They cover:
- the emitter thread: skips, merged wakes, failure isolation, stop from a handler, hung-handler timeout, a timeout while a handler calls `isDone`;
- chunked against unchunked SuperTask reads, bit for bit;
- reader failure, reader timeout, a reader that outlives its run, abort ordering;
- bit-exact checks that settled prefixes are final, for every chunk schedule (accumulator) and for every delivered partial (copied at delivery time and compared to the final result);
- camera frames settling exactly when their times become final;
- live-curve and dock behaviour;
- throttle timing;
- refusal of filter commands;
- Laser's column being appended once.

The gaps below are narrow.

### F1. Frame-time extrapolation with exactly one exposure edge is untested, and it hides a time-base mix-up
- **Where:** acq4/devices/Camera/Camera.py:989–1002; acq4/devices/Camera/tests/test_camera_partial_results.py:242–288
- **Scope:** in-diff
- **Problem:** `test_final_result` only extrapolates from 12 edges, which uses the `len(onTimes) > 1` branch. With exactly one edge and more frames than edges, line 998 computes `(times[-1] - times[0])`, but line 992 has already overwritten `times[0]` with the DAQ-record time of the edge. The period therefore mixes a time on the DAQ record with camera times measured from the first frame. The code was carried over from the old `frameTimes` and rewritten in this diff, so no test pins its result. If this branch were broken further (wrong period, an index error), the tests would not notice. The frame times are stored as precise (`preciseTiming=True`).
- **Importance:** 2 — a rare final-result path (one trigger pulse recorded, several frames). Partial results never reach it, because partial frames are capped at the number of edges.
- **Action:** fix
- **Solutions:**
  - **F1.1** Take the single-edge period from the camera timestamps before overwriting them (e.g. compute `framePeriod` from the untouched `times` first). Add a `test_final_result` case with one pulse and three frames, expecting `edge + k * cameraPeriod`.
  - **F1.2** Only add a test that pins the current output. This is worse: it freezes the mixed time base.

### F2. Nothing checks that the live curve leaves a manually set x range alone
- **Where:** acq4/util/live_curve.py:30–33, 48–51; acq4/devices/DAQGeneric/tests/test_daqgeneric_partial_plot.py:107–117
- **Scope:** in-diff
- **Problem:** `LiveCurve` holds the x range only when x auto-range was on, and gives it back only if it took it. The only test starts with auto-range on. If the `autoRangeEnabled()[0]` guard or the `_holdsXRange` bookkeeping were lost, every run would reset a user's zoom on a DAQGeneric, MultiClamp or camera dock and turn auto-range back on, and no test would fail. `forget()` releasing the hold (the `clearPlots` path) is not checked either.
- **Importance:** 2 — a visible change to dock behaviour; the fix is easy.
- **Action:** fix
- **Solutions:**
  - **F2.1** Add a dock test: call `vb.setXRange(a, b)` (which turns auto-range off), send partials, then the final result. Assert the view range is still `(a, b)` and auto-range is still off.

### F3. No dock test sends a partial that contains an output column
- **Where:** acq4/devices/DAQGeneric/DaqChannelGui.py:216–220; acq4/devices/DAQGeneric/taskGUI.py:137–142; acq4/devices/DAQGeneric/tests/test_daqgeneric_partial_plot.py:33–42
- **Scope:** in-diff
- **Problem:** Real DAQGeneric partials always include output columns (`Out`, `DOut`), settled from the first partial. `handlePartialResult` passes them to `OutputChannelGui.showLiveData`, a no-op. The dock fixture has only `ai` channels, so the output-channel path never runs. If someone deleted those no-ops as dead code (the base class has no `showLiveData`), every partial for a device with an AO/DO channel would raise `AttributeError`. TaskRunner would then disable the dock for the run, and no test would catch it.
- **Importance:** 2 — a plausible regression on the most common real payload.
- **Action:** fix
- **Solutions:**
  - **F3.1** Give the dock fixture an `ao` channel, and assert that a partial with that column draws no curve on the output plot and does not raise.
  - **F3.2** Move `showLiveData`/`removeLiveCurve` no-op defaults to `DaqChannelGui`, so the method exists on every channel GUI by construction. This removes the failure mode instead of testing around it.

### F4. Partial results during a blocking `execute()` are untested
- **Where:** acq4/Manager.py:1167–1182; acq4/tests/test_task_partial_results.py (every run uses `execute(block=False)`)
- **Scope:** in-diff
- **Problem:** The intent names programmatic consumers, and `execute()` blocks by default. In that mode the emitter starts while `execute` holds `taskLock`, which `execute` then releases for its wait loop; the loop polls `isDone()` and finally calls `stop()`. Every test of handlers that call `isDone()`, `getResult()` or `stop()` uses `block=False`. If the emitter start or the lock release were reordered, a script's handler calling `task.isDone()` would wait on `taskLock` for the whole run, or `stop()` would wait the full `_EMITTER_JOIN_TIMEOUT` (5 s). The tests would not show it.
- **Importance:** 2 — the default way scripts run tasks, but the code involved is short.
- **Action:** fix
- **Solutions:**
  - **F4.1** Add a `test_task_partial_results` case: `execute()` (blocking, `processEvents=False`, short duration) with a handler that records and calls `task.isDone()`. Assert that partials arrived before `execute` returned, that the final result is correct and that `execute` returns promptly.

### F5. Nothing tests `ResultAccumulator.reset()`, and the path it serves (re-executing a DAQ task) is unsupported
- **Where:** acq4/devices/daq_result.py:48–57; acq4/devices/DAQGeneric/DAQGeneric.py:298; acq4/devices/Camera/tests/test_camera_task_mock.py:224–225
- **Scope:** in-diff
- **Problem:** `reset()` exists so that results a consumer kept from an earlier run are not overwritten in place by the next run. No test runs one `DAQGenericTask` twice or calls `reset()`: `test_get_result_leaves_the_command_intact` creates a new Manager task, and therefore a new accumulator, for each run. The camera test says why: "a re-executed NiDAQ task would create its DAQmx channels a second time". So DAQ re-execution is broken anyway, and deleting `reset()` would fail no test. It is a contract with no test and no working caller.
- **Importance:** 2
- **Action:** ask_human
- **Solutions:**
  - **F5.1** If re-executing a DAQ task is not supported, drop the per-run reset and the "previous run's results stay intact" promise. This removes an untested contract.
  - **F5.2** If it should be supported, add a unit test with `_FakeDaqTask`: call `getResult()`, then `reset()`, then change the data and call `getResult()` again. Assert the first result is unchanged and does not share memory with the second.

### F6. `SuperTask.start()` joining a reader left by a run that was never stopped is untested
- **Where:** acq4/drivers/nidaq/SuperTask.py:313; acq4/drivers/nidaq/tests/test_supertask_chunks.py:345–397
- **Scope:** in-diff
- **Problem:** Every rerun test calls `stop()` before `start()`, so `_readerThread` is already `None` when `start()` runs and the `_joinReader()` there is never exercised. Without that call, an old reader would keep reading from the restarted DAQmx tasks and take samples meant for the new run's reader. No test would catch it.
- **Importance:** 1 — Manager always stops a run before the next one starts.
- **Action:** ignore
- **Solutions:**
  - **F6.1** Add a case that calls `start()` twice without `stop()` and asserts that the second run's data matches the mock and that only one reader is alive.

### F7. The PR description still claims frozen-oracle, bit-identical final-data tests; the tests now allow `rtol=1e-12`
- **Where:** acq4/devices/DAQGeneric/tests/daq_task_fakes.py:148–150 (commit 44de16341); PR description ("Final data still equals the previous getData() for every unfiltered command (frozen-oracle tests)")
- **Scope:** outside-diff (PR text)
- **Problem:** The review loop replaced the frozen legacy oracles with independently computed expectations, compared with `assert_allclose(rtol=1e-12)`, and noted that results need not be bit-identical to earlier versions. The tests still catch any meaningful change in stored data, but no test now shows that "without updateInterval nothing changes" holds bit for bit against the base. A reader of the PR description will believe it does.
- **Importance:** 2 — the risk is a misleading claim to the maintainer, not a wrong result.
- **Action:** fix
- **Solutions:**
  - **F7.1** Update the PR description: final data for unfiltered commands matches the expected values to 1e-12, and bit-identity with earlier versions is not required.
  - **F7.2** If bit-identity with stored data from earlier versions matters to Luke, restore one frozen oracle per downsampling mode.

### F8. `test_paints_of_other_widgets_are_not_charged` can fail on stray paints
- **Where:** acq4/util/tests/test_repaint_throttle.py:235–244
- **Scope:** in-diff
- **Problem:** The test clock advances 0.1 s on every paint of the widget, whether or not that paint is charged. The bound `< 0.3` therefore fails if the window system delivers two extra paint events between the two throttle calls (expose, focus or compositor repaints). The test would then fail when nothing is wrong.
- **Importance:** 1 — a possible source of flakes, not a coverage gap.
- **Action:** ignore
- **Solutions:**
  - **F8.1** Assert on the budget's `readyAt` (it must not move past the throttle call's own span) instead of on elapsed clock time.
